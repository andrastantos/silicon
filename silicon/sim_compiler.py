"""
Compiled simulation of combinational modules.

Most combinational modules compute a simple expression of their inputs. Running them as generators takes a lot more time than what
that computation needs. So, if a module can describe what it does (see Module.get_sim_expressions), we generate a function, such as this:

    def create(get_unknown_sim_value, s0, s1, port0, s_out0, validate0):
      def run(now, delta):
        v0 = s0.value
        v1 = s1.value
        if v0 is None or v1 is None:
            out = validate0(get_unknown_sim_value(port0), port0)
        else:
            out = v0 & v1
        if out != s_out0.value:
            ...
            s_out0.change_value(out, now, delta)
      return run

The part after loading the inputs is repeated for every output. The source only depends on the shape of the module: what is specific to
an instance is passed to 'create'. This way, modules that have the same source can share the compiled code.

These functions are called at the same point (that is: rank) where the generator of the module would run.
"""
from typing import Any, Callable, Dict, List, Optional, Tuple
from collections import OrderedDict
from functools import lru_cache
import re

from .module import Module
from .exceptions import SimulationException, SyntaxErrorException

class _NotCompilable(Exception):
    pass

@lru_cache(maxsize=10000)
def _get_factory(source: str, module_name: str) -> Callable:
    """
    Returns the 'create' function from 'source'.

    Compiling the source is most of the work, but there are only a few different ones, even in large designs. The result doesn't refer
    to any net or module, so it can be shared by different simulations as well.
    """
    namespace = {}
    exec(compile(source, f"<compiled {module_name}>", "exec"), namespace)
    return namespace["create"]

class CompiledModule(object):
    __slots__ = ("rank", "run", "is_scheduled")
    def __init__(self, rank: float, run: Callable):
        self.rank = rank
        self.run = run # Takes the current time and the delta in which the output changes
        self.is_scheduled = False

def _has_valid_expression(module: Module) -> bool:
    """
    Returns False if a class overrides how the module is simulated, but inherits the (now wrong) expression.
    """
    if any(name in vars(module) for name in module.sim_expressions_describe):
        return False
    for cls in type(module).__mro__:
        if "get_sim_expressions" in vars(cls):
            return cls is not Module
        if any(name in vars(cls) for name in module.sim_expressions_describe):
            return False
    return False

def _is_expression_only(module: Module) -> bool:
    return type(module).simulate is Module.simulate and "simulate" not in vars(module)

def get_constant_values(netlist: 'Netlist') -> Dict['SimXNetState', int]:
    """
    Returns the values of all the nets that are driven by integer constants
    """
    from .constant import ConstantModule
    ret_val = {}
    for module in netlist.modules:
        if type(module) is ConstantModule and not module.output_port.is_composite():
            state = netlist.get_xnet_for_junction(module.output_port).sim_state
            if state.has_int_values and type(module.constant.value) is int:
                ret_val[state] = module.constant.value
    return ret_val

def _check_expressions(module: Module, expressions: Any) -> None:
    """
    Reports mistakes in what 'get_sim_expressions' returned. We don't fall back to 'simulate' for these: that would only make the module slow.
    """
    if not isinstance(expressions, dict):
        raise SyntaxErrorException(f"get_sim_expressions must return a dictionary of outputs and their expressions, not {expressions!r}", module)
    if len(expressions) == 0:
        return
    outputs = module.get_outputs()
    # NOTE: ports must be compared by their identity: '==' would be a comparison in the simulated hardware.
    output_ids = set(map(id, outputs.values()))
    if not all(id(port) in output_ids for port in expressions.keys()):
        raise SyntaxErrorException("get_sim_expressions returned an expression for something that is not an output of the module", module)
    missing = tuple(name for name, port in outputs.items() if port not in expressions)
    if len(missing) > 0:
        raise SyntaxErrorException(f"get_sim_expressions must return an expression for every output. Missing: {', '.join(missing)}", module)
    for name, port in outputs.items():
        if not isinstance(expressions[port], str):
            raise SyntaxErrorException(f"get_sim_expressions must return a string for output '{name}', not {expressions[port]!r}", module)

def compile_module(module: Module, netlist: 'Netlist', constants: Dict['SimXNetState', int], is_optional: bool) -> Optional[CompiledModule]:
    """
    Creates the function that simulates a combinational module, and subscribes it to the changes of its inputs.

    Returns None if the module has to be simulated by its 'simulate' method. If 'is_optional' is set, that's the case for
    all modules that have one.
    """
    from .number import is_number

    is_expression_only = _is_expression_only(module)
    if (is_optional and not is_expression_only) or not _has_valid_expression(module):
        return None

    inputs: Dict['SimXNetState', Tuple[str, bool]] = OrderedDict() # The name of the value, and if it needs to be converted to an integer
    outputs = module.get_outputs()
    output_ids = set(map(id, outputs.values()))

    def value_of(port: 'Junction') -> str:
        if port.is_composite():
            raise _NotCompilable("composite ports are not supported")
        if id(port) in output_ids:
            raise SyntaxErrorException(f"get_sim_expressions can only use the value of inputs. {port} is an output", module)
        state = netlist.get_xnet_for_junction(port).sim_state
        if state in constants:
            return f"({constants[state]})"
        if state not in inputs:
            net_type = port.get_net_type()
            if not state.has_int_values and not (is_number(net_type) and net_type.precision == 0): # The second one is for enums
                raise _NotCompilable("inputs must be integers or enums")
            inputs[state] = (f"v{len(inputs)}", not state.has_int_values)
        return inputs[state][0]

    try:
        if not module.is_combinational():
            raise _NotCompilable("it must be combinational")
        for port in outputs.values():
            if port.is_composite():
                raise _NotCompilable("composite ports are not supported")
            output_xnet = netlist.get_xnet_for_junction(port)
            source = output_xnet.get_source()
            # Outputs that nothing is connected to don't have a source
            is_driver = source is port or (source is None and output_xnet.num_junctions(include_source=False) == 1)
            if not is_driver or not output_xnet.sim_state.has_int_values:
                raise _NotCompilable("all outputs must be integers")
        expressions = module.get_sim_expressions(value_of)
        _check_expressions(module, expressions)
        if len(expressions) == 0:
            raise _NotCompilable("it returned no expressions")
    except _NotCompilable as ex:
        if is_expression_only and type(module).get_sim_expressions is not Module.get_sim_expressions:
            raise SimulationException(f"Module only has a 'get_sim_expressions' method, but that can't be used: {ex}", module)
        return None

    lines = []
    namespace = {"get_unknown_sim_value": module.get_unknown_sim_value}
    for idx, (input_state, (name, needs_conversion)) in enumerate(inputs.items()):
        namespace[f"s{idx}"] = input_state
        lines.append(f"    {name} = s{idx}.value")
        if needs_conversion:
            lines.append(f"    if {name} is not None: {name} = {name}.value")
    input_names = tuple(name for name, _ in inputs.values())
    for idx, port in enumerate(outputs.values()):
        expression = expressions[port]
        state = netlist.get_xnet_for_junction(port).sim_state
        namespace.update({f"port{idx}": port, f"s_out{idx}": state, f"validate{idx}": state.value_validator})
        # An output is only X because of the inputs that it depends on
        words = set(re.findall(r"\w+", expression))
        is_unknown = " or ".join(f"{name} is None" for name in input_names if name in words)
        if is_unknown:
            lines.append(f"    if {is_unknown}:")
            lines.append(f"        out = validate{idx}(get_unknown_sim_value(port{idx}), port{idx})")
            lines.append( "    else:")
            lines.append(f"        out = {expression}")
        else:
            lines.append(f"    out = {expression}")
        lines.append(f"    if out != s_out{idx}.value:")
        # This converts other types (such as bool) as well, and reports values that don't fit
        lines.append(f"        if out is not None and not (type(out) is int and {state.min_val} <= out <= {state.max_val}): out = validate{idx}(out, port{idx})")
        lines.append(f"        s_out{idx}.change_value(out, now, delta)")
    source = f"def create({', '.join(namespace.keys())}):\n  def run(now, delta):\n" + "\n".join(lines) + "\n  return run"
    try:
        run = _get_factory(source, type(module).__name__)(**namespace)
    except SyntaxError as ex:
        for name, port in outputs.items():
            try:
                compile(expressions[port], "<expression>", "eval")
            except SyntaxError as expression_ex:
                raise SyntaxErrorException(f"get_sim_expressions returned an invalid expression for output '{name}': '{expressions[port]}': {expression_ex}", module)
        raise SyntaxErrorException(f"get_sim_expressions returned an invalid expression: {ex}", module)

    # Combinational modules only have rank 0 if nothing drives their inputs. They still have to run after everything else in rank 0:
    # contrary to generators, their output changes immediately.
    compiled_module = CompiledModule(max(netlist.rank_map[module], 0.5), run)
    for input_state in inputs:
        input_state.compiled_listeners.append(compiled_module)
    return compiled_module
