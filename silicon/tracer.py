from typing import Any, Callable, Dict, List, Optional, Tuple
import os
import sys
try:
    from cProfile import Profile
except ImportError:
    Profile = None # Not all Python implementations have this
from .port import is_junction_base
from .exceptions import SyntaxErrorException

"""
Local variables of module bodies, and of the functions they call, are used to name wires and sub-modules in the generated RTL.
Python doesn't give us access to these, so we have to use its profiling hook to get to them.
"""

class Tracer(object):
    """
    Calls a function and collects the local variables of that function and all others that it calls, directly or indirectly.

    What we don't want are the local variables of the internals of Silicon. So:
    - Functions within the library only count if they are called from the same file. These are the helpers of modules in the library.
      Methods of ports never do.
    - Functions called by something that doesn't count don't count either. These are callbacks from the library.
    - Dunder functions, lambdas and the Python standard library don't count, but whatever they call does.

    Calls can be nested: a function that's called through another Tracer is not visible to the outer one.
    """
    library_path = os.path.dirname(os.path.abspath(__file__)) + os.sep
    python_path = os.path.dirname(os.path.abspath(os.__file__)) + os.sep
    # The elaboration process itself. Bodies in here (DecoratorModule) don't have anything worth naming.
    elaboration_path = library_path + "module.py"

    # Primitives don't have helpers worth naming either. There are a lot of them, so don't spend time on looking.
    # NOTE: module.py can't be here: functions decorated with @module are called by DecoratorModule.body, through another Tracer.
    primitive_files = (
        "adaptor.py", "aggregate.py", "composite.py", "constant.py", "gates.py", "member_access.py", "number.py", "primitives.py",
        "sil_enum.py", "trivial_adaptor.py", "utils.py"
    )

    current: Optional['Tracer'] = None
    old_hook: Optional[Callable] = None
    known_files: Dict[str, Tuple[Optional[str], bool]] = dict() # Results of _classify

    def __init__(self):
        self.is_recursive = True # Set to False by no_recursive_names()
        self.root = None # Whatever is called from this frame is what we're tracing
        self.frames: Dict[Any, Optional[Dict[str, Any]]] = dict() # All the frames that count with their arguments, or None if we don't need their locals

    @staticmethod
    def _classify(file_name: str) -> Tuple[Optional[str], bool]:
        """
        Returns the full path if this file is in the library (None if not), and if local variables of its functions are of interest
        """
        path = os.path.abspath(file_name)
        if path.startswith(Tracer.library_path):
            return path, path != Tracer.elaboration_path
        is_python = path.startswith(Tracer.python_path) and "site-packages" not in path and "dist-packages" not in path
        # Work around PyDev debugger inserting funky calls into our trace
        is_debugger = "/pydevd/" in path or "\\pydevd\\" in path
        return None, not is_python and not is_debugger

    def _enter(self, frame) -> None:
        """
        Called for every function call
        """
        caller = frame.f_back
        if caller is not self.root and caller not in self.frames:
            return
        code = frame.f_code
        try:
            library_file, is_interesting = Tracer.known_files[code.co_filename]
        except KeyError:
            library_file, is_interesting = Tracer.known_files[code.co_filename] = Tracer._classify(code.co_filename)
        if library_file is not None and caller is not self.root:
            if code.co_filename != caller.f_code.co_filename or is_junction_base(frame.f_locals.get("self", None)):
                return
        if frame in self.frames:
            return # Generators are 'called' every time they are resumed
        if is_interesting and not code.co_name.startswith(("__", "<")):
            arg_count = code.co_argcount + code.co_kwonlyargcount
            arg_names = code.co_varnames[:arg_count]
            local_variables = frame.f_locals
            self.frames[frame] = {name: local_variables[name] for name in arg_names if name in local_variables}
        else:
            self.frames[frame] = None
        if caller is self.root and library_file is not None and os.path.basename(library_file) in Tracer.primitive_files:
            self.stop_recursion(frame)

    def _get_local_variables(self) -> List[Dict[str, Any]]:
        """
        Returns the local variables of each function call. Callers come before the functions they call.
        """
        ret_val = []
        for frame, args in self.frames.items():
            if args is not None:
                # Arguments are just another name for something that the caller has, unless they got replaced
                ret_val.append({
                    name: value for name, value in sorted(frame.f_locals.items(), key=lambda item: item[0])
                    if name not in args or args[name] is not value
                })
        return ret_val

    @staticmethod
    def call(fn: Callable, *args, **kwargs) -> Tuple[Any, List[Dict[str, Any]]]:
        """
        Calls 'fn'. Returns its return value and the final local variables of all the function calls that count.

        Frames keep the local variables alive, even after the function returned, so all we have to do is to remember
        them when the function starts, and look at them at the end.
        """
        outer_tracer = Tracer.current
        if outer_tracer is not None and not outer_tracer.is_recursive:
            return fn(*args, **kwargs), []
        tracer = Tracer()
        tracer.root = sys._getframe()
        try:
            Tracer.current = tracer
            if outer_tracer is None:
                Tracer.old_hook = sys.getprofile()
                # Unfortunately can't call (or re-install) cProfile. That profiler is installed with a custom C trampoline which takes
                # an object, not a callable. See 'profiler_enable' in _lsprof.c
                # NOTE: this only matters before Python 3.12. After that cProfile doesn't use this hook anymore.
                if Profile is not None and isinstance(Tracer.old_hook, Profile):
                    Tracer.old_hook = None
            try:
                sys.setprofile(Tracer._hook)
                ret_val = fn(*args, **kwargs)
            finally:
                Tracer.current = outer_tracer
                # The outer tracer still needs the hook, even if this one has removed it
                sys.setprofile(Tracer._hook if outer_tracer is not None else Tracer.old_hook)
                if outer_tracer is None:
                    Tracer.old_hook = None
            return ret_val, tracer._get_local_variables()
        finally:
            # Break reference loops
            tracer.root = None
            tracer.frames.clear()

    @staticmethod
    def _hook(frame, event, arg):
        if event == "call":
            Tracer.current._enter(frame)
        if Tracer.old_hook is not None:
            Tracer.old_hook(frame, event, arg)

    def stop_recursion(self, frame) -> None:
        """
        Only keep the local variables of the function we were asked to call and of 'frame'. Remove the hook as we don't need any others.
        """
        self.is_recursive = False
        self.frames = {
            traced_frame: args for idx, (traced_frame, args) in enumerate(self.frames.items()) if idx == 0 or traced_frame is frame
        }
        sys.setprofile(Tracer.old_hook)

    @classmethod
    def no_recursive_names(cls) -> None:
        """
        Call this in the 'body' of a module (or in a function decorated with @module) to speed up its elaboration:

            from silicon.tracer import Tracer

            def body(self):
                Tracer.no_recursive_names()
                ...

        Normally the local variables of all functions called by 'body' give their names to wires and sub-modules in the generated RTL.
        After this call only the ones of 'body' itself do. This applies to the whole body of this module, even to functions that were
        called earlier, but not to any other module.
        """
        if cls.current is None:
            raise SyntaxErrorException("Tracer.no_recursive_names() can only be called from the body of a module")
        if cls.current.is_recursive:
            cls.current.stop_recursion(sys._getframe(1))
