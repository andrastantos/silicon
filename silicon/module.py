# We will be able to rework generic modules when https://www.python.org/dev/peps/pep-0637/ becomes reality (currently targeting python 3.10)
# Well, that PEP got rejected, so I guess there goes that...
from typing import Union, Set, Tuple, Dict, Any, Optional, List, Iterable, Generator, Sequence, Callable, NamedTuple
import typing
from collections import OrderedDict
from .port import Junction, Port, Output, Input, Wire, JunctionBase, is_port, is_junction_base, EdgeType
from .net_type import NetType, NetTypeMeta
from .utils import is_junction, str_block, TSimEvent, ContextMarker, first, Context
from .tracer import Tracer
from .netlist import Netlist
from enum import Enum
from .ordered_set import OrderedSet
from .memory_style import MemoryStyle
from .exceptions import SimulationException, SyntaxErrorException, InvalidPortError
from threading import RLock
from functools import lru_cache, update_wrapper
from pathlib import Path
from itertools import chain
from .utils import is_input_port, is_output_port, is_wire, is_module, fill_arg_names, is_iterable, MEMBER_DELIMITER, first, implicit_adapt, convert_to_junction
from .utils import ScopedAttr
from .state_stack import StateStackElement
from inspect import Parameter, signature
import inspect

def has_port(module: 'Module', name: str) -> bool:
    return name in module.get_ports().keys()

@lru_cache(maxsize=None)
def _get_file_and_folder_name(filename: str) -> Tuple[str, str]:
    filepath = Path(filename).absolute()
    return filepath.name, filepath.parent.name

class InlineBlock(object):
    def __init__(self, target_ports: Port):
        self.target_ports = target_ports
    def set_target_ports(self, target_ports: Port):
        self.target_ports = target_ports

class InlineExpression(InlineBlock):
    def __init__(self, target_port: Port, expression: str, precedence: int, back_end_width: Optional[int] = None, back_end_signed: Optional[bool] = None):
        """
        'back_end_width' and 'back_end_signed' are what the target language makes of the expression on its own. None means that they are the same
        as for the type of 'target_port'.
        """
        super().__init__((target_port, ))
        self.expression = expression
        self.precedence = precedence
        self.back_end_width = back_end_width
        self.back_end_signed = back_end_signed
    def get_inline_assignments(self, back_end: 'BackEnd') -> str:
        assert len(self.target_ports) == 1
        return f"assign {first(first(self.target_ports).get_interface_names())} = {self.expression};\n"
    def inline(self, scope: 'Module', netlist: 'Netlist', back_end: 'BackEnd') -> Optional[str]:
        assert len(self.target_ports) == 1
        inline_port = first(self.target_ports)
        assert not inline_port.is_composite()
        xnet = netlist.get_xnet_for_junction(inline_port)
        xnet.add_rhs_expression(scope, self.expression, self.precedence, self.back_end_width, self.back_end_signed, back_end)
        inline_port_name = xnet.get_lhs_name(scope, back_end, allow_implicit=False)
        if inline_port_name is not None:
            return f"{xnet.generate_assign(inline_port_name, self.expression, back_end)}\n"
        else:
            return None


def get_connection_expression(port: Port, back_end: 'BackEnd', target_namespace: 'Module') -> str:
    """
    Returns the expression that 'port', an input of an instance in 'target_namespace', is connected to.
    """
    from .number import is_number, has_exact_width
    from .sil_enum import is_enum
    assert back_end.language == "SystemVerilog"

    expression, precedence = port.get_rhs_expression(back_end, target_namespace)
    # A narrower signed expression should get sign-extended to the width of the port, but Icarus Verilog fills it up with zeros. It only does
    # the right thing for names. Version 12 also sign-extends some of the unsigned ones, such as "$unsigned(3'($signed(a)))".
    # Enums have a cast, if they are enums in the generated code as well: nothing can be added to that.
    if (
        port.is_specialized() and is_number(port.get_net_type()) and not (back_end.support_enum and is_enum(port.get_net_type())) and
        not expression.isidentifier() and not has_exact_width(port, back_end, target_namespace)
    ):
        expression, _ = back_end.wrap_expression(expression, precedence, back_end.get_operator_precedence("+", False))
        expression = f"{expression} + {port.get_num_bits()}'{'s' if port.signed else ''}b0"
    return expression


def inline_statement_from_expression(back_end: 'BackEnd', target_namespace: 'Module', expr: Union[InlineExpression, str], output_port: Port):
    assert back_end.language == "SystemVerilog"

    output_name = output_port.get_lhs_name(back_end, target_namespace)
    assert output_name is not None
    if isinstance(expr, str):
        return InlineStatement((output_port, ), f"assign {output_name} = {expr};\n")
    else:
        return InlineStatement((output_port, ), f"assign {output_name} = {expr.expression};\n")

class InlineStatement(InlineBlock):
    def __init__(self, target_ports: Sequence[Port], statement = str):
        super().__init__(target_ports)
        self.statement = statement
    def get_inline_assignments(self, back_end: 'BackEnd') -> str:
        return self.statement
    def inline(self, scope: 'Module', netlist: 'Netlist', back_end: 'BackEnd') -> Optional[str]:
        return self.statement if self.statement != "" else None

class InlineComposite(InlineBlock):
    def __init__(self, target_port: Port, member_inlines: Sequence[InlineBlock] = []):
        super().__init__((target_port, ))
        self.member_inlines = list(member_inlines)
    def add_member_inlines(self, member_inlines: Sequence[InlineBlock]):
        self.member_inlines += member_inlines
    def get_inline_assignments(self, back_end: 'BackEnd') -> str:
        ret_val = ""
        for member in self.member_inlines:
            ret_val += member.get_inline_assignments(back_end)
        return ret_val
    def inline(self, scope: 'Module', netlist: 'Netlist', back_end: 'BackEnd') -> Optional[str]:
        ret_val = ""
        for member in self.member_inlines:
            member_inline = member.inline(scope, netlist, back_end)
            # Members without a name don't need an assignment: their expression is used directly, or they aren't used at all
            if member_inline is not None:
                ret_val += member_inline
                if ret_val[-1] != "\n":
                    ret_val += "\n"
        return ret_val if ret_val != "" else None

class GlobalSymbolTable(object):
    def __init__(self):
        self.modules: Dict[str, Module] = OrderedDict()
        self.variants: Dict[type, Set[Module]] = OrderedDict()
    def add_module(self, module: 'Module') -> None:
        self.modules
    def find_module(self, module: 'Module') -> bool:
        pass

class ClockedSimExpressions(NamedTuple):
    """
    What Module._get_clocked_sim_expressions returns
    """
    clock_port: 'Junction'
    edge: EdgeType
    condition: str
    values: Dict['Junction', str]
    initialize: Optional[Callable[[], None]] = None

class Module(object):
    _in_new = False
    _in_new_lock = RLock()
    # Since we don't want to muddy the RTL description with explicit parentage passing, we need to pass this information from parents' body() to childs __init__ over a global.
    # Not the most elegant, but I had no better idea. This however prevents true multi-threaded behavior

    ignore_caller_filenames = ["tracer.py", "module.py", "number.py", "port.py", "utils.py"]
    ignore_caller_libs= ["silicon"]
    ignore_callers = ["wrapper", "__init__"]

    class Context(StateStackElement):
        def __init__(self, context: 'Module'):
            self.context = context

    def __new__(cls, /, *args, **kwargs):
        NetTypeMeta.assert_on_eq = True
        with cls._in_new_lock:
            if not cls._in_new:
                # For a non-generic module, all parameters are passed on to the __call__ function.
                # If we don't have *any* parameters passed in however, we'll return the object itself.
                if len(args) == 0 and len(kwargs) == 0:
                    ret_val = super().__new__(cls)
                    return ret_val
                else:
                    # Need to call __call__, but for that, we need an instance first.
                    with ScopedAttr(cls, "_in_new", True):
                        instance = cls()
                    ret_val = instance(*args, **kwargs)
                    return ret_val
            else:
                return super().__new__(cls)

    def __init__(self, /, *args, **kwargs):
        if Context.current() != Context.elaboration:
            raise SyntaxErrorException(f"Can't instantiate module outside of elaboration context")
        self.custom_parameters = OrderedDict()
        self._impl = Module.Impl(self, super().__setattr__, *args, **kwargs)
        self._impl._init_phase2(*args, **kwargs)

    def get_sub_modules(self) -> Sequence['Module']:
        return self._impl.get_sub_modules()
    def get_ports(self) -> 'OrderedDict[str, Port]':
        return self._impl.get_ports()
    def get_inputs(self) -> 'OrderedDict[str, Port]':
        return self._impl.get_inputs()
    def get_positional_inputs(self) -> 'OrderedDict[str, Port]':
        return self._impl.get_positional_inputs()
    def get_outputs(self) -> 'OrderedDict[str, Port]':
        return self._impl.get_outputs()
    def get_positional_outputs(self) -> 'OrderedDict[str, Port]':
        return self._impl.get_positional_outputs()
    def get_wires(self) -> 'OrderedDict[str, Wire]':
        return self._impl.get_wires()
    def get_junctions(self) -> 'OrderedDict[str, Junction]':
        return self._impl.get_junctions()
    def get_default_name(self, scope: object) -> str:
        return "u"

    def set_rtl_attributes(self, **attributes: Union[str, int]) -> 'Module':
        """
        Adds attributes to this instance in the generated RTL, exactly as they are given:

            self.alu = Alu().set_rtl_attributes(keep_hierarchy="yes")

            (* keep_hierarchy = "yes" *) Alu alu (

        Values are the same as for nets (see 'JunctionBase.set_rtl_attributes'). Some modules use the attributes for something in their
        body instead (see 'has_instance_attributes').

        It can be called several times, but an attribute can only have a single value. Returns the module.
        """
        for name, value in attributes.items():
            if not isinstance(value, (str, int)):
                raise SyntaxErrorException(f"RTL attribute {name} of {self} must be a string, an integer or a bool. It is {value!r}")
        self._impl.add_instance_attributes(attributes)
        return self

    def mark(self, mark: str, **arguments: Any) -> 'Module':
        """
        Tells the back-end something about the purpose of this instance. This works the same way as for nets (see 'JunctionBase.mark'): the
        method of the back-end with the name 'mark' gets the module and the arguments. Returns the module.

        A mark never changes what the module does, so back-ends can ignore it.
        """
        if not mark.startswith("mark_"):
            raise SyntaxErrorException(f"The name of a mark must start with 'mark_'. It is '{mark}'")
        if not self.accepts_mark(mark):
            raise SyntaxErrorException(f"{mark} doesn't apply to {self}. Use 'mark_default' to set it for the modules inside")
        self._impl.add_instance_mark(mark, arguments)
        return self

    def mark_default(self, mark: str, **arguments: Any) -> 'Module':
        """
        Sets a mark for all the modules inside of this one that accept it (see 'accepts_default_mark'), including this one.

        It's only a default: the same mark on a module that's closer, or on the module itself, replaces it. Returns the module.
        """
        if not mark.startswith("mark_"):
            raise SyntaxErrorException(f"The name of a mark must start with 'mark_'. It is '{mark}'")
        self._impl.add_default_mark(mark, arguments)
        return self

    def accepts_mark(self, mark: str) -> bool:
        """
        Returns False if the mark makes no sense on this module itself. Unknown marks are accepted: these can be for a custom back-end.
        """
        return mark != "mark_memory_style" # Only for memories, which override this

    def accepts_default_mark(self, mark: str, **arguments: Any) -> bool:
        """
        Returns True if this module uses the mark if it's set by 'mark_default' on a module around it, or on the module itself
        """
        return False

    def mark_memory_style(self, style: MemoryStyle) -> 'Module':
        """
        Tells the synthesis tool what kind of memory to use for all the memories inside of this module, or for this one, if it's a memory:

            self.ram = Memory(config).mark_memory_style(MemoryStyle.block)
            self.core = Core().mark_memory_style(MemoryStyle.distributed)

        The style that's closest to the memory counts. The back-end for the tool turns this into an attribute (see 'mark'). Returns the module.
        """
        if not isinstance(style, MemoryStyle):
            raise SyntaxErrorException(f"The memory style of {self} must be a MemoryStyle. It is {style!r}")
        return self.mark_default("mark_memory_style", style=style)

    def has_instance_attributes(self) -> bool:
        """
        Returns True if the attributes of this module belong in front of its instance. Modules that use them in their body return False. For
        these, instances with different attributes or marks don't share their body.
        """
        return True



    def __call__(self, *args, **kwargs) -> Union[Port, Tuple[Port]]:
        scope = self._impl.parent
        if scope is None and (len(args) > 0 or len(kwargs) > 0):
            raise SyntaxErrorException(f"Can't use call-style instantiation with port-bindings of top level module")
        if Context.current() != Context.elaboration:
            raise SyntaxErrorException(f"Can't bind module using call-syntax outside of elaboration context")

        def do_call() -> Union[Port, Tuple[Port]]:
            my_positional_inputs = tuple(self._impl.get_positional_inputs().values())
            if self._impl.is_interface_frozen():
                raise SyntaxErrorException("Can't change port list after module interface is frozen")
            for idx, arg in enumerate(args):
                if idx >= len(my_positional_inputs):
                    try:
                        name, port = self.create_positional_port_callback(idx, net_type=None)
                        assert port is not None
                        if not is_port(port):
                            raise SyntaxErrorException("create_positional_port_callback should return a 'Port' instance")
                        self._impl._set_no_bind_attr(name, port)
                    except InvalidPortError:
                        raise SyntaxErrorException(f"Module {self} doesn't support dynamic creation of more positional ports")
                    my_positional_inputs = tuple(self._impl.get_positional_inputs().values())
                my_positional_inputs[idx]._check_unbound()
                my_positional_inputs[idx].set_source(arg, scope)
            for arg_name, arg_value in kwargs.items():
                if not has_port(self, arg_name):
                    self.create_named_port(arg_name)
                if arg_value is not None:
                    port = getattr(self, arg_name)
                    port._check_unbound()
                    port.set_source(arg_value, scope)
            ret_val = tuple(self._impl.get_positional_outputs().values())
            if len(ret_val) == 1:
                return ret_val[0]
            return ret_val

        if self._impl.parent is not None:
            ret_val = do_call()
            return ret_val
        else:
            return do_call()

    def __setattr__(self, name, value) -> None:
        # Short-circuit the __set_attr__ call from the update phase of the '<<=' operator
        # This is generally safe: if nothing changes, well, nothing changes.
        if name in self.__dict__ and self.__dict__[name] is value:
            return
        if "_impl" not in self.__dict__:
            super().__setattr__(name, value)
        elif "setattr__impl" in self._impl.__dict__:
            self._impl.setattr__impl(name, value)
        else:
            super().__setattr__(name, value)

    def __getattr__(self, name) -> Any:
        # This gets called in the following situation:
        #    my_module.dynamic_port <<= 42
        # where dynamic_port is something that normally would get created by create_named_port_callback.
        # TODO: what to do during simulation??
        if Context.current() == Context.elaboration:
            try:
                return self._impl._create_named_port(name)
            except InvalidPortError:
                pass
        # Python uses 'name' and 'obj' to suggest a similar name
        raise AttributeError(f"Module '{type(self).__name__}' has no port or attribute '{name}'", name=name, obj=self)

    def create_named_port_callback(self, name: str, net_type: Optional['NetType'] = None) -> Optional[Port]:
        """
        Called by the framework to dynamically create ports.

        If the default mechanism of port-creation is to be used, return None.
        If the port should not be created, raise InvalidPortError
        If the port is successfully created, it should be returned, and *NOT* added to 'self' as an attribute
        """
        return None

    def create_positional_port_callback(self, idx: int, net_type: Optional['NetType'] = None) -> Tuple[str, Port]:
        """
        Called by the framework to dynamically create ports.

        If the port can't be created, raise InvalidPortError
        If the port is successfully created, it should be returned along with it's name, and *NOT* added to 'self' as an attribute
        """
        raise InvalidPortError

    def body(self) -> None:
        pass
    def construct(self) -> None:
        pass

    def get_inline_block(self, back_end: 'BackEnd', target_namespace: 'Module') -> Generator[InlineBlock, None, None]:
        """
        If inlining on a per-output level is supported, yields a tuple for each output containing either an inline statement or expression.

        An inline expression is something that can be inlined into other expressions, while an inline statement is something that can be placed in the
        encompassing block.

        For example, an and gate, would return '(ina & inb)' as an inline expression.
        It could also chose to support an inline statement and return 'assign out = ina & inb;\n'.

        A register would not support inline expressions and would return 'always @(posedge clk) out <= in;\n" as an inline statement.

        The default implementation is to not support inlineing, thus not yielding anything.
        """
        return
        # NOTE: the hack of the unreachable yield expression to inform the Python interpreter of the fact that the function is a
        #       generator even though it never actually yields anything.
        yield

    def simulate(self) -> TSimEvent:
        """
        Called when the simulation starts.
        Should yield:
            - A port or a sequence of port objects to wait on. Any change of any of the listed ports will trigger the execution of the rest of the function.
            - An integer to wait for the specified amount of time.
        If the function ever returns, it is assumed that the module does't need any more notifications
        and will not be called again in the current simulation run.

        This method needs to be overwritten for all modules which include custom behavior.
        Because signal value propagation happens automatically through the netlist during simulation,
        if a module contains a pure netlist (like most modules do), the 'simulate' function can and should
        be left empty.

        Apart from primitives, most test-bench modules will implement this method to drive stimulus and test resposnes.
        """
        pass
    sim_expressions_describe = ("simulate", )
    """
    The methods that 'get_sim_expressions' (or '_get_clocked_sim_expressions') is an alternative of. If a sub-class overrides any of
    these, but not 'get_sim_expressions', the inherited expressions are not used.

    If 'simulate' calls other methods of the module that do something that the expressions do as well, those must be listed too.
    Methods that the expressions also depend on, such as 'get_unknown_sim_value', don't need to be.
    """

    def get_sim_expressions(self, value_of: Callable[['Junction'], str]) -> Dict['Junction', str]:
        """
        Combinational modules can implement this to make their simulation faster.

        Returns the value of each output as a Python expression. For instance:

            def get_sim_expressions(self, value_of):
                a, b = value_of(self.a), value_of(self.b)
                return {
                    self.sum: f"{a} ^ {b}",
                    self.carry: f"{a} & {b}",
                }

        'value_of' returns the text that stands for the value of an input in the expressions.

        Either all outputs must be listed, or none of them: if the result is empty, the 'simulate' method is used.

        The expressions are evaluated every time any of these inputs change. All values are integers: for enums, that's their numeric
        value. If any of the inputs that an expression uses is X, 'get_unknown_sim_value' is called for that output instead. The result
        of an expression can be None for X.

        They're not used if the module has fractional or composite ports: the 'simulate' method is needed for these. Other modules
        don't need a 'simulate' method. If they have one, it must give the same results.
        """
        return {}

    def get_unknown_sim_value(self, output: 'Junction') -> Any:
        """
        Returns the value of an output, if any of the inputs that its expression uses is X. See 'get_sim_expressions'.
        Use the 'sim_value' of the inputs to compute it.

        The default is that the output is X as well.
        """
        return None

    def _get_clocked_sim_expressions(self, value_of: Callable[[Any], str]) -> Optional['ClockedSimExpressions']:
        """
        The same as 'get_sim_expressions' for modules that only do something at one edge of a clock, such as registers.

        Returns None if the 'simulate' method must be used.

        - 'value_of' accepts anything that's not a port as well. These are used as constants.
        - Composite outputs must be listed by their (leaf) members.
        - The outputs only change if the condition is true. If any of the inputs in the condition is X, 'get_unknown_sim_value' is
          called for all outputs. These inputs must be integers.
        - 'get_unknown_sim_value' is called for an output if any of the inputs in its expression is X, or changes together with the clock.
          Inputs that only the condition uses are not checked for that: their new value is used.
        - If the clock changes from or to X, all outputs become X.
        - 'initialize' is called at the start of the simulation, when constants and simple logic already have their values. The module
          ignores its clock until then.
        """
        return None

    def has_exact_width(self, output_port: 'Junction', back_end: 'BackEnd', target_namespace: 'Module') -> bool:
        """
        Returns True if the inline expression generated for 'output_port' (a Number) is known to have as many bits as its type has.

        If it returns False, the expression gets cast to the right size where its width matters, such as in concatenations.
        Returning False is always safe.

        The default implementation is for expressions that are as wide as their widest operand, which is the case for most
        operators. If the expression reported a smaller width than that of the output, it got padded (see XNet.get_rhs_expression).
        """
        from .number import is_number, has_exact_width

        inputs = tuple(self.get_inputs().values())
        if len(inputs) == 0:
            return True
        if not all(input.is_specialized() and is_number(input.get_net_type()) for input in inputs):
            return False
        xnet = target_namespace._impl.netlist.get_xnet_for_junction(output_port)
        _, _, back_end_width, _ = back_end.get_net_state(xnet, target_namespace).rhs_expression
        if back_end_width > output_port.length:
            return False
        is_padded = back_end_width < output_port.length
        if not is_padded and max(input.length for input in inputs) != output_port.length:
            return False
        return all(has_exact_width(input, back_end, target_namespace) for input in inputs)

    def get_replacement(self) -> Optional[Callable[[], Any]]:
        """
        Called when the types of all inputs are known, before 'body'. Modules with a single output can return a function here, that
        creates something else to be used instead of them. It's called in the scope of the module that this one is in, and returns what
        drives the output from then on.

        The default is None: the module is used as it is.
        """
        return None

    def is_combinational(self) -> bool:
        """
        Returns True if the module is purely combinational, False otherwise

        Default implementation is to return False, as that's the safe assumption.
        """
        return False

    def __str__(self) -> str:
        if "_impl" in self.__dict__:
            return self._impl.get_diagnostic_name(add_location = True)
        else:
            return f"Module object {type(self)} under construction"

    def __repr__(self) -> str:
        if "_impl" in self.__dict__:
            return self._impl.get_diagnostic_name(add_location = True)
        else:
            return f"Module object {type(self)} under construction"

    def get_inner_objects(self, name) -> Sequence[Any]:
        return self._impl.netlist.symbol_table[self].get_objects(name)

    def generate(self, netlist: 'Netlist', back_end: 'BackEnd') -> str:
        """
        Default implementation is to generate recursive sub-modules. Primitives will override this behavior to terminate the recursion
        """

        assert back_end.language == "SystemVerilog", "Unknown back-end specified: {}".format(back_end.language)
        ret_val = ""
        """
        The type of module interface we're after is something like this:
        Module alu (
            input  logic [g_width-1:0] p_in_a,
            input  logic [g_width-1:0] p_in_b,
            input  logic [7:0]         p_in_op,

            output logic [g_width-1:0] p_out_result
        );
        """

        rtl_header = ""
        rtl_inline_assignments = ""
        rtl_instantiations = ""
        rtl_wire_definitions = ""
        rtl_wire_assignments = ""

        # Iterate through all the sub-modules and collect all their outputs (which will need wires)
        # Also create instance names for each sub-module
        # TODO: Iterate through all self ports, see if aliases need to be created. If so, generate required
        #       signals and assign statements
        # TODO: for multiple aliases, shouldn we generate 'assign' or 'alias' statements?

        # First, we iterate through all the sub-modules and either generate instances or record inline expressions.
        # This becomes the core of the module RTL, but needs to be preceded by all the wire definitions and
        # followed by some residual assignments

        # We support inlining, but for some reason we're asked to generate a module. In that case we simply inline all of our outputs
        # into our body...
        self_inline_support = False
        for inline_block in self.get_inline_block(back_end, self):
            self_inline_support = True
            rtl_inline_assignments += inline_block.get_inline_assignments(back_end)

        # Attributes by the name of the net that gets them
        rtl_attributes = {}

        if not self_inline_support:
            xnet_attributes = self._impl.get_xnet_attributes(back_end)
            back_end.modules_with_net_attributes.add(self)
            for xnet in xnet_attributes.keys():
                xnet.force_declaration(self, back_end)

            # Mark all inputs assigned and all outputs used in this scope.
            interface_port_names = set()
            for port_name, port in self.get_ports().items():
                xnets = self._impl.netlist.get_xnets_for_junction(port, port_name)
                for name, (xnet, junction) in xnets.items():
                    if is_output_port(junction):
                        xnet.use_name(self, name, back_end)
                    elif is_input_port(junction):
                        xnet.assign_name(self, name, back_end)
                    else:
                        assert False
                    interface_port_names.add(name) # This used to be port.interface_name. There's no direct equivalent for it in this new world though...

            for sub_module in self._impl._sub_modules:
                has_inline_support = False
                for inline_block in sub_module.get_inline_block(back_end, self):
                    has_inline_support = True
                    for inline_port in inline_block.target_ports:
                        assert is_output_port(inline_port)
                    inline_str: str = inline_block.inline(self, self._impl.netlist, back_end)
                    if inline_str is not None:
                        if inline_str[-1] != "\n":
                            inline_str += "\n"
                        rtl_inline_assignments += inline_str
                if has_inline_support:
                    sub_module._impl.check_unused_instance_attributes()
                    sub_module._impl.check_unused_net_attributes(back_end)
                else:
                    module_class_name = back_end.get_module_name(sub_module)

                    if rtl_instantiations != "":
                        rtl_instantiations += "\n"
                    if sub_module.has_instance_attributes():
                        rtl_instantiations += back_end.generate_attributes(sub_module._impl.get_instance_attributes(back_end))
                    rtl_instantiations += f"{module_class_name} {sub_module._impl.get_name()} (\n"
                    with back_end.indent_block():
                        sub_module_ports = sub_module.get_ports()
                        last_port_idx = len(sub_module_ports) - 1
                        for idx, (sub_module_port_name, sub_module_port) in enumerate(sub_module_ports.items()):
                            if (
                                sub_module_port.is_deleted() or
                                (sub_module_port.is_optional() and not sub_module_port.has_driver(allow_non_auto_inputs=True))
                            ):
                                continue
                            if sub_module_port.is_composite():
                                members = sub_module_port.get_leaf_member_junctions()
                                last_sub_idx = len(members)
                                for sub_idx, sub_module_port_member in enumerate(members):
                                    # Only the leaves are ports in the generated module: with nested composites
                                    # (an Array of Structs), skip the intermediate members.
                                    if sub_module_port_member.is_composite():
                                        continue
                                    if is_output_port(sub_module_port_member):
                                        # We only generate bindings for output ports if they drive their XNet in this scope
                                        # !!!!!!!!!
                                        # Actually, this is not needed. I keep the code in here as it might be used
                                        # To clean the generated RTL up a bit, but that's all it's purpose now that
                                        # TransparentAdaptors are added
                                        #my_xnet = netlist.get_xnet_for_junction(sub_module_port_member)
                                        #xnet_source = my_xnet.get_source()
                                        #if not my_xnet.is_source(sub_module_port_member) and (xnet_source is None or self in xnet_source.get_sink_scopes()):
                                        #    print(f"WARNING: deleting output port due to multiple drivers {module_class_name} {sub_module._impl.get_name()} {first(sub_module_port_member.get_interface_names())}")
                                        #    continue
                                        source_str = sub_module_port_member.get_lhs_name(back_end, self)
                                        # Unconnected outputs are simply left out of the instance
                                        if source_str is None:
                                            continue
                                    elif is_input_port(sub_module_port_member):
                                        source_str = get_connection_expression(sub_module_port_member, back_end, self)
                                    else:
                                        assert False
                                    rtl_instantiations += back_end.indent(f".{first(sub_module_port_member.get_interface_names())}({source_str})")
                                    if idx != last_port_idx or sub_idx != last_sub_idx:
                                        rtl_instantiations += ","
                                    rtl_instantiations += "\n"
                                rtl_instantiations += "\n"
                            else:
                                if is_output_port(sub_module_port):
                                    # We only generate bindings for output ports if they drive their XNet in this scope
                                    # !!!!!!!!!
                                    # Actually, this is not needed. I keep the code in here as it might be used
                                    # To clean the generated RTL up a bit, but that's all it's purpose now that
                                    # TransparentAdaptors are added
                                    #my_xnet = netlist.get_xnet_for_junction(sub_module_port)
                                    #xnet_source = my_xnet.get_source()
                                    #if not my_xnet.is_source(sub_module_port) and (xnet_source is None or self in xnet_source.get_sink_scopes()):
                                    #    print(f"WARNING: deleting output port due to multiple drivers {module_class_name} {sub_module._impl.get_name()} {sub_module_port_name}")
                                    #    continue
                                    source_str = sub_module_port.get_lhs_name(back_end, self)
                                    # Unconnected outputs are simply left out of the instance
                                    if source_str is None:
                                        continue
                                elif is_input_port(sub_module_port):
                                    source_str = get_connection_expression(sub_module_port, back_end, self)
                                else:
                                    assert False
                                rtl_instantiations += back_end.indent(f".{sub_module_port_name}({source_str})")
                                if idx != last_port_idx:
                                    rtl_instantiations += ","
                                rtl_instantiations += "\n"
                    while rtl_instantiations[-1] in "\n,":
                        rtl_instantiations = rtl_instantiations[:-1]
                    rtl_instantiations += "\n);\n"
                if not has_inline_support and self not in back_end.generated_modules:
                    back_end.modules_to_generate.add(sub_module)

            # By now, it's known which name of the nets has the driver
            for xnet, attributes in xnet_attributes.items():
                rtl_attributes[xnet.get_best_name(self, back_end)] = attributes

            # Next, generate all the required wire definitions.
            for xnet in self._impl.netlist.get_xnets_for_module(self):
                if xnet.get_net_type() is not None:
                    is_driven = xnet.is_driven_in(self, back_end)
                    if not is_driven and xnet.get_explicit_names(self, back_end, add_used=True, add_assigned=True, exclude_assigned=False) is None:
                        # An unconnected input that's not in the generated code either. Asking for its expression would mark its name as used.
                        continue
                    xnet_rhs_expression, _ = xnet.get_rhs_expression(self, back_end)
                    names = xnet.get_explicit_names(self, back_end, add_used=True, add_assigned=True, exclude_assigned=False)
                    if names is not None:
                        for name in names:
                            if name not in interface_port_names:
                                attributes = back_end.generate_attributes(rtl_attributes.get(name, {}))
                                rtl_wire_definitions += f"{attributes}{xnet.get_net_type().generate_type_ref(back_end)} {name};\n"
                    names = xnet.get_explicit_names(self, back_end, add_used=True, add_assigned=False, exclude_assigned=True)
                    if names is not None:
                        for name in names:
                            # Without a driver, the expression is one of the names. That one stays unconnected.
                            if is_driven or name != xnet_rhs_expression:
                                rtl_wire_assignments += f"{xnet.generate_assign(name, xnet_rhs_expression, back_end)}\n"

        rtl_header = self._impl.generate_module_header(back_end, rtl_attributes)

        with back_end.indent_block():
            ret_val = (
                str_block(rtl_header, "", "\n\n") +
                str_block(back_end.indent(rtl_wire_definitions), "", "\n") +
                str_block(back_end.indent(rtl_inline_assignments), "", "\n") +
                str_block(back_end.indent(rtl_instantiations), "", "\n") +
                str_block(back_end.indent(rtl_wire_assignments), "", "") +
                "endmodule"
            )
        return ret_val

    def generate_module_header(self, back_end: 'BackEnd') -> str:
        """
        Returns the start of the module, up to and including the ports. It's for modules that have their own 'generate'.
        """
        back_end.modules_with_port_attributes.add(self)
        return self._impl.generate_module_header(back_end, self._impl.get_port_attributes(back_end))

    def create_named_port(self, name: str, *, port_type: Optional[Callable] = None, net_type: Optional[NetType] = None) -> Port:
        if self._impl.is_interface_frozen():
            raise SyntaxErrorException(f"The interface if '{self}' is frozen. You can't add new ports anymore.")
        try:
            return self._impl._create_named_port(name, port_type=port_type, net_type=net_type)
        except InvalidPortError:
            raise SyntaxErrorException(f"Can't create port '{name}' on module '{self}'.")

    class Impl(object):
        def __init__(self, true_module: 'Module', supersetattr: Callable, /, *args, **kwargs):
            """
            For non-generic modules, init is always called with no arguments. The arguments here are only filled-in
            for generic modules. However, since this is not a problem to specifty args and kwargs here and since
            all that happens with them is that they're passed through to the 'construct' call, we can leave it as-is.
            """
            import inspect

            self.netlist: 'Netlist' = Netlist.get_global_netlist()
            self.netlist.register_module(true_module)
            parent = self.netlist.get_current_scope()
            if parent is not None:
                parent._impl.register_sub_module(true_module)

            current_frame = inspect.currentframe()
            current_code = current_frame.f_code
            caller_frame = current_frame.f_back
            self._parent_locals = {}
            self._rtl_attributes: Dict[int, Tuple[Junction, Dict[str, Union[str, int]]]] = OrderedDict() # By the id of the junction
            self._marks: Dict[Tuple[int, str, Tuple], Junction] = OrderedDict() # By the id of the junction, the name of the mark and its arguments
            self._instance_attributes: Dict[str, Union[str, int]] = OrderedDict() # The attributes of this instance, and not of a net in it
            self._instance_marks: Dict[Tuple[str, Tuple], None] = OrderedDict() # By the name of the mark and its arguments
            self._default_marks: Dict[str, Tuple] = OrderedDict() # The arguments by the name of the mark, for all modules inside of this one
            self._true_module = true_module
            self.supersetattr = supersetattr
            try:
                while True:
                    caller_code = caller_frame.f_code
                    # FIXME: should this not be in the 'if' below? If it is, what happens if we never find an acceptable parent frame?
                    self._filename = caller_code.co_filename
                    filename, lib = _get_file_and_folder_name(self._filename)
                    self._lineno = caller_frame.f_lineno
                    self._function = caller_code.co_name
                    if self._function not in Module.ignore_callers and filename not in Module.ignore_caller_filenames and lib not in Module.ignore_caller_libs:
                        # There can be a lot of these, and most modules need none of them. So don't look at them until a port asks for one.
                        self._parent_locals = caller_frame.f_locals
                        break
                    new_caller_frame = caller_frame.f_back
                    del caller_frame
                    caller_frame = new_caller_frame
            finally:
                del caller_frame
                del current_frame


            #print(f"================= module init called from: {self._filename}:{self._lineno} for module {type(self)}")
            self.setattr__impl = self._setattr__default # Gets temporarily replaced in the various phases of elaboration
            with ScopedAttr(self, "setattr__impl", self._setattr__construction):
                self._frozen_port_list = False
                self._ports = OrderedDict()
                self._inputs = OrderedDict()
                self._positional_inputs = OrderedDict()
                self._outputs = OrderedDict()
                self._positional_outputs = OrderedDict()
                self._wires = OrderedDict() # Wires that are declared as attributes. All local_wires get promoted here during XNet creation
                self._junctions = OrderedDict()
                # Local wires are wires declared in the body of the module as variables instead of attributes. Most wires are like that.
                # They don't necessarily have a name, at least initially. By the time we get to XNet creation, they certainly have one.
                # During XNet creation these wires promoted to the _wire map.
                # This map is indexed by id(wire) to work around the elaboration context __eq__ override problem.
                self._local_wires: Dict[int, Junction] = dict()
                #self._sub_modules = OrderedSet()
                self._sub_modules: Sequence['Module'] = []
                self._unordered_sub_modules = [] # Sub-modules first get inserted into this list. Once an output of a sub-module is accessed, it is moved into _sub_modules. Finally, when all is done, the rest of the sub-modules are moved over as well.
                self.parent = parent

        def get_class_filename(self):
            import inspect
            import pathlib
            try:
                return self._class_filename
            except AttributeError:
                # We have to work around a problem under windows where subst can create a confusion about drive letters and various paths pointing to the same file
                try:
                    class_path = pathlib.Path(inspect.getfile(self._true_module.__class__)).absolute().resolve()
                    try:
                        cur_path = pathlib.Path().absolute().resolve()
                        self._class_filename = str(class_path.relative_to(cur_path))
                    except ValueError:
                        self._class_filename = str(class_path)
                except:
                    self._class_filename = None
            return self._class_filename
        def __repr__(self) -> str:
            return f"IMPL for {self.get_diagnostic_name(add_location = True)}"

        def _init_phase2(self, /, *args, **kwargs):
            with ScopedAttr(self, "setattr__impl", self._setattr__construction):
                from copy import deepcopy

                def ports(m: Union['Module', type]) -> Tuple[Tuple[Union[str, Port]]]:
                    ret_val = {}
                    #for name in dir(m):
                    #    val = getattr(m,name)
                    from inspect import getmro
                    classes = getmro(m)
                    for cls in reversed(classes):
                        for name, val in cls.__dict__.items():
                            if is_port(val):
                                if name in ret_val:
                                    raise SyntaxErrorException(f"Port {name} exists in one of the base-classes of {cls}")
                                ret_val[name] = val
                    return ret_val

                from .back_end import get_reserved_names
                for (port_name, port_object) in ports(type(self._true_module)).items():
                    if port_name in get_reserved_names():
                        raise SyntaxErrorException(f"Class {self} uses reserved name as port definition {port_name}")
                    if port_object.has_source():
                        raise SyntaxErrorException(f"Class {self} has a port definition {port_name} with source already bound")
                    if port_object.has_sinks():
                        raise SyntaxErrorException(f"Class {self} has a port definition {port_name} with sinks already bound")
                    if port_object.get_parent_module() is not None:
                        raise SyntaxErrorException(f"Class {self} has a port definition {port_name} with parent module already assigned")
                    instance_port: Port = deepcopy(port_object)
                    # We need to use deepcopy to get all the important
                    # members, such as source/sinks/etc. objects
                    # de-duplicated. However we don't want to create
                    # a bunch of duplicate types, so override the reference
                    # to the newly created net_type
                    del instance_port._net_type
                    instance_port._net_type = port_object._net_type
                    instance_port.set_parent_module(self._true_module)
                    # Since we didn't actually create a new Port object - we've copied it, it's __init__ didn't get called.
                    # As such, some of the initialization didn't happen. Let's fix that
                    instance_port._init_phase2(self._true_module)
                    setattr(self._true_module, port_name, instance_port)

                    #print("Creating instance port with name: {} and type {}".format(port_name, port_object))
                #print("module {} is created".format(type(self)))
                # Store construct arguments locally so we can compare them later for is_equivalent
                (self._construct_args, self._construct_kwargs) = fill_arg_names(self._true_module.construct, args, kwargs)
                with self.netlist.set_current_scope(self._true_module):
                    with Module.Context(self):
                        self.call_and_trace(True, False, self._true_module.construct, *self._construct_args, **self._construct_kwargs)
                for port in self.get_ports().values():
                    if port._auto:
                        port.find_cadidates()

                # Get rid of references to parent locals: that's really a cheezy way to extend the lifetime of those objects.
                # This class member is only used during the 'construct' call above, if at all. The only function using this
                # member is 'get_auto_port_to_bind', which is protected against being called from anywhere else but 'construct'.
                del self._parent_locals
                #show_callers_locals()

        def get_sub_modules(self) -> Sequence['Module']:
            return self._sub_modules

        def order_sub_module(self, sub_module: 'Module'):
            """
            Moves a module from the unordered set of sub-modules to the ordered one.
            The reason the two lists exist is that sub-modules are created in lexical
            order (the order they appear in the body()), but that order of sub-module
            evaluation might result in a lot of extra, unnecessary temporary wire
            definition during RTL generation.
            So, instead of keeping that order, the sub-module order is re-arranged based
            in the order (any of) their outputs is bound. This in many cases ensures
            that modules appear in self._sub_modules in the order they are used, not
            in the order they are defined, resulting much better inlining behavior.

            The function is safe to call with the same module multiple times: after
            the first call, it becomes a no-op.
            """
            try:
                if sub_module in self._unordered_sub_modules:
                    self._unordered_sub_modules.remove(sub_module)
                    self._sub_modules.append(sub_module)
            except AttributeError:
                # It is possible that this function is called after _unordered_sub_modules
                # gets deleted. Let's make sure we didn't forget anybody, but otherwise that's OK.
                assert sub_module in self._sub_modules
        def register_sub_module(self, sub_module: 'Module'):
            assert is_module(sub_module)
            try:
                self._unordered_sub_modules.append(sub_module)
            except AttributeError:
                # It is possible that we get called, after _unordered_sub_modules gets deleted.
                # The case for that is the following:
                # 1. There is a sub-module, whose output is bound to a typed junction within this module.
                # 2. That sub-module then gets called, and it establishes a new output type for its output port.
                # 3. The outputs net type is changed, using set_net_type.
                # 4. This type-change process creates an Adaptor between the output and its previous sink(s)
                # 5. This Adaptor gets injected *into the scope of this module* even though it got created within
                #    the sub-module.
                # 6. Since this process happens after body and _body for this module terminated, the
                #    _unordered_sub_modules attribute is already deleted.
                # To make sure this process succeeds, we'll simply include these type-conversion modules into our
                # sub-module list.
                self._sub_modules.append(sub_module)
        def get_ports(self) -> 'OrderedDict[str, Port]':
            return self._ports
        def get_inputs(self) -> 'OrderedDict[str, Port]':
            return self._inputs
        def get_input_ports(self, recursive: bool = False) -> 'Sequence[Port]':
            if not recursive:
                return self._inputs.values()
            ret_val = []
            for i in self._inputs.values():
                ret_val += i.get_all_member_junctions(add_self=True, reversed=False)
            for o in self._outputs.values():
                ret_val += o.get_all_member_junctions(add_self=False, reversed=True)
            return ret_val
        def get_positional_inputs(self) -> 'OrderedDict[str, Port]':
            return self._positional_inputs
        def get_outputs(self) -> 'OrderedDict[str, Port]':
            return self._outputs
        def get_output_ports(self, recursive: bool = False) -> 'Sequence[Port]':
            if not recursive:
                return self._outputs.values()
            ret_val = []
            for i in self._inputs.values():
                ret_val += i.get_all_member_junctions(add_self=False, reversed=True)
            for o in self._outputs.values():
                ret_val += o.get_all_member_junctions(add_self=True, reversed=False)
            return ret_val
        def get_positional_outputs(self) -> 'OrderedDict[str, Port]':
            return self._positional_outputs
        def get_wires(self) -> 'OrderedDict[str, Wire]':
            return self._wires
        def get_junctions(self, recursive: bool = False) -> Sequence[Junction]:
            if not recursive:
                return chain(self._junctions.values(), self._local_wires.values())
            ret_val = []
            for j in self.get_junctions(False):
                ret_val += j.get_all_member_junctions(add_self=True)
            return ret_val

        def get_fully_qualified_name(self) -> str:
            from .utils import FQN_DELIMITER
            node = self
            name = self.get_name()
            assert name is not None, f"Node {self} somehow doesn't have a name. Maybe didn't elaborate???"
            while node.parent is not None:
                node = node.parent._impl
                name = node.get_name() + FQN_DELIMITER + name
            return name
        def get_diagnostic_name(self, add_location: bool = True, add_type: bool = True, add_hierarchy: bool = True) -> str:
            from .utils import FQN_DELIMITER
            node = self
            names = self.netlist.symbol_table[self.parent].get_names(self._true_module)
            if len(names) == 0:
                if not add_type:
                    name = f"<unnamed:{type(self).__name__}>"
                else:
                    name = f"<unnamed>"
            else:
                name = first(names)
            if add_hierarchy:
                while node.parent is not None:
                    node = node.parent._impl
                    name = node.get_diagnostic_name(False, False, False) + (FQN_DELIMITER + name if name is not None else "")
            if add_location:
                name += self.get_diagnostic_location(" at ")
            if add_type:
                name = type(self._true_module).__name__ + " instance " + name
            return name

        def get_diagnostic_location(self, prefix: str = "") -> str:
            lineno = f":{self._lineno}" if self._lineno is not None else ""
            if self._filename is not None:
                return f"{prefix}{self._filename}{lineno}"

        def _set_no_bind_attr(self, name, value) -> None:
            # If we happen to override an existing Junction object, make sure it gets removed from port lists and the symbol table as well
            if name in self._true_module.__dict__ and self._true_module.__dict__[name] is value:
                assert False
            if name in self._true_module.__dict__:
                old_attr = self._true_module.__dict__[name]
                if is_junction_base(old_attr):
                    if is_port(old_attr):
                        old_attr.del_interface_name(name)
                    if not is_wire(old_attr):
                        del self._ports[name]
                    if name in self._inputs:
                        del self._inputs[name]
                    elif name in self._outputs:
                        del self._outputs[name]
                    elif name in self._wires:
                        del self._wires[name]
                    else:
                        assert False
                    assert name in self._junctions
                    del self._junctions[name]
                    if name in self._positional_inputs:
                        del self._positional_inputs[name]
                    elif name in self._positional_outputs:
                        del self._positional_outputs[name]
            # If we insert a new Junction object, update the port lists and the symbol table as well
            if is_junction_base(value):
                from .back_end import get_reserved_names
                if name in get_reserved_names():
                    raise SyntaxErrorException(f"Class {self} uses reserved name as wire definition {name}")
                junction = value
                junction.set_parent_module(self._true_module)
                assert junction.is_instantiable()
                self._junctions[name] = junction
                if is_port(junction):
                    junction.add_interface_name(name)
                if not is_wire(junction):
                    self._ports[name] = junction
                if is_input_port(junction):
                    self._inputs[name] = junction
                    if not junction.keyword_only:
                        self._positional_inputs[name] = junction
                elif is_output_port(junction):
                    self._outputs[name] = junction
                    if not junction.keyword_only:
                        self._positional_outputs[name] = junction
                elif is_wire(junction):
                    self._wires[name] = junction
                    # Wires get thrown in _local_wires by their constructor.
                    # If they are later assigned to an attribute, let's remove them from the _local_wires collection.
                    try:
                        del self._local_wires[id(junction)]
                    except KeyError:
                        raise SyntaxErrorException(f"Can't add wire {junction} to module. Only wires created within the body of the same module can be added.")
                else:
                    assert False, "Unknown junction object kind {}".format(type(value))
                value.set_parent_module(self._true_module)
            # Finally set the actual attribute
            self.supersetattr(name, value)

        def register_wire(self, wire: Wire) -> None:
            assert id(wire) not in self._local_wires
            self._local_wires[id(wire)] = wire

        def _setattr__construction(self, name, value) -> None:
            """
            Called during the 'construct' call of an object.

            Here we allow creation of ports. In fact, we *assume* that you intend to create ports.
            We don't even allow binding of ports at this stage. That is to say: 'value' must not have a parent.
            """
            try:
                parent_module = value.get_parent_module()
                if parent_module not in (self._true_module, None):
                    raise SyntaxErrorException(f"Port '{name}' binding to '{value}' is not allowed in construction phase for module {self._true_module}")
            except AttributeError:
                pass
            return self._set_no_bind_attr(name, value)

        def _setattr__elaboration(self, name, value) -> None:
            """
            Called during the 'body' call of an object.

            Here we don't allow the creation of ports, but allow binding (<<=).
            If the port doesn't exist - and can't be created - we'll add it as
            a plane-old attribute. This means that the port (likely a sub-module port)
            is exposed on the module, but is not registered as an actual port.

            NOTE: since we only allow binding, port-creation will happen in the __get_attr__ call.

            TODO: we will need to make sure that the appropriate name gets registered
            and a wire is created as needed, similarly to what tracer does.
            """
            if name in self.get_ports().keys():
                raise SyntaxErrorException(f"Can't assign to existing port '{name}' on module '{self._true_module}'. Use the '<<=' operator instead.")
            if is_wire(value):
                self._set_no_bind_attr(name, value)
                return
            self.supersetattr(name, value)

        def _setattr__generation(self, name, value) -> None:
            """
            Called during the 'generate' call of an object.
            """
            self._setattr__elaboration(name, value)

        def _setattr__simulation(self, name, value) -> None:
            """
            Called during the 'simulation' call of an object.
            """
            self._setattr__elaboration(name, value)

            #if name in self.__dict__ and self.__dict__[name] is value:
            #    return
            #else:
            #    # For speedup reasons, removed is_junction_base calls, replaced tests with exceptions
            #    try:
            #        junction = self._true_module.__dict__[name]
            #    except KeyError:
            #        return self._set_no_bind_attr(name, value)
            #    try:
            #        if junction is not value:
            #            junction._set_sim_val(value)
            #    except AttributeError:
            #        return self._set_no_bind_attr(name, value)
            #    '''
            #    if name in self._true_module.__dict__ and is_junction_base(self._true_module.__dict__[name]):
            #        if port is not value:
            #            port._set_sim_val(value)
            #    else:
            #        return self._set_no_bind_attr(name, value)
            #    '''

        def _setattr__default(self, name, value) -> None:
            if Context.current() == Context.simulation:
                self._setattr__simulation(name, value)
            else:
                self._setattr__normal(name, value)

        def _setattr__normal(self, name, value) -> None:
            """
            Called whenever we're not in any particular special situation.

            We don't allow port creation
            """
            if name not in self._true_module.__dict__:
                raise SyntaxErrorException(f"Silicon doesn't allow the creation of attributes on Modules at this point. Please set a default value to attribute '{name}' in 'construct'")
            if name in self.get_ports().keys():
                raise SyntaxErrorException(f"Silicon doesn't allow changing port {name} on module {self.get_diagnostic_name()} at this point. If you intend to bind to this port, use the '<<=' operator.")
            self.supersetattr(name, value)

            # This gets called whether the attribute 'name' exists or not.
            # TODO: we shouldn't allow port creation at all after 'construct'. All members set as junctions afterwards
            #       must be wires. In fact, what we should du inside 'body' is to create and add a wire every time we see this:
            #         self.boo = bah
            #       provided boo doesn't exist. If it does and it's a port, we should reject it.
            #       Otherwise the behavior should be identical to:
            #         boo = bah
            #       which BTW means that the tracer should also be reviewed.
            #       If both self.boo and boo exists, self.boo takes priority and boo becomes boo1 or something.
            #       Also, local boo should never be promoted to self.boo, even though it exists in Module.Impl.wires.
            ##with ScopedAttr(self, "_no_port_create_in_get_attr", True):
            ##    if name in self._true_module.__dict__ and self._true_module.__dict__[name] is value:
            ##        return
            ##    if name in self.get_ports().keys():
            ##        raise SyntaxErrorException(f"Can't assign to existing port {name} on module {self._true_module}. Use the '<<=' operator instead.")
            ##    if is_junction_base(value):
            ##        if value.get_parent_module() not in (self._true_module, None):
            ##            # We get here for the following code:
            ##            #   self.local_wire = Select(...)
            ##            # that is: we are trying to create a new wire for the output of the Select sub-module
            ##            wire = Wire()
            ##            self._set_no_bind_attr(name, wire)
            ##            wire <<= value
            ##            return
            ##    return self._set_no_bind_attr(name, value)

        def _create_named_port(self, name: str, *, port_type: Optional[Callable] = None, net_type: Optional[NetType] = None) -> Port:
            if self.is_interface_frozen():
                raise InvalidPortError
            port = self._true_module.create_named_port_callback(name, net_type)
            if port is None and port_type is not None:
                port = port_type(net_type)
            if port is None:
                raise InvalidPortError
            if not is_port(port):
                raise SyntaxErrorException("create_named_port_callback should return a 'Port' instance")
            self._set_no_bind_attr(name, port)
            return port

        def freeze_interface(self) -> None:
            self._frozen_port_list = True
        def is_interface_frozen(self) -> bool:
            return self._frozen_port_list
        def get_auto_port_to_bind(self,port_name_list) -> Optional[Port]:
            """
            Returns a port to bind an auto-port to, if a candidate exists or None if it doesn't
            """
            for name in port_name_list:
                value = self._parent_locals.get(name)
                if is_junction_base(value) and value.allow_auto_bind():
                    return convert_to_junction(value)
                # Look at the attributes of the parent too. Only read the ones that exist: reading others could create a port.
                if self.parent is not None and (name in vars(self.parent) or hasattr(type(self.parent), name)):
                    value = getattr(self.parent, name)
                    if is_junction_base(value) and value.allow_auto_bind():
                        return convert_to_junction(value)
            if self.parent is not None:
                parent_ports = self.parent.get_ports()
                for name in port_name_list:
                    if name in parent_ports:
                        return convert_to_junction(parent_ports[name])
                parent_wires = self.parent.get_wires()
                for name in port_name_list:
                    if name in parent_wires:
                        return convert_to_junction(parent_wires[name])
            return None

        def trace_call(self, fn: Callable, /, *args, **kwargs) -> Any:
            """
            Calls 'fn' and collects the wires and modules in the local variables of all functions called. Can only be used from within 'call_and_trace'.
            """
            ret_val, local_variables = Tracer.call(fn, *args, **kwargs)
            self.traced_local_variables += local_variables
            return ret_val

        def call_and_trace(self, do_trace: bool, is_body: bool, fn: Callable, /, *args, **kwargs):
            scope_table = self.netlist.symbol_table[self._true_module]
            old_attrs = dict(vars(self._true_module))
            self.traced_local_variables = [] # This will get populated by 'trace_call' with a dict of the wires and modules in the local variables of each function called

            if do_trace:
                self.trace_call(fn, *args, **kwargs)
            else:
                fn(*args, **kwargs)

            def has_name(obj: Any) -> bool:
                # Members of composites are named after the composite they are in
                return len(scope_table.get_names(obj)) > 0 or (is_junction(obj) and obj.is_member())

            def register_local_variables(local_variables: Dict[str, Any], add_aliases: bool) -> None:
                symbols = tuple(
                    (local_name, local_value) for local_name, local_value in local_variables.items()
                    # TODO: not everything thrown in here is a Junction. There are UniSlicers, ScopedPorts as well.
                    #       There are not accounted for at the moment as even though they get registered, they are
                    #       not picked up during XNet naming.
                    if add_aliases or not has_name(local_value)
                )
                for local_name, local_value in symbols:
                    scope_table.add_soft_symbol(local_value, local_name)

            # The local variables of 'body' itself always count
            if is_body and len(self.traced_local_variables) > 0:
                register_local_variables(self.traced_local_variables.pop(0), add_aliases=True)
            # Look through all the attributes and register them, if needed.
            def is_nameable(obj: Any) -> bool:
                # TODO: not everything thrown in here is a Junction. There are UniSlicers, ScopedPorts as well.
                #       There are not accounted for at the moment as even though they get registered, they are
                #       not picked up during XNet naming.
                return is_junction_base(obj) or is_module(obj)

            replaced_defaults = []
            for attr_name, attr_value in sorted(vars(self._true_module).items(), key=lambda item: item[0]):
                if old_attrs.get(attr_name) is attr_value or not is_nameable(attr_value):
                    continue
                had_default = attr_name in old_attrs or hasattr(type(self._true_module), attr_name)
                if had_default and is_nameable(old_attrs.get(attr_name, getattr(type(self._true_module), attr_name, None))):
                    # Something that has this name already is replaced
                    continue
                if had_default and not is_wire(attr_value):
                    replaced_defaults.append((attr_name, attr_value))
                else:
                    scope_table.add_hard_symbol(attr_value, attr_name)
            # These attributes had a default value, for example 'None'. They are often used to refer to something that has another name
            # already, and instances can't have more than one.
            for attr_name, attr_value in replaced_defaults:
                if not has_name(attr_value):
                    scope_table.add_soft_symbol(attr_value, attr_name)
            # In all other functions, only name things that don't have a name yet. For example, whatever they return usually has a name in the
            # caller, and the ports created in 'construct' are named by their attributes.
            for local_variables in self.traced_local_variables:
                register_local_variables(local_variables, add_aliases=False)
            # We don't need this anymore, so de-clutter the namespace a little.
            delattr(self, "traced_local_variables")

        def _complete_connections(self, junctions: Sequence[Junction], sub_modules: Sequence['Module']) -> None:
            """
            Called after 'junctions' and 'sub_modules' were created in this scope, to take care of everything that's not connected yet
            """
            # Go through each junction and make resolve their sources if needed
            #   This is where we create PhiSlice objects for partial assignments for instance.
            for junction in junctions:
                junction.resolve_multiple_sources(self._true_module)

            for sub_module in sub_modules:
                # handle any pending auto-binds
                for port in sub_module.get_ports().values():
                    if port._auto:
                        port.auto_bind(self._true_module) # If already bound, this is a no-op, so it's safe to call it multiple times

            remaining_local_wires = dict()
            for wire in self._local_wires.values():
                # The members of composites can be connected on their own
                if any(junction.has_sinks() or junction.has_source() for junction in wire.get_all_member_junctions(add_self=True)):
                    remaining_local_wires[id(wire)] = wire
                elif not wire.is_member():
                    # Not needed for the members: either the whole composite is unused, or the other members are the ones that are needed
                    print(f"WARNING: deleting unused local wire: {wire}")
            self._local_wires = remaining_local_wires

        _replacement_depth = 0 # How many replacements led to the creation of this module

        def _replace_sub_module(self, old_module: 'Module', replacement: Callable[[], Any], trace: bool) -> Sequence['Module']:
            """
            Removes a sub-module, and uses what 'replacement' returns instead of its output. Returns the modules that it has created.

            This happens after our 'body' is done, but the result is the same as if 'replacement' was called there.
            """
            MAX_DEPTH = 100
            depth = old_module._impl._replacement_depth + 1
            if depth > MAX_DEPTH:
                raise SyntaxErrorException("An operator of a net type uses itself on nets without a type. This never ends", old_module)

            output = first(old_module.get_outputs().values())
            for input in old_module.get_inputs().values():
                input._del_source()
            old_wires = set(self._local_wires.keys())
            scope_table = self.netlist.symbol_table[self._true_module]
            result = None
            had_name = had_symbol = False

            def replace() -> None:
                nonlocal result, had_name, had_symbol
                result = convert_to_junction(replacement())
                output.turn_into_wire(result, self._true_module)
                had_name = len(scope_table.get_names(result)) > 0
                had_symbol = scope_table.exists(result)

            # Collect the new modules on their own, so that they can take the place of the old one
            old_sub_modules = self._sub_modules
            self._sub_modules = []
            self._unordered_sub_modules = []
            self.call_and_trace(trace, False, replace)
            self._sub_modules += self._unordered_sub_modules
            del self._unordered_sub_modules
            if not had_name and len(scope_table.get_names(output)) > 0:
                # It's the same net as the output, which has a name already. Another one from the local variables of 'replacement' is too much.
                scope_table.del_object(result)
                if had_symbol:
                    scope_table.add_auto_symbol(result)
            self._complete_connections(tuple(wire for wire_id, wire in self._local_wires.items() if wire_id not in old_wires), tuple(self._sub_modules))

            new_sub_modules = tuple(self._sub_modules)
            for sub_module in new_sub_modules:
                sub_module._impl._replacement_depth = depth
            idx = first(idx for idx, sub_module in enumerate(old_sub_modules) if sub_module is old_module)
            self._sub_modules = [*old_sub_modules[:idx], *new_sub_modules, *old_sub_modules[idx + 1:]]
            self.netlist.unregister_module(old_module)
            return new_sub_modules

        def _elaborate(self, trace: bool) -> None:
            # Recursively go through each new node, add it to the netlist and call its body (which most likely will create more new nodes).
            # The algorithm does a depth-first walk of the netlist hierarchy, eventually resulting in the full network and netlist created
            self.freeze_interface()
            if len(self._wires) != 0:
                raise SyntaxErrorException("A module can only have Inputs and Outputs before it's body gets called")
            assert len(self._local_wires) == 0

            # Go through all our inputs: if they are optional and have no driver, assign NoneNetType to them
            # NOTE: This is only needed for the top level really. We insert constant drivers for unconnected
            #       optional ports on sub-modules
            for name, input_port in self.get_inputs().items():
                if input_port.is_optional() and not input_port.has_driver():
                    if input_port.get_net_type() is None and not input_port.is_deleted():
                        assert self is self.netlist.top_level
                        from .constant import NoneNetType
                        input_port.set_net_type(NoneNetType)

            with ScopedAttr(self, "setattr__impl", self._setattr__elaboration):
                with self.netlist.set_current_scope(self._true_module):
                    with Module.Context(self):
                        self.call_and_trace(trace, True, self._true_module.body)
                    # Finish ordering sub-modules:
                    for sub_module in self._unordered_sub_modules:
                        self._sub_modules.append(sub_module)
                    del self._unordered_sub_modules # This will force all subsequent module instantiations (during type-propagation) to directly go to _sub_modules

                    self._complete_connections(tuple(self.get_junctions()), self._sub_modules)

            # Go through each sub-module in a loop, and finalize their interface until everything every Input port type is known

            def propagate_net_types():
                from .trivial_adaptor import TrivialAdaptor

                # Returns True, if a member-wise adaptor is created, in which case, we need to re-run propagate_net_types again.
                def insert_adaptor(source: 'Junction', sink: 'Junction', sink_type: 'NetType', scope: 'Module', force: bool) -> bool:
                    ret_val = False
                    with self.netlist.set_current_scope(scope):
                        if force and source.get_net_type() is sink_type:
                            #if source.is_composite():
                            #    for (source_member, source_reversed), (sink_member, sink_reversed) in zip(source.get_member_junctions().values(), sink.get_member_junctions().values()):
                            #        assert sink_reversed == sink_reversed
                            #        if source_reversed:
                            #            insert_adaptor(sink_member, source_member, sink_member.get_net_type(), scope, force)
                            #        else:
                            #            insert_adaptor(source_member, sink_member, sink_member.get_net_type(), scope, force)
                            #    return
                            assert source.get_net_type() is sink.get_net_type()
                            new_source = TrivialAdaptor(source.get_net_type())(source)
                        else:
                            new_source = implicit_adapt(source, sink_type)
                        if new_source is not source:
                            # If an adaptor was created, fix up connectivity, including inserting a naming wire, if needed
                            if is_junction(new_source):
                                parent_module = source.get_parent_module()
                                names = self.netlist.symbol_table[parent_module._impl.parent].get_names(source)
                                if len(names) > 0:
                                    name = first(names)
                                    naming_wire = Wire(new_source.get_net_type(), scope)
                                    self.netlist.symbol_table[scope].add_soft_symbol(naming_wire, name) # This creates duplicates of course, but that will be resolved later on
                                    naming_wire.set_source(new_source, scope=scope)
                                    sink.set_source(naming_wire, scope)
                                else:
                                    sink.set_source(new_source, scope)
                            else:
                                parent_module = source.get_parent_module()
                                names = self.netlist.symbol_table[parent_module._impl.parent].get_names(source)
                                base_name = first(names) if len(names) > 0 else None
                                sink._del_source()
                                for member_name, member_source in new_source.items():
                                    member_sink, member_reversed = sink.get_member_junctions()[member_name]
                                    if base_name is not None:
                                        name = f"{base_name}{MEMBER_DELIMITER}{member_name}"
                                        naming_wire = Wire(member_source.get_net_type(), scope)
                                        self.netlist.symbol_table[scope].add_soft_symbol(naming_wire, name) # This creates duplicates of course, but that will be resolved later on
                                        if member_reversed:
                                            naming_wire.set_source(member_sink, scope=scope)
                                            member_source.set_source(naming_wire, scope)
                                        else:
                                            naming_wire.set_source(member_source, scope=scope)
                                            member_sink.set_source(naming_wire, scope)
                                    else:
                                        if member_reversed:
                                            member_source.set_source(member_sink, scope)
                                        else:
                                            member_sink.set_source(member_source, scope)
                                ret_val = True
                    return ret_val

                def get_all_junctions() -> Sequence[Junction]:
                    """
                    Returns all junctions that are in the scope of this module.

                    This includes ports and wires of the module itself, plus all the ports of all sub-modules
                    """
                    return chain(
                        self.get_junctions(recursive=True),
                        chain(*(sub_module._impl.get_input_ports(recursive=True) for sub_module in self._sub_modules))
                    )


                # First set net types on junctions where the source has a type, but the sink doesn't
                rerun = True
                while rerun:
                    rerun = False
                    incomplete_junctions = set(junction for junction in get_all_junctions() if not junction.is_specialized() and junction.has_source(allow_partials=False))
                    changes = True
                    while len(incomplete_junctions) > 0 and changes:
                        changes = False
                        for junction in tuple(incomplete_junctions):
                            source = junction.get_source()
                            if source.is_specialized():
                                junction.set_net_type(source.get_net_type())
                                changes = True
                                incomplete_junctions.remove(junction)
                    # Look through all junctions for incompatible source-sink types and insert adaptors as needed
                    for composite_junction in tuple(get_all_junctions()):
                        for junction in composite_junction.get_all_member_junctions(add_self=True):
                            old_source = junction.get_source()
                            if junction.is_specialized() and old_source is not None and old_source.is_specialized():
                                if junction.get_net_type() is not old_source.get_net_type():
                                    rerun |= insert_adaptor(old_source, junction, junction.get_net_type(), junction.source_scope, force=False)
                            elif old_source is not None and old_source.is_specialized():
                                # This is a member that didn't exist above. Others, that we've already looked at, can depend on its type
                                junction.set_net_type(old_source.get_net_type())
                                rerun = True
                # We also need to insert adaptors for loopbacks: This forces XNets with loopbacks to be broken up into
                # multiple pieces thus generating proper RTL and simulation.
                # Consider the following cenario:
                #
                # Inner module has an input and the output, and an outer module connects the input to the output.
                #
                # When generating RTL, we would see that the driver within inner (though the external loopback)
                # would drive the input port. However the input port is also a driver!
                #
                # An inverted scenario when a sub-module loops its input to its output. In this case the outer module
                # sees it's local driver driving something that it's submodule output also drives. This is already
                # handled in RTL generation though by excluding the output port from the port-binding.
                #
                # The reason we can't handle the first situation in a similar way is that would mean that the use
                # (exteral loopback or not) influeces the way we would generate RTL for the sub-module.
                #
                # Consider something more complex though:
                #
                #    +-----------------------------------------+
                #    |                OUTER                    |
                #    |                                         |
                #    |   +-----------------------------+       |
                #    |   |                             |       |
                #    |   |     +------------------+    |       |
                #    |   |     |                  |    |       |
                #    |   |     |                  |    |       |
                #    | +-\/----/\-+           +---\/---/\---+  |
                #    | |          |           |   |    |    |  |
                #    | |          |           |   +----+    |  |
                #    | |          |           |             |  |
                #    | |  INNER1  |           |    INNER2   |  |
                #    | +----------+           +-------------+  |
                #    |                                         |
                #    +-----------------------------------------+
                #
                # Now, OUTER will not see a loopback, for all it's concerned, it's just connecting two modules together.
                # It can't even know that there's a loopback in INNER2 as INNER2.body wasn't even called.
                #
                # When it comes to RTL generation though, INNER1 will still see it's output driving it's input, resulting
                # in problems.
                #
                # To fix this, we must make sure that we don't merge these loopback scenarios into a signle XNet.
                # We do that by inserting an adaptor (that adapts from the same type to the same type).
                #
                # The signature we're looking for is:
                # 1. a submodule output (through a chain of junctions) driving *the same submodules* input port.
                # 2. one of my inputs (through a chain of junctions) driving one of *my* output ports.
                # Not only that, but we'll have to be careful about composites and their reversed members
                # Another point: we don't want to insert TrivialAdaptors, unless the net-types are already
                # resolved. So, we'll bail if there's any mismatch.
                #
                #
                # TODO: I think there's another problem: when a submodule output drivers several of our outputs,
                #       our own super will get multiple drivers on the same net:
                #
                #       O---+--->O--------->
                #           |
                #           +--->O--------->
                #
                #       There unfortunately are probably several of these cases...
                insertion_points = OrderedSet()
                for sub_module in self._sub_modules:
                    for sub_module_output in sub_module.get_outputs().values():
                        if sub_module_output.get_net_type() is None:
                            continue
                        # Deal with full assignments
                        local_sinks = sub_module_output.get_local_sinks(add_last=True)
                        multiple_output_drives = False
                        for (local_sink, last_in_path) in local_sinks:
                            if sub_module_output.get_net_type() is not last_in_path.get_net_type():
                                continue
                            if local_sink.get_parent_module() is sub_module:
                                assert is_input_port(local_sink)
                                for \
                                    (sub_port, sub_reversed), (last_sub, last_reversed) \
                                in \
                                    zip(
                                        local_sink.get_all_member_junctions_with_names(add_self=True).values(),
                                        last_in_path.get_all_member_junctions_with_names(add_self=True).values(),
                                    ):
                                    assert sub_reversed == last_reversed
                                    if not sub_reversed:
                                        insertion_points.add((last_sub, sub_port))
                            if is_output_port(local_sink):
                                # Here the sub-module output drives another output.
                                # We only cared if the output is our own output or the output of a direct
                                # submodule:
                                #
                                #    +-----------------------------------------+
                                #    |                OUTER                    |
                                #    |                                         |
                                #    |   +-----------------------------+       |
                                #    |   |                             |       |
                                #    |   |     +------------------+    |       |
                                #    |   |     |                  |    |       |
                                #    |   |     |                  |    |       |
                                #    | +-\/----/\-+           +---\/---/\---+  |
                                #    | |          |           |   |    |    |  |
                                #    | |          |           |   +----+    |  |
                                #    | |          |           |             |  |
                                #    | |  INNER1  |           |    INNER2   |  |
                                #    | +----------+           +-------------+  |
                                #    |                                         |
                                #    +-----------------------------------------+
                                #
                                assert (
                                    (local_sink.get_parent_module() is self._true_module) or
                                    (local_sink.get_parent_module()._impl.parent is self._true_module)
                                )
                                if multiple_output_drives:
                                    # We have more then one of these: generate a break in the XNet
                                    for \
                                        (sub_port, sub_reversed), (last_sub, last_reversed) \
                                    in \
                                        zip(
                                            local_sink.get_all_member_junctions_with_names(add_self=True).values(),
                                            last_in_path.get_all_member_junctions_with_names(add_self=True).values(),
                                        ):
                                        assert sub_reversed == last_reversed
                                        if not sub_reversed:
                                            insertion_points.add((last_sub, sub_port))
                                multiple_output_drives = True

                        # Deal with member-only assignments
                        if sub_module_output.is_composite():
                            for sub_port, sub_reversed in sub_module_output.get_all_member_junctions_with_names(add_self=False).values():
                                if not sub_reversed:
                                    multiple_output_drives = False
                                    local_sinks = sub_port.get_local_sinks(add_last=True)
                                    for (local_sink, last_in_path) in local_sinks:
                                        if sub_port.get_net_type() is not last_in_path.get_net_type():
                                            continue
                                        if local_sink.get_parent_module() is sub_module:
                                            assert is_input_port(local_sink)
                                            insertion_points.add((last_in_path, local_sink))
                                        if is_output_port(local_sink):
                                            # It's possible that we drive another submodules output through a loopback
                                            # in that submodule. That'll be handled elsewhere, so skip those cases.
                                            if local_sink.get_parent_module() is self._true_module:
                                                # Here the sub-module output drives another output
                                                if multiple_output_drives:
                                                    # We have more then one of these: generate a break in the XNet
                                                    insertion_points.add((last_in_path, local_sink))
                                                multiple_output_drives = True
                    for sub_module_input in sub_module.get_inputs().values():
                        if sub_module_input.get_net_type() is None:
                            continue
                        if sub_module_input.is_composite():
                            for sub_port, sub_reversed in sub_module_input.get_all_member_junctions_with_names(add_self=False).values():
                                if sub_reversed:
                                    multiple_output_drives = False
                                    local_sinks = sub_port.get_local_sinks(add_last=True)
                                    for (local_sink, last_in_path) in local_sinks:
                                        if sub_port.get_net_type() is not last_in_path.get_net_type():
                                            continue
                                        if local_sink.get_parent_module() is sub_module:
                                            assert is_input_port(local_sink)
                                            insertion_points.add((last_in_path, local_sink))
                                        if is_output_port(local_sink):
                                            # It's possible that we drive another submodules output through a loopback
                                            # in that submodule. That'll be handled elsewhere, so skip those cases.
                                            if local_sink.get_parent_module() is self._true_module:
                                                # Here the sub-module output drives another output
                                                if multiple_output_drives:
                                                    # We have more then one of these: generate a break in the XNet
                                                    insertion_points.add((last_in_path, local_sink))
                                                multiple_output_drives = True

                for my_input in self._true_module.get_inputs().values():
                    local_sinks = my_input.get_local_sinks()
                    # Deal with full assignments
                    for (local_sink, first_in_path) in local_sinks:
                        if my_input.get_net_type() is not first_in_path.get_net_type():
                            continue
                        if is_output_port(local_sink) and local_sink.get_parent_module() is self._true_module:
                            for \
                                (sub_port, sub_reversed), (first_sub, first_reversed) \
                            in \
                                zip(
                                    my_input.get_all_member_junctions_with_names(add_self=True).values(),
                                    first_in_path.get_all_member_junctions_with_names(add_self=True).values(),
                                ):
                                assert sub_reversed == first_reversed
                                if not sub_reversed:
                                    insertion_points.add((sub_port, first_sub))
                    if my_input.is_composite():
                        for sub_port, sub_reversed in my_input.get_all_member_junctions_with_names(add_self=False).values():
                            if not sub_reversed:
                                local_sinks = sub_port.get_local_sinks()
                                for (local_sink, first_in_path) in local_sinks:
                                    if sub_port.get_net_type() is not first_in_path.get_net_type():
                                        continue
                                    if is_output_port(local_sink) and local_sink.get_parent_module() is self._true_module:
                                        insertion_points.add((sub_port, first_in_path))
                for my_output in self._true_module.get_outputs().values():
                    if my_output.is_composite():
                        for sub_port, sub_reversed in my_output.get_all_member_junctions_with_names(add_self=False).values():
                            if sub_reversed:
                                local_sinks = sub_port.get_local_sinks()
                                for (local_sink, first_in_path) in local_sinks:
                                    if sub_port.get_net_type() is not first_in_path.get_net_type():
                                        continue
                                    if is_output_port(local_sink) and local_sink.get_parent_module() is self._true_module:
                                        insertion_points.add((sub_port, first_in_path))
                # Several inputs of a sub-module driven by the same source: XNets have a single name in every scope, so the body of
                # the sub-module would use the name of the first input for all of them. That's wrong if the same body is used for
                # another instance, where these inputs are driven by different sources.
                for sub_module in self._sub_modules:
                    if type(sub_module).get_inline_block is not Module.get_inline_block:
                        continue # Gets inlined into our body, so the names of its ports don't show up in RTL
                    seen_sources = set()
                    for sub_module_input in sub_module.get_inputs().values():
                        for sub_port, sub_reversed in sub_module_input.get_all_member_junctions_with_names(add_self=True).values():
                            source = sub_port.get_source()
                            # A source without a type yet can't get an adaptor (it would have no type either); as above, those are left alone
                            if sub_reversed or sub_port.is_composite() or source is None or source.get_net_type() is None or source.get_net_type() is not sub_port.get_net_type():
                                continue
                            true_source = source
                            while is_wire(true_source) and true_source.get_source() is not None:
                                true_source = true_source.get_source()
                            if id(true_source) in seen_sources:
                                insertion_points.add((source, sub_port))
                            seen_sources.add(id(true_source))
                for (insertion_source, insertion_sink) in insertion_points:
                    insert_adaptor(insertion_source, insertion_sink, insertion_source.get_net_type(), self._true_module, force=True)


            def fetch_input_types(sub_module: 'Module') -> None:
                """
                Sets the net type of the inputs of a sub-module (and everything on the way) if their source already has one.

                Any adaptors that might be needed are left to propagate_net_types.
                """
                for input in sub_module._impl.get_input_ports(recursive=True):
                    untyped_junctions = dict() # By ID: comparing junctions is a HW operation
                    junction = input
                    while junction is not None and not junction.is_specialized() and id(junction) not in untyped_junctions:
                        untyped_junctions[id(junction)] = junction
                        junction = junction.get_source()
                    if junction is None or not junction.is_specialized():
                        continue # Nothing is known yet, or untyped wires drive each other in a loop
                    for untyped_junction in reversed(untyped_junctions.values()):
                        # Setting the type of a composite can set the type of its members as well
                        if not untyped_junction.is_specialized():
                            untyped_junction.set_net_type(junction.get_net_type())

            with self.netlist.set_current_scope(self._true_module):
                incomplete_sub_modules = OrderedSet(self._sub_modules)
                changes = True
                while len(incomplete_sub_modules) > 0 and changes:
                    # Propagate types around on this hierarchy level until we can't do anything more.
                    propagate_net_types()

                    changes = False
                    progress = True
                    while progress:
                        progress = False
                        for sub_module in tuple(incomplete_sub_modules):
                            input: Port
                            for name, input in sub_module.get_inputs().items():
                                if not input.has_driver() and input.is_optional() and not input.is_deleted():
                                    # This is an unconnected optional input that can't be deleted:
                                    # create and insert a constant source for it in ourselves
                                    input.assign_default_value(self._true_module)

                            # Pick up the types that other sub-modules (or the default values above) have just determined. Without this,
                            # propagate_net_types would have to be called for every stage of a chain of sub-modules, and that's slow.
                            fetch_input_types(sub_module)

                            all_inputs_specialized = all(tuple(input.is_specialized() or input.is_deleted() for input in sub_module._impl.get_input_ports(recursive=True)))
                            if all_inputs_specialized:
                                replacement = sub_module.get_replacement()
                                if replacement is not None:
                                    new_sub_modules = self._replace_sub_module(sub_module, replacement, trace)
                                    incomplete_sub_modules.remove(sub_module)
                                    for new_sub_module in new_sub_modules:
                                        incomplete_sub_modules.add(new_sub_module)
                                    progress = True
                                    changes = True
                                    continue
                                with Module.Context(sub_module._impl):
                                    print(f"Elaborating {sub_module}")
                                    sub_module._impl._elaborate(trace)
                                progress = True
                                changes = True
                                incomplete_sub_modules.remove(sub_module)
                # The elaboration of the final sub-module probably assigned some output net types, so propagate those around
                propagate_net_types()

            # If there were some sub-modules that we couldn't elaborate, that means we have some net types we can't determine.
            # Generate a fancy error message and bail.
            if len(incomplete_sub_modules) != 0:
                # Collect all nets that don't have a type, but must to continue
                input_list = []
                for sub_module in tuple(incomplete_sub_modules):
                    input_list += (input for input in sub_module._impl.get_input_ports(recursive=True) if not (input.is_specialized() or input.is_deleted()))
                if len(input_list) > 10:
                    list_str = "\n    ".join(i.get_diagnostic_name() for i in input_list[:5]) + "\n    ...\n    " + "\n    ".join(i.get_diagnostic_name() for i in input_list[-5:])
                else:
                    list_str = "\n    ".join(i.get_diagnostic_name() for i in input_list)
                raise SyntaxErrorException(f"Can't determine net types for:\n    {list_str}")

            # The guts of the module is now complete. Let's make sure our outputs are in order as well.
            for output in self.get_outputs().values():
                if not output.is_specialized():
                    raise SyntaxErrorException(f"Output port {output} is not fully specialized after body call. Can't finalize interface")
            assert all((output.is_specialized() or not output.has_source()) for output in self.get_output_ports(recursive=True))

        def is_top_level(self) -> bool:
            return self.netlist.top_level is self._true_module

        def get_variant_key(self, netlist: 'NetList') -> Tuple:
            """
            Two instances of the same module class can only share the same module body if their keys are the same (and 'is_equivalent'
            returns True). The key contains the following:

            1. The class itself: classes that are created by a function can be different, even if they have the same (qualified) name
            2. All ports (names and types), and which of the inputs have a driver: optional ones without a driver are not on the interface,
               and the body can be different as well.
            3. All wires (names and types)
            4. All sub-modules. These must already have their class name in the netlist: modules are visited in inverse hierarchy order,
               that is, leaf nodes first, top level last.
            5. How all of these are connected inside the module. The body can depend on more than what's listed above, for example on
               methods that were called on the instance before.
            6. The attributes and marks of the instance itself, if its body uses them, and the ones of the sub-modules, if theirs don't. This
               includes the marks that they inherit from the modules around them (see 'mark_default').
            """
            def junction_key(name: str, junction: 'Junction') -> Tuple:
                kind = junction.get_underlying_junction().get_junction_type() # Not its class: the result of a cast has its own (see 'suppress_init')
                if not junction.is_specialized():
                    return (name, kind)
                # Types are compared by identity: '==' could mean something else for them.
                # The type of generic members is not part of the type of the composite, so these can still be different
                member_types = tuple(id(member.get_net_type()) for member in junction.get_all_member_junctions(add_self=False)) if junction.is_composite() else ()
                return (name, kind, id(junction.get_net_type()), member_types)

            return (
                type(self._true_module),
                tuple(junction_key(name, port) + (is_input_port(port) and port.has_driver(), ) for name, port in self.get_ports().items()),
                tuple(junction_key(name, wire) for name, wire in self.get_wires().items()),
                tuple(netlist.get_module_class_name(sub_module) for sub_module in self._sub_modules),
                self._get_wiring_key(),
                None if self._true_module.has_instance_attributes() else self._get_instance_attributes_key(),
                tuple(sub_module._impl._get_instance_attributes_key() for sub_module in self._sub_modules if sub_module.has_instance_attributes())
            )

        def _get_instance_attributes_key(self) -> Tuple:
            return (tuple(sorted(self._instance_attributes.items())), frozenset(self._get_own_and_inherited_marks()))

        def _get_wiring_key(self) -> Tuple:
            """
            Describes the connections inside the module, in a way that's the same for two instances with the same wiring: junctions are
            identified by their position. The result has the position of the source for each junction that has one within the module, the
            RTL attributes and the marks.
            """
            junctions = []
            positions = {}
            def add_with_members(junction: Junction) -> None:
                for member in junction.get_all_member_junctions(add_self=True):
                    positions[id(member)] = len(junctions)
                    junctions.append(member)

            for junction in self.get_junctions():
                add_with_members(junction)
            for sub_module in self._sub_modules:
                for port in sub_module.get_ports().values():
                    add_with_members(port)
            connections = []
            for idx, junction in enumerate(junctions): # This can grow while we're iterating over it
                for _, source_edge in junction._partial_sources:
                    # The rest of the connections are either outside of the module or inside one of the sub-modules
                    if source_edge.scope is self._true_module:
                        source = source_edge.far_end
                        if id(source) not in positions:
                            # Some helper wires (the data members of an interface for example) are not registered in the module
                            add_with_members(source)
                        connections.append((idx, positions[id(source)]))
            def get_position(junction: Junction) -> int:
                if id(junction) not in positions:
                    add_with_members(junction)
                return positions[id(junction)]
            attributes = tuple(
                (get_position(junction), tuple(sorted(junction_attributes.items()))) for junction, junction_attributes in self._rtl_attributes.values()
            )
            marks = tuple((get_position(junction), mark, arguments) for (_, mark, arguments), junction in self._marks.items())
            return (tuple(connections), attributes, marks)

        def add_rtl_attributes(self, junction: Junction, attributes: Dict[str, Union[str, int]]) -> None:
            """
            Records the attributes that 'junction' gets in the generated code of this module
            """
            _, junction_attributes = self._rtl_attributes.setdefault(id(junction), (junction, {}))
            self._add_attributes(junction, junction_attributes, attributes)

        def add_instance_attributes(self, attributes: Dict[str, Union[str, int]]) -> None:
            """
            Records the attributes for this instance
            """
            self._add_attributes(self._true_module, self._instance_attributes, attributes)

        def _add_attributes(self, target: Union[Junction, 'Module'], target_attributes: Dict[str, Union[str, int]], attributes: Dict[str, Union[str, int]]) -> None:
            for name, value in attributes.items():
                if target_attributes.setdefault(name, value) != value:
                    self._report_attribute_conflict(target, name, target_attributes[name], value)

        def add_mark(self, junction: Junction, mark: str, arguments: Dict[str, Any]) -> None:
            """
            Records a mark that the back-end turns into attributes in the generated code of this module
            """
            self._marks[(id(junction), mark, self._get_mark_arguments(junction, mark, arguments))] = junction

        def add_instance_mark(self, mark: str, arguments: Dict[str, Any]) -> None:
            """
            Records a mark for this instance
            """
            self._instance_marks[(mark, self._get_mark_arguments(self._true_module, mark, arguments))] = None

        def add_default_mark(self, mark: str, arguments: Dict[str, Any]) -> None:
            """
            Records a mark for all the modules inside of this one that accept it
            """
            mark_arguments = self._get_mark_arguments(self._true_module, mark, arguments)
            if self._default_marks.setdefault(mark, mark_arguments) != mark_arguments:
                first, second = (", ".join(f"{name}={value}" for name, value in args) for args in (self._default_marks[mark], mark_arguments))
                raise SyntaxErrorException(f"{mark} is set to different values on {self._true_module}: {first} and {second}")

        def get_own_marks(self, mark: str) -> Sequence[Dict[str, Any]]:
            """
            Returns the arguments of all the marks with this name that are set on the module itself
            """
            ret_val = [dict(arguments) for name, arguments in self._instance_marks if name == mark]
            if mark in self._default_marks:
                ret_val.append(dict(self._default_marks[mark]))
            return ret_val

        def _get_own_and_inherited_marks(self) -> Sequence[Tuple[str, Tuple]]:
            """
            Returns the names and arguments of all marks for this instance, including the defaults that it accepts
            """
            ret_val = list(self._instance_marks)
            seen = set(mark for mark, _ in ret_val)
            module = self._true_module
            while module is not None:
                for mark, arguments in module._impl._default_marks.items():
                    if mark not in seen:
                        # The closest one counts, even if it's not accepted
                        seen.add(mark)
                        if self._true_module.accepts_default_mark(mark, **dict(arguments)):
                            ret_val.append((mark, arguments))
                module = module._impl.parent
            return ret_val

        def _get_mark_arguments(self, target: Union[Junction, 'Module'], mark: str, arguments: Dict[str, Any]) -> Tuple:
            ret_val = tuple(sorted(arguments.items()))
            try:
                hash(ret_val)
            except TypeError:
                raise SyntaxErrorException(f"The arguments of {mark} on {target} must be hashable. They are {arguments}")
            return ret_val

        def get_instance_attributes(self, back_end: 'BackEnd') -> Dict[str, Union[str, int]]:
            """
            Returns the attributes for this instance, including the ones that the back-end adds for the marks
            """
            ret_val = OrderedDict(self._instance_attributes)
            for mark, arguments in self._get_own_and_inherited_marks():
                back_end_method = getattr(back_end, mark, None)
                if back_end_method is not None:
                    self._merge_attributes(self._true_module, ret_val, back_end_method(self._true_module, **dict(arguments)), back_end)
            return ret_val

        def check_unused_instance_attributes(self) -> None:
            """
            Called if there's no instance in the generated code. That's no problem for marks: these can be ignored.
            """
            if len(self._instance_attributes) > 0 and self._true_module.has_instance_attributes():
                raise SyntaxErrorException(f"Can't set RTL attributes on {self._true_module}: it has no instance in the generated code", context=self)

        def _merge_attributes(
            self,
            target: Union[Junction, 'Module'],
            target_attributes: Dict[str, Union[str, int]],
            attributes: Dict[str, Union[str, int]],
            back_end: 'BackEnd'
        ) -> None:
            for name, value in attributes.items():
                if name in target_attributes:
                    merged_value = back_end.merge_attribute_values(name, target_attributes[name], value)
                    if merged_value is None:
                        self._report_attribute_conflict(target, name, target_attributes[name], value)
                    value = merged_value
                target_attributes[name] = value

        def _report_attribute_conflict(self, target: Union[Junction, 'Module'], name: str, first_value: Union[str, int], second_value: Union[str, int]) -> None:
            raise SyntaxErrorException(f"RTL attribute {name} of {target} has different values: {first_value!r} and {second_value!r}", context=self)

        def get_xnet_attributes(self, back_end: 'BackEnd') -> Dict['XNet', Dict[str, Union[str, int]]]:
            """
            Returns the attributes for all the XNets that have any in this module, including the ones that the back-end adds for the marks.

            Different junctions can belong to the same XNet. This is why some conflicts can only be found here.
            """
            ret_val = OrderedDict()
            for junction, member, attributes in self._get_junction_attributes(back_end):
                if is_wire(member) and not member.has_source() and not member.has_sinks():
                    # Unused wires are not in the generated code
                    continue
                xnet = self.netlist.get_xnet_for_junction(member)
                if xnet.get_names(self._true_module) is None:
                    raise SyntaxErrorException(f"Can't set RTL attributes on {junction}: it's not a net in this module", context=self)
                if len(attributes) > 0:
                    self._merge_attributes(member, ret_val.setdefault(xnet, {}), attributes, back_end)
            return ret_val

        def _get_junction_attributes(self, back_end: 'BackEnd') -> Generator[Tuple[Junction, Junction, Dict[str, Union[str, int]]], None, None]:
            """
            Yields the junctions that have attributes or marks, one of their (leaf) members, and its attributes. There can be several of these
            for the same member.
            """
            def get_members(junction: Junction) -> Sequence[Junction]:
                return junction.get_leaf_member_junctions() if junction.is_composite() else (junction, )

            for junction, attributes in self._rtl_attributes.values():
                for member in get_members(junction):
                    yield junction, member, attributes
            for (_, mark, arguments), junction in self._marks.items():
                back_end_method = getattr(back_end, mark, None)
                if back_end_method is None:
                    # This back-end doesn't know the mark
                    continue
                for member in get_members(junction):
                    yield junction, member, back_end_method(member, **dict(arguments))

        def _get_port_names(self) -> Dict[int, str]:
            """
            Returns the names of all ports (or of their members for composites) in the generated code, by the id of the junction
            """
            return {
                id(junction): name
                for port_name, port in self.get_ports().items()
                for name, (_, junction) in self.netlist.get_xnets_for_junction(port, port_name).items()
            }

        def get_port_attributes(self, back_end: 'BackEnd') -> Dict[str, Dict[str, Union[str, int]]]:
            """
            Returns the attributes that were set on the ports themselves, by the name of the port
            """
            port_names = self._get_port_names()
            ret_val = {}
            for _, member, attributes in self._get_junction_attributes(back_end):
                if id(member) in port_names:
                    self._merge_attributes(member, ret_val.setdefault(port_names[id(member)], {}), attributes, back_end)
            return ret_val

        def check_unused_net_attributes(self, back_end: 'BackEnd') -> None:
            """
            Called after the code of the module was generated. Modules can have their own 'generate' or 'get_inline_block', and Silicon can't
            add attributes to the code from those.

            This is only about what the module sets on its own nets. Defaults (see 'mark_default') are for modules, and can be left unused.
            """
            if self._true_module in back_end.modules_with_net_attributes or (len(self._rtl_attributes) == 0 and len(self._marks) == 0):
                return
            used_port_names = self._get_port_names() if self._true_module in back_end.modules_with_port_attributes else {}
            for junction, member, attributes in self._get_junction_attributes(back_end):
                if len(attributes) > 0 and id(member) not in used_port_names:
                    raise SyntaxErrorException(
                        f"RTL attributes ({', '.join(attributes.keys())}) of {junction} would get lost: this module generates its own code. Add them "
                        f"there instead",
                        context=self
                    )

        def keep_used_inputs(self) -> None:
            """
            Makes sure that optional inputs without a driver stay on the interface if they are used in the module. Their value is X.

            It's not a use to pass them on to an input of a sub-module that gets left out too. This is why sub-modules have to go first.
            """
            def is_use(sink: Junction) -> bool:
                port = sink.get_outermost_junction()
                return not is_input_port(port) or port.get_parent_module() is self._true_module or not port.is_deleted()

            for port in self.get_inputs().values():
                if not port.is_deleted():
                    continue
                for member in port.get_all_member_junctions(add_self=True):
                    if any(scope is self._true_module and is_use(sink) for sink, scope in member._sinks.items()):
                        print(f"WARNING: optional input {port} is used, but not connected: its value is X")
                        port.keep_on_interface()
                        break

        def is_equivalent(self, other: 'Module') -> bool:
            """
            Determines if 'self' and 'other', which have the same class and the same 'get_variant_key', can share the same module body.
            This is the case if both have exactly the same generic arguments (as passed in to 'construct'. Names, types and values of
            arguments must match). These are not part of the key, because they can be anything, including things that can't be hashed.
            """
            if len(self._construct_args) != len(other._impl._construct_args):
                return False
            all_construct_args_are_ok = all(
                my_arg == other_arg for my_arg, other_arg in zip(self._construct_args, other._impl._construct_args)
            )
            if not all_construct_args_are_ok:
                return False

            if len(self._construct_kwargs) != len(other._impl._construct_kwargs):
                return False
            with ScopedAttr(NetTypeMeta, "eq_is_is", True):
                all_construct_kwargs_are_ok = all(
                    my_arg_name in other._impl._construct_kwargs and my_arg == other._impl._construct_kwargs[my_arg_name] for my_arg_name, my_arg in self._construct_kwargs.items()
                )
            if not all_construct_kwargs_are_ok:
                return False

            return True


        def generate_module_header(self, back_end: 'BackEnd', rtl_attributes: Dict[str, Dict[str, Union[str, int]]] = {}) -> str:
            ret_val = ""
            assert back_end.language == "SystemVerilog"
            module_name = back_end.get_module_name(self._true_module)
            ret_val += "/" * 80 + "\n"
            ret_val += f"// {module_name}\n"
            ret_val += "/" * 80 + "\n"
            ret_val += f"module {module_name} (\n"
            ports = self.get_ports()
            first_port = True
            is_composite = False
            with back_end.indent_block():
                for port_name, port in ports.items():
                    if not port.is_deleted():
                        port_interface_strs = port.generate_interface(back_end, port_name, rtl_attributes)
                        after_composite = is_composite
                        is_composite = len(port_interface_strs) > 1
                        for port_interface_str in port_interface_strs:
                            if first_port:
                                first_port = False
                            else:
                                ret_val += ","
                                ret_val += "\n"
                                if after_composite:
                                    ret_val += "\n"
                                    after_composite = False
                            ret_val += back_end.indent(f"{port_interface_str}")
            if not first_port:
                ret_val += "\n"
            ret_val += ");"
            return ret_val

        def get_name(self) -> Optional[str]:
            names = self.netlist.symbol_table[self.parent].get_names(self._true_module)
            if len(names) == 0:
                return None
            if len(names) == 1:
                return first(names)
            raise SyntaxErrorException(
                f"This instance has more than one name: {', '.join(sorted(names))}. Only one variable or attribute can refer to an instance.",
                context=self
            )

        def populate_xnet_names(self, netlist: 'Netlist') -> None:
            """
            Makes sure that every xnet within the modules body have at least one name.

            At this point, all junction names are populated and made unique.

            TODO: I'm not sure if this should happen before or after braking up composites.
                  If it happens before, that means that new XNets (and names) will be created
                  and as a consequence, there could be new name-collisions.
            """

            scope_table = self.netlist.symbol_table[self._true_module]
            # Start with all our own ports (must have at least one inner name)
            for my_port_name, my_port in self.get_ports().items():
                names = scope_table.get_names(my_port)
                assert my_port_name in names
                for my_port_name in names:
                    xnets = netlist.get_xnets_for_junction(my_port, my_port_name)
                    for name, (xnet, port) in xnets.items():
                        xnet.add_name(self._true_module, name, port, is_explicit=True, is_input=is_input_port(port))
            # Look at named wires. These also have a name.
            for my_wire_name, my_wire in self.get_wires().items():
                names = scope_table.get_names(my_wire)
                if my_wire_name not in names:
                    raise SyntaxErrorException(f"Wire {my_wire_name} doesn't exist in scope {names}. Most likely reason is the use of '=' instead of '<<=' somewhere.")
                for my_wire_name in names:
                    xnets = netlist.get_xnets_for_junction(my_wire, my_wire_name)
                    for name, (xnet, wire) in xnets.items():
                        xnet.add_name(self._true_module, name, wire, is_explicit=True, is_input=False)

            # Look through local wires (Wire objects defined in the body of the module)
            # 1. promote them to the _wire map as well as make sure they're unique
            # 2. Add them to the associated xnet
            # 3. Give them a name if they're not named (for example, if they're part of a container such as a list or tuple)
            for my_wire in tuple(self._local_wires.values()):
                wire_names = scope_table.get_names(my_wire)
                explicit = not scope_table.is_auto_symbol(my_wire)
                # Get all the sub-nets (or the net itself if it's not a composite)
                # and handle those instead of my_wire.
                for wire_name in wire_names:
                    xnets = netlist.get_xnets_for_junction(my_wire, wire_name)
                    for name, (xnet, wire) in xnets.items():
                        # Test if name is already registered as either my_wire or xnet
                        # If it is, make sure that it is the same object.
                        # Either way, make sure the xnet is aware of that name.
                        xnet.add_name(self._true_module, name, wire, is_explicit=explicit, is_input=False)
                        self._wires[name] = wire
                        self._junctions[name] = wire
                del self._local_wires[id(my_wire)]
            assert len(self._local_wires) == 0

            # Finally, look through sub-module ports again, and check that all of them has at least one name
            # in their associated xnet for this scope. If not, create one.
            # NOTE: we broke this out from the previous loop to make the results stable and not depend
            #       on visitation order
            # NOTE: we only do this for outputs. The rationale is this: if there is an unconnected input
            #       on a sub-module, that net doesn't really exist in this scope. If the input *is* connected,
            #       even if we don't iterate through it here, we would eventually come across it's driving output.
            #       (we're talking nameless wires here, so I think in almost all cases one source and one sink.)
            # NOTE: actually that shouldn't be true anymore. First of all: we should have any unconnected inputs,
            #       and second, we need to deal with composite inputs with reversed members. Those count as outputs
            #       as well.
            for sub_module in self._sub_modules:
                for sub_module_port_name, sub_module_port in sub_module.get_ports().items():
                    found = False
                    for name in scope_table.get_names(sub_module_port):
                        xnets = netlist.get_xnets_for_junction(sub_module_port, name)
                        for name, (xnet, wire) in xnets.items():
                            xnet.add_name(self._true_module, name, wire, is_explicit=True, is_input=False)
                        found = True
                    if found:
                        continue
                    # Deliberately leave the base-name component out. Once we figure it out, we can just pre-pend it...
                    xnets = netlist.get_xnets_for_junction(sub_module_port, "")
                    for name_suffix, (xnet, sub_port) in xnets.items():
                        if xnet.get_names(self._true_module) is None:
                            source_port = xnet.get_source()
                            if source_port is None:
                                source_port = sub_port
                                source_module = sub_module
                            else:
                                source_module = source_port.get_parent_module()
                                if source_module._impl.parent is not self._true_module:
                                    source_port = sub_port
                                    source_module = sub_module
                            assert source_module is not None, "Strange: I don't think it's possible that an xnet is sourced by a floating port..."
                            if source_module is self._true_module:
                                name = first(source_port.get_interface_names())
                            else:
                                try:
                                    name = f"{source_module._impl.get_name()}{MEMBER_DELIMITER}{first(source_port.get_interface_names())}"
                                except AttributeError:
                                    # It's possible that wires and up being sources in cases when a module has a custom 'simulate' and/or
                                    # 'generate' method.
                                    assert is_wire(source_port)
                                    name = f"{source_module._impl.get_name()}{MEMBER_DELIMITER}{first(source_port.get_names_in_module(source_module))}"
                            xnet.add_name(self._true_module, name, sub_port, is_explicit=False, is_input=False) # These ports are not inputs, at least not as far is this context is concerned.


        def _generate(self, netlist: 'Netlist', back_end: 'BackEnd') -> Optional[str]:
            if self._true_module not in back_end.modules_to_generate:
                return None
            with ScopedAttr(self, "setattr__impl", self._setattr__generation):
                ret_val = self._true_module.generate(netlist, back_end)
                self.check_unused_net_attributes(back_end)
                return ret_val


class GenericModule(Module):
    def __new__(cls, /, *args, **kwargs):
        # A generic class will always pass all its arguments to __init__.
        return super().__new__(cls)

class DecoratorModule(GenericModule):
    def construct(self, function: Callable, out_port_cnt: int) -> None:
        self._allow_port_creation = False

        def create_output_port(port_name):
            instance_port = Output()
            setattr(self, port_name, instance_port)

        self._impl.function = function
        for idx in range(out_port_cnt):
            if out_port_cnt == 1:
                port_name = "output_port"
            else:
                port_name = f"output_port_{idx+1}"
            create_output_port(port_name)

    def create_named_port_callback(self, name: str, net_type: Optional['NetType'] = None) -> Optional[Port]:
        if not self._allow_port_creation:
            raise InvalidPortError()
        return Input(net_type)

    def body(self) -> None:
        # This is a trick for the tracer: Since we're not tracing recursively, a single redirection will disable
        # the annoying extra symbols in the generated RTL
        self.module_body()

    def module_body(self) -> None:
        return_values = self._impl.trace_call(self._impl.function, *self._impl._args, **self._impl._kwargs)
        if isinstance(return_values, str) or is_junction_base(return_values) or not is_iterable(return_values):
            return_values = (return_values, )
        if len(return_values) != len(self._impl.get_outputs()):
            raise SyntaxErrorException(f"Modularized function returned {len(return_values)} values, where decorator declared {len(self._impl.get_outputs())} outputs. These two must match")
        for return_value, (name, output_port) in zip(return_values, self._impl.get_outputs().items()):
            assert not output_port.has_source()
            try:
                output_port <<= return_value
            except SyntaxErrorException:
                raise SyntaxErrorException(f"Modularized function must return output ports or at least things that can be turned into output ports")

    def __call__(self, *args, **kwargs) -> Union[Port, Tuple[Port]]:
        """
        Every argument that is a net gets an input port, which has the name of the parameter. All other arguments are passed on to the
        function as they are.

        The elements of lists, tuples, dictionaries and '*args' parameters get ports as well. These are called 'args_0', 'args_1' and so on,
        after their position or key.
        """
        scope = self._impl.parent
        if scope is None and len(args) + len(kwargs) > 0:
            raise SyntaxErrorException("Can't instantiate top level module with call-syntax and port-bindings")

        def replace_with_port(name: str, arg: Any) -> Any:
            if type(arg) is list or type(arg) is tuple:
                return type(arg)(replace_with_port(f"{name}_{idx}", element) for idx, element in enumerate(arg))
            if type(arg) is dict:
                return {key: replace_with_port(f"{name}_{key}", element) for key, element in arg.items()}
            if not is_junction_base(arg):
                return arg
            if not name.isidentifier():
                raise SyntaxErrorException(f"Can't add port '{name}' to modularized function: it's not a valid name")
            if name in self.__dict__:
                raise SyntaxErrorException(f"Can't add port {name} to modularized function: the attribute already exists")
            with ScopedAttr(self, "_allow_port_creation", True):
                port = self.create_named_port(name)
            port.set_source(arg, scope)
            return port

        # The arguments are in the order of the parameters here, no matter how the function was called, and so are the ports.
        bound_args = signature(self._impl.function).bind(*args, **kwargs)
        for name, arg in tuple(bound_args.arguments.items()):
            if bound_args.signature.parameters[name].kind == Parameter.VAR_KEYWORD:
                # These have their own names
                bound_args.arguments[name] = {element_name: replace_with_port(element_name, element) for element_name, element in arg.items()}
            else:
                bound_args.arguments[name] = replace_with_port(name, arg)
        self._impl._args = bound_args.args
        self._impl._kwargs = bound_args.kwargs

        ret_val = tuple(self._impl.get_outputs().values())
        if len(ret_val) == 1:
            return ret_val[0]
        return ret_val

@lru_cache(maxsize=None)
def _create_decorator_module_class(module_name: str, qualified_name: str, name: str) -> type:
    return type(name, (DecoratorModule, ), {"__module__": module_name, "__qualname__": qualified_name})

def modularize(callable, ret_val_cnt) -> 'Module':
    """
    Creates an instance of a module with 'callable' as its body. The module has the name of the function.
    """
    name = getattr(callable, "__name__", "")
    if not name.isidentifier():
        # Lambda expressions don't have a usable name, and other callable objects might not have any
        return DecoratorModule(callable, ret_val_cnt)
    # The class is only there for the name. Functions with the same name can share it: modules are compared by their content.
    return _create_decorator_module_class(callable.__module__ or "", callable.__qualname__, name)(callable, ret_val_cnt)

def module(ret_val_cnt) -> Callable:
    class DecoratedFunction(object):
        def __init__(self, callable, ret_val_cnt):
            update_wrapper(self, callable) # Keeps the name and the documentation of the function
            self.callable = callable
            self.ret_val_cnt = ret_val_cnt
        def __call__(self, *args, **kwargs):
            return modularize(self.callable, self.ret_val_cnt)(*args, **kwargs)
    def inner(callable) -> 'Module':
        return DecoratedFunction(callable, ret_val_cnt)

    return inner

