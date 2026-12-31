from typing import Any, Callable, Dict, List, Optional, Tuple
import os
import sys
from .port import is_junction_base
from .utils import is_module

"""
Local variables of module bodies, and of the functions they call, are used to name wires and sub-modules in the generated RTL.
Python doesn't give us access to these, so we have to use 'sys.monitoring' to get to them.
"""

monitoring = sys.monitoring

class Tracer(object):
    """
    Calls a function and collects the local variables of that function and all others that it calls, directly or indirectly.

    What we don't want are the local variables of the internals of Silicon. So:
    - Functions within the library only count if they are called from the same file. These are the helpers of modules in the library.
      Methods of ports never do.
    - Functions called by something that doesn't count don't count either. These are callbacks from the library.
    - Dunder functions, lambdas and the decorators and context managers of Python don't count, but whatever they call does.
    - The rest of the Python standard library is ignored.

    Calls can be nested: a function that's called through another Tracer is not visible to the outer one.

    Performance matters a lot here: there are many thousands of function calls even in small designs, almost all of them internal to
    Silicon. Python allows us to disable monitoring for each function individually, after which there's no overhead at all for them.
    """
    library_path = os.path.dirname(os.path.abspath(__file__)) + os.sep
    python_path = os.path.dirname(os.path.abspath(os.__file__)) + os.sep

    # Files in the library without any helpers worth naming. We don't monitor anything in these, except for the bodies of modules.
    # This is only here for speed: everything works with files missing from this list.
    internal_files = {
        "__init__.py", "_fyeah.py", "adaptor.py", "aggregate.py", "auto_input.py", "back_end.py", "build_utils.py", "composite.py", "constant.py",
        "exceptions.py", "gates.py", "member_access.py", "module.py", "net_type.py", "netlist.py", "number.py", "ordered_set.py", "port.py",
        "primitives.py", "sil_enum.py", "simulator.py", "stack.py", "state_stack.py", "sym_table.py", "tracer.py", "trivial_adaptor.py", "utils.py"
    }
    body_names = ("body", "construct")
    # The files in the standard library that call user code as if it was called directly
    transparent_python_files = ("functools.py", "contextlib.py")

    current: Optional['Tracer'] = None
    tool_id: Optional[int] = None
    start_count: int = 0
    known_files: Dict[str, Tuple[bool, bool, bool]] = dict() # Results of _classify
    monitored_returns: Dict[int, Any] = dict() # Code objects by id (different functions can compare equal), that we monitor the return of

    def __init__(self):
        self.root = None # Whatever is called from this frame is what we're tracing
        self.call_count = 0
        # All the function calls in progress that count: the sequence number of the call and the arguments (None if we don't need the local variables)
        self.frames: Dict[Any, Tuple[int, Optional[Dict[str, Any]]]] = dict()
        # The local variables of the calls that are done, by sequence number
        self.local_variables: Dict[int, Dict[str, Any]] = dict()

    @staticmethod
    def _classify(file_name: str) -> Tuple[bool, bool, bool]:
        """
        Returns if the file is part of the library, if it's internal to it (or to Python), and if local variables of its functions are of interest
        """
        path = os.path.abspath(file_name)
        if path.startswith(Tracer.library_path):
            base_name = os.path.basename(path)
            # There's nothing worth naming in the bodies in module.py (DecoratorModule): they are part of the elaboration process.
            return True, base_name in Tracer.internal_files, base_name != "module.py"
        if file_name.startswith("<frozen ") or (path.startswith(Tracer.python_path) and "site-packages" not in path and "dist-packages" not in path):
            return False, os.path.basename(path) not in Tracer.transparent_python_files, False
        # Work around PyDev debugger inserting funky calls into our trace
        is_debugger = "/pydevd/" in path or "\\pydevd\\" in path
        return False, False, not is_debugger

    @staticmethod
    def _get_file_info(code) -> Tuple[bool, bool, bool]:
        try:
            return Tracer.known_files[code.co_filename]
        except KeyError:
            file_info = Tracer.known_files[code.co_filename] = Tracer._classify(code.co_filename)
            return file_info

    @staticmethod
    def _on_start(code, instruction_offset) -> Any:
        """
        Called at the beginning of every function that's not disabled
        """
        is_library, is_internal, is_interesting = Tracer._get_file_info(code)
        if is_internal and not (is_library and code.co_name in Tracer.body_names):
            return monitoring.DISABLE
        self = Tracer.current
        if self is None:
            return
        frame = sys._getframe(1)
        caller = frame.f_back
        if caller is not self.root:
            if caller not in self.frames:
                return
            if is_library and (code.co_filename != caller.f_code.co_filename or is_junction_base(frame.f_locals.get("self", None))):
                return
        args = None
        if is_interesting and not code.co_name.startswith(("__", "<")):
            arg_count = code.co_argcount + code.co_kwonlyargcount
            args = dict()
            if arg_count > 0:
                local_variables = frame.f_locals
                for name in code.co_varnames[:arg_count]:
                    args[name] = local_variables[name]
        self.frames[frame] = (self.call_count, args)
        self.call_count += 1
        if id(code) not in Tracer.monitored_returns:
            Tracer.monitored_returns[id(code)] = code
            monitoring.set_local_events(Tracer.tool_id, code, monitoring.events.PY_RETURN)

    @staticmethod
    def _on_return(code, instruction_offset, ret_val) -> None:
        """
        Called just before functions return that counted at least once
        """
        self = Tracer.current
        if self is None:
            return
        frame = sys._getframe(1)
        if frame in self.frames:
            self._collect(frame)
            # Must not hold on to the frame: it keeps all of its local variables alive
            del self.frames[frame]

    def _collect(self, frame) -> None:
        """
        Stores the wires and modules in the local variables of a function
        """
        call_idx, args = self.frames[frame]
        if args is None:
            return
        # Arguments are just another name for something that the caller has, unless they got replaced
        local_variables = {
            name: value for name, value in frame.f_locals.items()
            if name != "self" and (is_junction_base(value) or is_module(value)) and (name not in args or args[name] is not value)
        }
        # The first one is the function we were asked to call. That's always included, so that it can be told from the rest.
        if len(local_variables) > 0 or call_idx == 0:
            self.local_variables[call_idx] = {name: local_variables[name] for name in sorted(local_variables.keys())}

    @staticmethod
    def start() -> None:
        """
        Starts monitoring. Can be called several times, in which case 'stop' has to be called just as many times.

        Tracer.call does this too, but starting and stopping is slow. So call this once for the whole elaboration.
        """
        if Tracer.start_count == 0:
            # 3 and 4 are the ones without a pre-defined purpose. The rest is for debuggers, coverage tools, profilers and optimizers.
            for tool_id in (3, 4, 5, 2, 1, 0):
                if monitoring.get_tool(tool_id) is None:
                    break
            else:
                raise RuntimeError("Can't find names for wires: all tool IDs of sys.monitoring are in use")
            monitoring.use_tool_id(tool_id, "silicon")
            Tracer.tool_id = tool_id
            monitoring.register_callback(tool_id, monitoring.events.PY_START, Tracer._on_start)
            monitoring.register_callback(tool_id, monitoring.events.PY_RETURN, Tracer._on_return)
            monitoring.set_events(tool_id, monitoring.events.PY_START)
        Tracer.start_count += 1

    @staticmethod
    def stop() -> None:
        assert Tracer.start_count > 0
        Tracer.start_count -= 1
        if Tracer.start_count == 0:
            monitoring.set_events(Tracer.tool_id, monitoring.events.NO_EVENTS)
            for code in Tracer.monitored_returns.values():
                monitoring.set_local_events(Tracer.tool_id, code, monitoring.events.NO_EVENTS)
            Tracer.monitored_returns.clear()
            monitoring.register_callback(Tracer.tool_id, monitoring.events.PY_START, None)
            monitoring.register_callback(Tracer.tool_id, monitoring.events.PY_RETURN, None)
            monitoring.free_tool_id(Tracer.tool_id)
            Tracer.tool_id = None

    @staticmethod
    def call(fn: Callable, /, *args, **kwargs) -> Tuple[Any, List[Dict[str, Any]]]:
        """
        Calls 'fn'. Returns its return value and the wires and modules in the final local variables of all the function calls that count.
        Callers come before the functions they call.
        """
        tracer = Tracer()
        tracer.root = sys._getframe()
        outer_tracer = Tracer.current
        Tracer.start()
        try:
            Tracer.current = tracer
            try:
                ret_val = fn(*args, **kwargs)
            finally:
                Tracer.current = outer_tracer
            # What's left are functions terminated by an exception and unfinished generators
            for frame in tracer.frames:
                tracer._collect(frame)
            return ret_val, [tracer.local_variables[idx] for idx in sorted(tracer.local_variables.keys())]
        finally:
            Tracer.stop()
            # Break reference loops
            tracer.root = None
            tracer.frames.clear()
