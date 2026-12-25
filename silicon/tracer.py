from typing import Any, Callable, Dict, Tuple
import sys
try:
    from cProfile import Profile
except ImportError:
    Profile = None # Not all Python implementations have this

"""
Local variables of module bodies are used to name wires and sub-modules in the generated RTL. Python doesn't give us
access to these, so we have to use its profiling hook to get to them.
"""

class Tracer(object):
    black_list = {"write", "print"}
    active: bool = False

    @staticmethod
    def _is_reserved(code) -> bool:
        # Work around PyDev debugger inserting funky calls into our trace
        if "/pydevd/" in code.co_filename or "\\pydevd\\" in code.co_filename:
            return True
        # Skip all dunder functions
        return code.co_name.startswith("__") or code.co_name in Tracer.black_list

    @staticmethod
    def call(fn: Callable, *args, **kwargs) -> Tuple[Any, str, Dict[str, Any]]:
        """
        Calls 'fn' and returns its return value, its name and all the local variables it had when it returned.

        A profiling hook gets called for every single function call and return, which is very slow. So, we only use it to get
        hold of the frame of 'fn' when it starts, and remove it right after. The frame keeps the local variables alive, even after
        the function returned, so we can simply look at them at the end.

        FIXME: nested calls don't return any local variables. That's the case for the 'construct' method of modules instantiated in
               a body, and for functions decorated with @module. The names of their local variables are not used in the generated RTL.
        """
        if Tracer.active:
            return fn(*args, **kwargs), "", dict()

        caller = sys._getframe()
        old_hook = sys.getprofile()
        fn_frame = None

        # Unfortunately can't call (or re-install) cProfile. That profiler is installed with a custom C trampoline which takes
        # an object, not a callable. See 'profiler_enable' in _lsprof.c
        # NOTE: this only matters before Python 3.12. After that cProfile doesn't use this hook anymore.
        if Profile is not None and isinstance(old_hook, Profile):
            old_hook = None

        def hook(frame, event, arg):
            nonlocal fn_frame
            # 'fn' is not necessarily a python function (it can be a functools.partial for example), so look for whatever gets called from here.
            if event == "call" and frame.f_back is caller and not Tracer._is_reserved(frame.f_code):
                fn_frame = frame
                sys.setprofile(old_hook)
            if old_hook is not None:
                old_hook(frame, event, arg)

        try:
            Tracer.active = True
            sys.setprofile(hook)
            try:
                ret_val = fn(*args, **kwargs)
            finally:
                # Normally the hook is already gone, except if there was nothing to trace
                if fn_frame is None:
                    sys.setprofile(old_hook)
            if fn_frame is None:
                return ret_val, "", dict()
            return ret_val, fn_frame.f_code.co_name, dict(fn_frame.f_locals)
        finally:
            Tracer.active = False
            # Break the reference loop between us and the hook
            fn_frame = None
            caller = None
