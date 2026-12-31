from .module import Module, ClockedSimExpressions, InlineBlock, InlineExpression, InlineStatement, InlineComposite, has_port, GenericModule
from typing import Dict, Optional, Tuple, Any, Generator, Union, Sequence, Callable, Iterable
from .port import Junction, Input, Output, Port, EdgeType, Wire
from .auto_input import ClkPort, ClkEnPort, RstPort, RstValPort
from .exceptions import FixmeException, SyntaxErrorException, SimulationException, InvalidPortError
from collections import OrderedDict
from .utils import ScopedAttr, get_common_net_type, check_inputs_have_type, adjust_precision, adapt
from .number import NumberMeta, logic, is_number
from .utils import TSimEvent, EdgeTrigger, is_module, is_junction
from .sil_enum import is_enum
from .gates import get_operand_expression, restore_operand_sign, _is_signed


def _output_context(output_port: Junction) -> Tuple[Optional[int], bool]:
    """Width and signedness a value assigned or selected into 'output_port' is evaluated at (see get_operand_expression)"""
    if not output_port.is_specialized():
        return None, False
    return output_port.get_num_bits(), _is_signed(output_port)


def _set_generic_member_types(output_port: Junction, value_ports: Sequence[Junction]) -> None:
    """
    Sets the type of the generic members of 'output_port' to one that can hold the same member of any of 'value_ports'.

    All ports must already have a type. The type of a composite says nothing about the type of its generic members: that
    depends on what is connected to them, so it needs to be passed on from the inputs to the output.
    """
    if not output_port.is_composite():
        return
    value_ports = tuple(port for port in value_ports if port.is_composite()) # None is a valid value for composites as well
    for name, (member, reversed) in output_port.get_member_junctions().items():
        if reversed:
            continue # The type comes from the other side
        value_members = tuple(port.get_member_junctions()[name][0] for port in value_ports)
        if not member.is_specialized():
            common_net_type = get_common_net_type(value_members)
            if common_net_type is None:
                raise SyntaxErrorException(f"Can't figure out the type of generic member {name}")
            member.set_net_type(common_net_type.result_type(tuple(value_member.get_net_type() for value_member in value_members), "SELECT"))
        _set_generic_member_types(member, value_members)


def _get_leaf_members(port: Junction, count: int) -> Sequence[Junction]:
    """
    Returns the leaf members of a value for a composite output with 'count' leaf members.

    The value can also be None (or not connected): that has no members, but is a valid value for all of them.
    """
    return port.get_leaf_member_junctions() if port.is_composite() else (port, ) * count


def _get_value_expression(
    port: Junction,
    back_end: 'BackEnd',
    target_namespace: Module,
    default_type: Optional['NetType'],
    outer_precedence: Optional[int],
    output_port: Junction
) -> Tuple[str, int]:
    """
    Returns the expression for a value that is assigned or selected into 'output_port', adjusted to the width, signedness and
    precision of it. Verilog knows nothing about precision: it would align the least significant bits, not the binary points.
    """
    context_bits, context_signed = _output_context(output_port)
    needs_alignment = all(p.is_specialized() and is_number(p.get_net_type()) for p in (port, output_port))
    if needs_alignment:
        context_bits -= max(output_port.precision - port.precision, 0) # Those are appended to the operand
    operand, precedence = get_operand_expression(port, back_end, target_namespace, default_type, outer_precedence, context_bits, context_signed)
    if not needs_alignment:
        return operand, precedence
    expression, precedence = adjust_precision(port, operand, precedence, output_port.precision, back_end)
    return restore_operand_sign(port, operand, expression, precedence, back_end, context_signed)


def _get_values_width(value_ports: Iterable[Junction], output_port: Junction) -> Optional[int]:
    """
    Returns the width of the widest value from _get_value_expression, or None if that's the width of 'output_port'.

    That can be less than the width of the type: a number with nothing but fractional bits has none for the integer part, but the common type
    of several of them has one.
    """
    if not is_number(output_port.get_net_type()):
        return None
    return max((
        port.get_num_bits() + max(output_port.precision - port.precision, 0) + (1 if _is_signed(output_port) and not _is_signed(port) else 0)
        for port in value_ports if port.is_specialized() and is_number(port.get_net_type())
    ), default=None)


def _get_and_or_width(value_ports: Iterable[Junction], output_port: Junction) -> Optional[int]:
    """
    The same for an and-or select. That also contains a zero, which is as wide as 'output_port' (see _zero).
    """
    values_width = _get_values_width(value_ports, output_port)
    return None if values_width is None else max(values_width, output_port.get_num_bits())


def _zero(output_port: Junction) -> str:
    """The all-0 filler of an and-or select: it must be signed for a signed output, or it makes the whole expression unsigned"""
    return f"{output_port.get_net_type().length}'{'s' if _is_signed(output_port) else ''}b0"

def _cast_operation(expression: str, precedence: int, output_port: Junction, back_end: 'BackEnd') -> Tuple[str, int]:
    """
    Casts an expression with '?:' or '|' operators to the type of 'output_port', if that's an enum in the generated code.

    The result of '|' is a number, which can't be assigned to an enum. The result of '?:' is an enum if both of its values are, but Icarus
    Verilog doesn't accept that either.
    """
    if back_end.support_enum and is_enum(output_port.get_net_type()):
        return f"{output_port.get_net_type().generate_type_ref(back_end)}'({expression})", back_end.cast_precedence()
    return expression, precedence

def _get_select_expression(choices: Sequence[Tuple[str, str]], default: str) -> str:
    """
    Returns a Python expression for simulation: the value from the first (condition, value) pair, where the condition is true
    """
    return "".join(f"{value} if {condition} else " for condition, value in choices) + default

def _get_port_sim_value(port: Optional[Junction]) -> Any:
    return None if port is None else port.sim_value

class Select(Module):
    """
    Selector (mux), where the selector is binary encoded
    """
    sim_expressions_describe = ("simulate", "_get_selected_port")
    outline_limit = 4

    output_port = Output()
    selector_port = Input()
    default_port = Input(keyword_only=True, can_be_deleted=True)
    def construct(self):
        self.value_ports = OrderedDict()

    def __call__(self, *args, **kwargs) -> Union[Port, Tuple[Port]]:
        output_net_type = kwargs.pop("output_net_type", None)
        if output_net_type is not None and has_port(self, "output_port"):
            raise SyntaxErrorException("Gate already has an output port defined. Can't redefine output_net_type")
        return super().__call__(*args, **kwargs)
    def generate(self, netlist: 'Netlist', back_end: 'BackEnd') -> str:
        assert False
    def create_named_port_callback(self, name: str, net_type: Optional['NetType'] = None) -> Optional[Port]:
        name_prefix = "value_"
        if name.startswith(name_prefix):
            ret_val = Input(net_type)
            # Extract the selector index and put the input into its appropriate collection.
            try:
                selector_idx = int(name[len(name_prefix):])
            except:
                raise InvalidPortError()
            self.value_ports[selector_idx] = ret_val
            return ret_val
        else:
            raise InvalidPortError()
    def create_positional_port_callback(self, idx: int, net_type: Optional['NetType'] = None) -> Tuple[str, Port]:
        assert idx > 0
        name = f"value_{idx-1}"
        return (name, self.create_named_port_callback(name, net_type))

    def generate_output_type(self) -> Optional['NumberMeta']:
        value_ports = self.value_ports.values()
        common_net_type = get_common_net_type(value_ports)
        if common_net_type is None:
            raise SyntaxErrorException(f"Can't figure out output port type for Select")
        output_type = common_net_type.result_type(tuple(port.get_net_type() for port in value_ports), self.get_operation_str())
        return output_type
    def get_operation_str(self) -> str:
        return "SELECT"

    def has_default(self) -> bool:
        return self.default_port.has_driver()

    def body(self) -> None:
        if len(self.value_ports) == 0:
            raise SyntaxErrorException(f"Select must have at least one value port")
        #if self.has_default():
        #    raise SyntaxErrorException("Default values for 'Select' modules are not supported: generation of inline verilog is rather difficult for them.")
        new_net_type = self.generate_output_type()
        assert not self.output_port.is_specialized() or self.output_port.get_net_type() is new_net_type
        if not self.output_port.is_specialized():
            self.output_port.set_net_type(new_net_type)
        value_ports = tuple(self.value_ports.values()) + ((self.default_port, ) if self.has_default() else ())
        _set_generic_member_types(self.output_port, value_ports)

    def simulate(self) -> TSimEvent:
        inputs = tuple(self.get_inputs().values())
        while True:
            yield inputs
            self.output_port <<= self._get_selected_port()
    def _get_selected_port(self) -> Optional[Junction]:
        """
        Returns the port that the output is equal to in simulation, or None if that's not known
        """
        selected_input_idx = self.selector_port.sim_value
        if selected_input_idx is None:
            return None
        return self.value_ports.get(selected_input_idx, self.default_port)
    def get_unknown_sim_value(self, output: Junction) -> Any:
        return _get_port_sim_value(self._get_selected_port())
    def get_sim_expressions(self, value_of: Callable) -> Dict[Junction, str]:
        selector = value_of(self.selector_port)
        choices = [(f"{selector} == {idx}", value_of(value)) for idx, value in self.value_ports.items()]
        selector_type = self.selector_port.get_net_type()
        if set(self.value_ports.keys()).issuperset(range(selector_type.min_val, selector_type.max_val + 1)):
            # One of the values is always selected, so we don't have to test for the last one
            default = choices.pop()[1]
        else:
            default = value_of(self.default_port) if self.has_default() else "None"
        return {self.output_port: _get_select_expression(choices, default)}

    def get_inline_block(self, back_end: 'BackEnd', target_namespace: Module) -> Generator[InlineBlock, None, None]:
        assert len(self.get_outputs()) == 1
        if self.output_port.is_composite():
            output_port_members = tuple(self.output_port.get_leaf_member_junctions())
            value_port_members = []
            for idx in range(len(output_port_members)):
                value_port_members.append(OrderedDict())
            inline_block = InlineComposite(self.output_port)
            for value_port_key, value_port in self.value_ports.items():
                for idx, member_port in enumerate(_get_leaf_members(value_port, len(output_port_members))):
                    value_port_members[idx][value_port_key] = member_port

            default_members = _get_leaf_members(self.default_port, len(output_port_members))

            for idx, output_port in enumerate(output_port_members):
                if len(self.value_ports) >= self.outline_limit or self.has_default():
                    statement = self.generate_inline_statement(back_end, target_namespace, output_port_members[idx], value_port_members[idx], default_members[idx])
                    sub_block = InlineStatement(output_port, statement)
                    inline_block.add_member_inlines((sub_block, ))
                else:
                    sub_block = InlineExpression(output_port, *self.generate_inline_expression(back_end, target_namespace, output_port_members[idx], value_port_members[idx]))
                    inline_block.add_member_inlines((sub_block, ))
            yield inline_block
        else:
            if len(self.value_ports) >= self.outline_limit or self.has_default():
                yield InlineStatement((self.output_port, ), self.generate_inline_statement(back_end, target_namespace, self.output_port, self.value_ports, self.default_port))
            else:
                yield InlineExpression(self.output_port, *self.generate_inline_expression(back_end, target_namespace, self.output_port, self.value_ports))

    def generate_inline_statement(self, back_end: 'BackEnd', target_namespace: Module, output_port: Junction, value_ports: Dict[Any, Junction], default_port: Junction) -> str:
        assert back_end.language == "SystemVerilog"
        assert is_module(target_namespace)

        output_name = output_port.get_lhs_name(back_end, target_namespace)
        assert output_name is not None

        selector_type = self.selector_port.get_net_type()
        output_type = output_port.get_net_type()

        if back_end.support_always_comb:
            ret_val  = "always_comb begin\n"
        else:
            ret_val  = "always @(*) begin\n"
        selector_expression, _ = self.selector_port.get_rhs_expression(back_end, target_namespace, self.output_port.get_net_type())
        if back_end.support_unique_case:
            ret_val += f"\tunique case ({selector_expression})\n"
        else:
            ret_val += f"\tcase ({selector_expression})\n"

        for selector_idx in sorted(value_ports.keys()):
            value_port = value_ports[selector_idx]
            value_expression, _ = _get_value_expression(value_port, back_end, target_namespace, output_port.get_net_type(), None, output_port)
            ret_val += f"\t\t{selector_type.length}'d{selector_idx}: {output_name} = {value_expression};\n"
        if self.has_default():
            default_expression, _ = _get_value_expression(default_port, back_end, target_namespace, output_port.get_net_type(), None, output_port)
            ret_val += f"\t\tdefault: {output_name} = {default_expression};\n"
        else:
            ret_val += f"\t\tdefault: {output_name} = {output_type.get_unconnected_value(back_end)};\n"
        ret_val += "\tendcase\n"
        ret_val += "end"

        return ret_val

    def generate_inline_expression(self, back_end: 'BackEnd', target_namespace: Module, output_port: Junction, value_ports: Dict[Any, Junction]) -> Tuple[str, int, Optional[int]]:
        """
        Returns the expression, its precedence and its width (None, if that's the one of 'output_port')
        """
        assert back_end.language == "SystemVerilog"
        output_type = output_port.get_net_type()

        ret_val = ""
        zero = _zero(output_port)
        final_precedence = back_end.get_operator_precedence("?:",None)
        op_precedence = back_end.get_operator_precedence("?:",None)
        eq_precedence = back_end.get_operator_precedence("==",None)
        back_end_width = None

        first = True
        if len(value_ports) == 2 and self.selector_port.get_net_type().length == 1:
            # The selector is a condition here, which Verilog evaluates at its own width
            selector_expression, _ = self.selector_port.get_rhs_expression(back_end, target_namespace, self.output_port.get_net_type(), eq_precedence)
            false_expression, _ = _get_value_expression(value_ports[0], back_end, target_namespace, output_port.get_net_type(), op_precedence, output_port)
            true_expression,  _ = _get_value_expression(value_ports[1], back_end, target_namespace, output_port.get_net_type(), op_precedence, output_port)
            ret_val += f"{selector_expression} ? {true_expression} : {false_expression}"
            back_end_width = _get_values_width(value_ports.values(), output_port)
        else:
            # The selector is compared against an unsized (32-bit) index
            selector_expression, _ = get_operand_expression(self.selector_port, back_end, target_namespace, self.output_port.get_net_type(), eq_precedence, 32)
            for selector_idx in sorted(value_ports.keys()):
                if not first:
                    ret_val += " | "
                    final_precedence = back_end.get_operator_precedence("|",False)
                first = False
                value_port = value_ports[selector_idx]
                value_expression, _ = _get_value_expression(value_port, back_end, target_namespace, output_port.get_net_type(), op_precedence, output_port)
                ret_val += f"({selector_expression} == {selector_idx} ? {value_expression} : {zero})"
            # We don't add the default expression, because that's not the right thing to do: we would have to guard it with an 'else' clause, but that doesn't really exist in a series of and-or gates
            #default_expression, _ = self.default_port.get_rhs_expression(back_end, target_namespace, self.output_port.get_net_type(), op_precedence)
            #ret_val += default_expression
            back_end_width = _get_and_or_width(value_ports.values(), output_port)

        return *_cast_operation(ret_val, final_precedence, output_port, back_end), back_end_width

    def is_combinational(self) -> bool:
        """
        Returns True if the module is purely combinational, False otherwise
        """
        return True

class _SelectOneHot(Module):
    """
    One-hot encoded selector base-class
    """
    sim_expressions_describe = ("simulate", "_get_selected_port")
    output_port = Output()
    default_port = Input(keyword_only=True, can_be_deleted=True)
    def construct(self):
        self.value_ports = OrderedDict()
        self.selector_ports = OrderedDict()
        self.selector_to_value_map = None

    def __call__(self, *args, **kwargs) -> Union[Port, Tuple[Port]]:
        """
        This type of module accepts several calling mechanisms:
        1. Provide a list of ports, where
            each odd port (1st, 3rd, 5th, etc) is a selector port
            each even port is a value port
            The optional kw-only argument 'default_port' sets the default value
        2. Same as above, but
            selectors are specified by named arguments selector_<idx>
            values are specified by named arguments value_<idx>
            Selectors and their associated values are paired up by the <idx> number
            <idx> starts from 0 and while the parameter order is arbitrary, each selector
            and value must have a pair and the <idx> range must have all values filled in
            The optional kw-only argument 'default_port' sets the default value
        TODO: these call options need to be implemented:
        3. A number of sequences (lists, tuples), each containing two ports.
            The first port in each sequence is the selector port
            The second port is a value port
            The optional kw-only argument 'default_port' sets the default value
        4. Two sequences of ports,
            The first sequence containing selector ports
            The second sequence containing value ports
            The optional kw-only argument 'default_port' sets the default value
        """
        output_net_type = kwargs.pop("output_net_type", None)
        if output_net_type is not None and has_port(self, "output_port"):
            raise SyntaxErrorException("Gate already has an output port defined. Can't redefine output_net_type")
        return super().__call__(*args, **kwargs)

    def has_default(self) -> bool:
        return self.default_port.has_driver()
    def generate(self, netlist: 'Netlist', back_end: 'BackEnd') -> str:
        assert False
    def create_named_port_callback(self, name: str, net_type: Optional['NetType'] = None) -> Optional[Port]:
        for name_prefix in ("value_", "selector_"):
            if name.startswith(name_prefix):
                ret_val = Input(net_type)
                # Extract the selector index and put the input into its appropriate collection.
                try:
                    selector_idx = int(name[len(name_prefix):])
                except:
                    raise InvalidPortError()
                collection = getattr(self, name_prefix+"ports")
                collection[selector_idx] = ret_val
                return ret_val
        raise InvalidPortError()
    def create_positional_port_callback(self, idx: int, net_type: Optional['NetType'] = None) -> Tuple[str, Port]:
        if idx % 2 == 0:
            name = f"selector_{idx//2}"
        else:
            name = f"value_{idx//2}"
        return (name, self.create_named_port_callback(name, net_type))



    def generate_output_type(self) -> Optional['NumberMeta']:
        value_ports = list(self.value_ports.values())
        if self.default_port.is_specialized():
            value_ports.append(self.default_port)
        all_inputs_specialized = all(tuple(input.is_specialized() for input in self.get_inputs().values()))
        if self.has_default():
            all_inputs_specialized &= self.default_port.is_specialized()
        common_net_type = get_common_net_type(value_ports, not all_inputs_specialized)
        if common_net_type is None:
            raise SyntaxErrorException(f"Can't figure out output port type for Select")
        output_type = common_net_type.result_type(tuple(port.get_net_type() for port in value_ports), self.get_operation_str())
        return output_type
    def get_operation_str(self) -> str:
        return "SELECT"


    def body(self) -> None:
        if len(self.value_ports) == 0:
            raise SyntaxErrorException(f"Select must have at least one value port")
        new_net_type = self.generate_output_type()
        assert not self.output_port.is_specialized() or self.output_port.get_net_type() is new_net_type
        if not self.output_port.is_specialized():
            self.output_port.set_net_type(new_net_type)
        value_ports = tuple(self.value_ports.values()) + ((self.default_port, ) if self.has_default() else ())
        _set_generic_member_types(self.output_port, value_ports)

    def init_map(self) -> None:
        if self.selector_to_value_map is not None:
            return
        self.selector_to_value_map = OrderedDict()
        for idx, value in self.value_ports.items():
            if idx not in self.selector_ports:
                raise SyntaxErrorException(f"Value input index {idx} doesn't have associated selector")
            self.selector_to_value_map[self.selector_ports[idx]] = value

    def _get_selected_port(self) -> Optional[Junction]:
        """
        Returns the port that the output is equal to in simulation, or None if that's not known
        """
        raise NotImplementedError
    def get_unknown_sim_value(self, output: Junction) -> Any:
        return _get_port_sim_value(self._get_selected_port())
    def _get_sim_choices(self, value_of: Callable) -> Tuple[Sequence[Tuple[str, str]], str]:
        """
        Returns the selectors and their values, then the default value for 'get_sim_expressions'
        """
        # The ports can be connected in any order, SelectFirst needs them in the order of their index
        choices = [(value_of(self.selector_ports[idx]), value_of(self.value_ports[idx])) for idx in sorted(self.selector_ports.keys())]
        return choices, value_of(self.default_port) if self.has_default() else "None"

    def is_combinational(self) -> bool:
        """
        Returns True if the module is purely combinational, False otherwise
        """
        return True


class SelectOne(_SelectOneHot):
    """
    One-hot encoded selector
    """
    outline_limit = 4

    def simulate(self, simulator) -> TSimEvent:
        self.init_map()
        inputs = tuple(self.get_inputs().values())
        while True:
            yield inputs
            self.output_port <<= self._get_selected_port()
    def _get_selected_port(self) -> Optional[Junction]:
        selected_port = None
        for idx, selector in self.selector_ports.items():
            selector_value = selector.sim_value
            if selector_value is None:
                return None # We don't know if this one is selected, so it can't be the default either
            if selector_value != 0:
                value_port = self.value_ports[idx]
                # Normally we don't like several selectors being 1 at the same time (selectors being one-hot), but
                # if the associated values are the same, that's not an actual problem. The and-or logic behind the
                # synthesized logic will actually produce the expected value, so let's accept it.
                if selected_port is not None and selected_port.sim_value != value_port.sim_value:
                    # Due to simultanious changes (that are delayed by delta) it's possible that we have multiple inputs set even if that should not occur in a no-delay simulation
                    return None
                    #raise SimulationException(f"Multiple selectors set on one-hot encoded selector", self)
                selected_port = value_port
        return self.default_port if selected_port is None else selected_port
    def get_sim_expressions(self, value_of: Callable) -> Dict[Junction, str]:
        self.init_map()
        if len(self.selector_ports) != len(self.value_ports):
            return {}
        choices, default = self._get_sim_choices(value_of)
        expression = _get_select_expression(choices, default)
        if len(choices) > 1:
            count = " + ".join(f"({selector} != 0)" for selector, _ in choices)
            pairs = ", ".join(f"({selector}, {value})" for selector, value in choices)
            # Several selectors are set: that's only valid if all of them select the same value
            multiple = f"(lambda values: values.pop() if len(values) == 1 else None)({{value for selector, value in ({pairs}) if selector}})"
            expression = f"({expression}) if {count} < 2 else {multiple}"
        return {self.output_port: expression}

    def get_inline_block(self, back_end: 'BackEnd', target_namespace: Module) -> Generator[InlineBlock, None, None]:
        self.init_map()
        assert len(self.get_outputs()) == 1
        if self.output_port.is_composite():
            output_port_members = tuple(self.output_port.get_leaf_member_junctions())
            selector_to_value_member_map = []
            for idx in range(len(output_port_members)):
                selector_to_value_member_map.append(OrderedDict())
            inline_block = InlineComposite(self.output_port)
            for selector, value_port in self.selector_to_value_map.items():
                for idx, member_port in enumerate(_get_leaf_members(value_port, len(output_port_members))):
                    selector_to_value_member_map[idx][selector] = member_port
            if self.has_default():
                default_member_map = _get_leaf_members(self.default_port, len(output_port_members))
            else:
                default_member_map = [None]*len(selector_to_value_member_map)


            for idx, output_port in enumerate(output_port_members):
                sub_block = InlineExpression(output_port, *self.generate_inline_expression(back_end, target_namespace, output_port_members[idx], selector_to_value_member_map[idx], default_member_map[idx]))
                inline_block.add_member_inlines((sub_block, ))
            yield inline_block
        else:
            default_member = self.default_port if self.has_default() else None
            yield InlineExpression(self.output_port, *self.generate_inline_expression(back_end, target_namespace, self.output_port, self.selector_to_value_map, default_member))

    def generate_inline_expression(self, back_end: 'BackEnd', target_namespace: Module, output_port: Junction, selector_to_value_map: Dict[Junction, Junction], default_member: Optional[Junction]) -> Tuple[str, int, Optional[int]]:
        """
        Returns the expression, its precedence and its width (None, if that's the one of 'output_port')
        """
        assert back_end.language == "SystemVerilog"
        ret_val = ""
        zero = _zero(output_port)
        op_precedence = back_end.get_operator_precedence("?:",None)
        final_precedence = back_end.get_operator_precedence("|",False)
        prefix = "\n\t" if len(selector_to_value_map) >= self.outline_limit else ""
        for selector, value in selector_to_value_map.items():
            selector_expression, _ = selector.get_rhs_expression(back_end, target_namespace, None, op_precedence)
            value_expression, _ = _get_value_expression(value, back_end, target_namespace, output_port.get_net_type(), op_precedence, output_port)
            ret_val += f"{prefix}({selector_expression} ? {value_expression} : {zero}) | "
        assert default_member is None or default_member.is_specialized()
        if default_member is not None:
            default_selector = ""
            op_precedence = back_end.get_operator_precedence("&", False)
            for selector, value in selector_to_value_map.items():
                selector_expression, _ = selector.get_rhs_expression(back_end, target_namespace, None, op_precedence)
                default_selector += f"{selector_expression} | "
            # delete the last '&'
            assert default_selector[-3:] == " | "
            default_selector = default_selector[:-3]
            default_expression, _ = _get_value_expression(default_member, back_end, target_namespace, output_port.get_net_type(), op_precedence, output_port)
            ret_val += f"{prefix}({default_selector} ? {zero} : {default_expression})"
        else:
            assert ret_val[-2:] == "| "
            ret_val = ret_val[:-2] # delete the last '|'
        value_ports = tuple(selector_to_value_map.values()) + (() if default_member is None else (default_member, ))
        return *_cast_operation(ret_val, final_precedence, output_port, back_end), _get_and_or_width(value_ports, output_port)

class SelectFirst(_SelectOneHot):
    """
    Priority encoded selector
    """
    def simulate(self, simulator) -> TSimEvent:
        self.init_map()
        inputs = tuple(self.get_inputs().values())
        while True:
            yield inputs
            self.output_port <<= self._get_selected_port()
    def _get_selected_port(self) -> Optional[Junction]:
        for idx in range(len(self.selector_ports)):
            try:
                selector_value = self.selector_ports[idx].sim_value
            except KeyError:
                raise SimulationException(f"SelectFirst is missing input selector for index {idx}", self)
            try:
                value_port = self.value_ports[idx]
            except KeyError:
                raise SimulationException(f"SelectFirst is missing input value for index {idx}", self)
            if selector_value is None:
                return None
            if selector_value != 0:
                return value_port
        return self.default_port
    def get_sim_expressions(self, value_of: Callable) -> Dict[Junction, str]:
        indices = set(range(len(self.selector_ports)))
        if self.selector_ports.keys() != indices or self.value_ports.keys() != indices:
            return {} # Let 'simulate' report the error
        return {self.output_port: _get_select_expression(*self._get_sim_choices(value_of))}

    def get_inline_block(self, back_end: 'BackEnd', target_namespace: Module) -> Generator[InlineBlock, None, None]:
        #self.init_map()
        assert len(self.get_outputs()) == 1
        if self.output_port.is_composite():
            output_port_members = tuple(self.output_port.get_leaf_member_junctions())
            value_member_map = []
            for idx in range(len(output_port_members)):
                value_member_map.append(OrderedDict())
            inline_block = InlineComposite(self.output_port)
            for selector, value_port in self.value_ports.items():
                for idx, member_port in enumerate(_get_leaf_members(value_port, len(output_port_members))):
                    value_member_map[idx][selector] = member_port

            default_members = _get_leaf_members(self.default_port, len(output_port_members))

            for idx, output_port in enumerate(output_port_members):
                sub_block = InlineExpression(output_port, *self.generate_inline_expression(back_end, target_namespace, output_port, value_member_map[idx], default_members[idx]))
                inline_block.add_member_inlines((sub_block, ))
            yield inline_block
        else:
            yield InlineExpression(self.output_port, *self.generate_inline_expression(back_end, target_namespace, self.output_port, self.value_ports, self.default_port))

    def generate_inline_expression(self, back_end: 'BackEnd', target_namespace: Module, output_port: Junction, value_ports: Dict[int, Junction], default_port: Junction) -> Tuple[str, int, Optional[int]]:
        """
        Returns the expression, its precedence and its width (None, if that's the one of 'output_port')
        """
        assert back_end.language == "SystemVerilog"
        ret_val = ""
        op_precedence = back_end.get_operator_precedence("?:",None)
        # FIXME: we have to make sure we iterate over the selectors in priority order
        for idx in range(len(self.selector_ports)):
            try:
                selector = self.selector_ports[idx]
            except:
                raise SyntaxErrorException(f"SelectFirst is missing input selector for index {idx}")
            try:
                value = value_ports[idx]
            except:
                raise SyntaxErrorException(f"SelectFirst is missing input value for index {idx}")
            selector_expression, _ = selector.get_rhs_expression(back_end, target_namespace, None, op_precedence)
            value_expression, _ = _get_value_expression(value, back_end, target_namespace, output_port.get_net_type(), op_precedence, output_port)
            ret_val += f"{selector_expression} ? {value_expression} : "
        default_expression, _ = _get_value_expression(default_port, back_end, target_namespace, output_port.get_net_type(), op_precedence, output_port)
        ret_val += default_expression
        return *_cast_operation(ret_val, op_precedence, output_port, back_end), _get_values_width((*value_ports.values(), default_port), output_port)


"""
Concatenator
"""

class Concatenator(Module):
    """
    Generic concatenator object, used (mostly) for RHS concatenations, using the concat function below.

    This module is NOT used for LHS concatenations (a[4:1] = b; a[0] = c).
    Those are handled by type-specific PhiSlice modules.
    """
    output_port = Output()

    def construct(self):
        self.raw_input_map = []
        self.input_map = None
        self.allow_keyed_input = False
    def add_input(self, key: 'Key', junction: Junction) -> None:
        name = f"keyed_input_port_{len(self.raw_input_map)}"
        if has_port(self, name):
            raise SyntaxErrorException(f"Can't add input as port. Name '{name}' already exists")
        with ScopedAttr(self, "allow_keyed_input", True):
            port = self.create_named_port(name)
            port <<= junction
        self.raw_input_map.append((key,  getattr(self, name)))
    def create_named_port_callback(self, name: str, net_type: Optional['NetType'] = None) -> Optional[Port]:
        if name.startswith("input_port_"):
            return Input(net_type)
        elif self.allow_keyed_input and name.startswith("keyed_input_port_"):
            return Input(net_type)
        else:
            raise InvalidPortError()
    def create_positional_port_callback(self, idx: int, net_type: Optional['NetType'] = None) -> Tuple[str, Port]:
        name = f"input_port_{idx}"
        return (name, self.create_named_port_callback(name, net_type))

    def finalize_input_map(self, common_net_type: object):
        if self.input_map is not None:
            return
        self.input_map = OrderedDict()
        keyed_inputs = set()
        for (raw_key, input) in self.raw_input_map:
            remaining_key, final_key = common_net_type.resolve_key_sequence_for_set(raw_key)
            if remaining_key is None:
                raise FixmeException(f"We don't yet support slices that can't completely resolve within a single slice. (Example would be Array slice-followed by Number-slice)")
            key = common_net_type.Key(raw_key, common_net_type) # Convert the raw key into something that the common type understands
            if key in self.input_map:
                raise SyntaxErrorException(f"Input key {raw_key} is not unique for concatenator output type {common_net_type}")
            self.input_map[key] = input
            keyed_inputs.add(input)
        for input in self.get_inputs().values():
            if input not in keyed_inputs:
                key = common_net_type.Key(None, None) # Should return a unique key object for sequential inputs
                if key in self.input_map:
                    raise SyntaxErrorException(f"Input key {key} is not unique for concatenator output type {common_net_type}")
                self.input_map[key] = input

    def generate_output_type(self) -> Optional['NumberMeta']:
        from .number import Number
        common_net_type = get_common_net_type(self.get_inputs().values())
        if common_net_type is None:
            raise SyntaxErrorException(f"Can't figure out output port type for Concatenator")
        self.finalize_input_map(common_net_type)
        output_type = common_net_type.concatenated_type(self.input_map)
        return output_type


    def body(self) -> None:
        new_net_type = self.generate_output_type()
        if new_net_type is None:
            raise SyntaxErrorException(f"Can't figure out output port type for Concatenator")
        assert not self.output_port.is_specialized()
        self.output_port.set_net_type(new_net_type)

    def get_inline_block(self, back_end: 'BackEnd', target_namespace: Module) -> Generator[InlineBlock, None, None]:
        yield InlineExpression(self.output_port, *self.generate_inline_expression(back_end, target_namespace))
    def generate_inline_expression(self, back_end: 'BackEnd', target_namespace: Module) -> Tuple[str, int]:
        return self.output_port.get_net_type().compose_concatenated_expression(back_end, self.input_map, target_namespace)
    def has_exact_width(self, output_port: Junction, back_end: 'BackEnd', target_namespace: Module) -> bool:
        # A single source is passed through as it is
        return len(self.get_inputs()) > 1 or super().has_exact_width(output_port, back_end, target_namespace)
    def simulate(self) -> TSimEvent:
        net_type = self.output_port.get_net_type()
        cache = net_type.prep_simulate_concatenated_expression(self.input_map)
        inputs = tuple(self.get_inputs().values())
        while True:
            yield inputs
            self.output_port <<= net_type.simulate_concatenated_expression(cache)
    def get_sim_expressions(self, value_of: Callable) -> Dict[Junction, str]:
        return {self.output_port: self.output_port.get_net_type().get_concatenated_sim_expression(self.input_map, value_of)}

    def is_combinational(self) -> bool:
        """
        Returns True if the module is purely combinational, False otherwise
        """
        return True

def concat(*args, **kwargs):
    return Concatenator(*args, **kwargs)

def _check_reset_value(module: Module) -> None:
    """
    A reset value without a reset is most likely a mistake, so that is refused. A constant inactive reset is the
    explicit way of asking for an initial value only.

    The reset value has to fit into the register or latch as well.
    """
    if module.reset_value_port.has_driver() and not module.reset_port.has_driver():
        raise SyntaxErrorException(
            "The reset value is connected, but the reset port is not. " +
            "If you only need an initial value and no reset, connect the reset port to constant 0."
        )
    if module.reset_value_port.has_driver() and module.reset_value_port.is_specialized():
        value_type = module.reset_value_port.get_net_type()
        net_type = module.output_port.get_net_type()
        if is_number(value_type) and is_number(net_type) and (value_type.min_val < net_type.min_val or value_type.max_val > net_type.max_val):
            raise SyntaxErrorException(f"The reset value doesn't fit: its type is {value_type.__name__}, but the type of the input is {net_type.__name__}")

def _is_unknown(sim_value: Any) -> bool:
    return sim_value is None or getattr(sim_value, "value", sim_value) is None

def _has_reversed_members(port: Junction) -> bool:
    return port.is_composite() and any(reversed or _has_reversed_members(member) for member, reversed in port.get_member_junctions().values())

def _check_no_reversed_members(input_port: Junction, kind: str) -> None:
    """
    Raises an exception if a register or latch is used for an interface with reversed members (or for something that contains one)
    """
    if _has_reversed_members(input_port):
        raise SyntaxErrorException(
            f"A {kind} can't store {input_port.get_net_type().__name__}: it has reversed members, which go from the output to the input. "
            f"For ReadyValid interfaces, use a buffer, such as ForwardBuf, or CdcFifo between clock domains"
        )


class GenericReg(GenericModule):
    sim_expressions_describe = ("simulate", "_reset")

    output_port = Output()
    input_port = Input()
    clock_port = ClkPort()
    reset_port = RstPort()
    reset_value_port = RstValPort()
    clock_en = ClkEnPort()

    def construct(self, clk_edge: EdgeType) -> None:
        self.sync_reset = True
        self.clk_edge = clk_edge
        self.members = None # See _get_members
        if self.clk_edge not in (EdgeType.Negative, EdgeType.Positive):
            raise SyntaxErrorException(f"Unsupported clock edge: {self.clk_edge}")


    def body(self) -> None:
        check_inputs_have_type(self, ("input_port", ))
        new_net_type = self.input_port.get_net_type() if self.input_port.is_specialized() else None
        if new_net_type is None:
            raise SyntaxErrorException(f"Can't figure out output port type for Reg")
        _check_no_reversed_members(self.input_port, "register")
        assert not self.output_port.is_specialized() or self.output_port.get_net_type() is new_net_type
        if not self.output_port.is_specialized():
            self.output_port.set_net_type(new_net_type)
        value_ports = (self.input_port, self.reset_value_port) if self.reset_value_port.has_driver() else (self.input_port, )
        _set_generic_member_types(self.output_port, value_ports)
        _check_reset_value(self)


    def generate(self, netlist: 'Netlist', back_end: 'BackEnd') -> str:
        assert False

    def get_inline_block(self, back_end: 'BackEnd', target_namespace: Module) -> Generator[InlineBlock, None, None]:
        assert len(self.get_outputs()) == 1
        if self.output_port.is_composite():
            if self.input_port.get_net_type() is not self.output_port.get_net_type():
                raise SyntaxErrorException(f"Can only register composite types if the input and output types are the same.")

            input_members = self.input_port.get_leaf_member_junctions()
            output_members = self.output_port.get_leaf_member_junctions()

            if self.reset_value_port.is_specialized():
                if self.input_port.get_net_type() is not self.reset_value_port.get_net_type():
                    raise SyntaxErrorException(f"Can only register composite types if the input and reset_value_port types are the same.")
                reset_value_members = self.reset_value_port.get_leaf_member_junctions()
            else:
                assert not self.reset_value_port.has_driver(), f"Strange: didn't expect a non-specialized input to have a driver..."
                # will cause the logic inside generate_inline_statement to go down the proper path to generate default reset values
                reset_value_members = (self.reset_value_port, ) * len(output_members)

            inline_block = InlineComposite(self.output_port)
            for input_member, output_member, reset_value_member in zip(input_members, output_members, reset_value_members):
                statement = self.generate_inline_statement(back_end, target_namespace, output_member, input_member, reset_value_member)
                sub_block = InlineStatement(output_member, statement)
                inline_block.add_member_inlines((sub_block, ))
            yield inline_block
        else:
            yield InlineStatement((self.output_port,), self.generate_inline_statement(back_end, target_namespace, self.output_port, self.input_port, self.reset_value_port))

    def generate_inline_statement(self, back_end: 'BackEnd', target_namespace: Module, output_port: Junction, input_port: Junction, reset_value_port: Junction) -> str:
        assert back_end.language == "SystemVerilog"

        # A reset value is also given at power-up, with an 'initial' assignment. A variable written by always_ff
        # can't be written by any other process (IEEE 1800-2017 9.2.2.4; slang rejects it, Verilator warns), so
        # such registers use a plain 'always'.
        if back_end.support_always_ff and not self.reset_value_port.is_specialized():
            always = "always_ff"
        else:
            always = "always"

        assert is_module(target_namespace)
        output_name = output_port.get_lhs_name(back_end, target_namespace)
        assert output_name is not None
        clk, _ = self.clock_port.get_rhs_expression(back_end, target_namespace, None, back_end.get_operator_precedence("()")) # Get parenthesis around the expression if it's anything complex
        input_expression, input_precedence = _get_value_expression(input_port, back_end, target_namespace, None, None, output_port)
        if (self.clk_edge == EdgeType.Negative):
            edge = "negedge"
        elif (self.clk_edge == EdgeType.Positive):
            edge = "posedge"
        else:
            raise SyntaxErrorException(f"Unsupported clock edge: {self.clk_edge}")
        if self.clock_en.has_driver():
            enable_expression, _ = self.clock_en.get_rhs_expression(back_end, target_namespace, None, back_end.get_operator_precedence("?:"))
            input_expression, input_precedence = back_end.wrap_expression(input_expression, input_precedence, back_end.get_operator_precedence("?:"))
            input_expression = f"{enable_expression} ? {input_expression} : {output_name}"
            input_precedence = back_end.get_operator_precedence("?:")
        if not self.reset_port.has_driver():
            if self.clock_en.has_driver():
                input_expression, input_precedence = _cast_operation(input_expression, input_precedence, output_port, back_end)
            input_expression, _ = back_end.wrap_expression(input_expression, input_precedence, back_end.get_operator_precedence("<="))
            ret_val = f"{always} @({edge} {clk}) {output_name} <= {input_expression};\n"
        else:
            rst_expression, rst_precedence = self.reset_port.get_rhs_expression(back_end, target_namespace)
            if reset_value_port.has_driver():
                rst_val_expression, _ = _get_value_expression(reset_value_port, back_end, target_namespace, output_port.get_net_type(), back_end.get_operator_precedence("?:"), output_port)
            else:
                rst_val_expression = output_port.get_net_type().get_default_value(back_end)
            input_expression, _ = back_end.wrap_expression(input_expression, input_precedence, back_end.get_operator_precedence("?:"))
            rst_sensitivity_expression, _ = back_end.wrap_expression(rst_expression, rst_precedence, back_end.get_operator_precedence("()"))
            rst_test_expression, _ = back_end.wrap_expression(rst_expression, rst_precedence, back_end.get_operator_precedence("?:"))
            if self.sync_reset:
                ret_val = f"{always} @({edge} {clk})"
            else:
                ret_val = f"{always} @({edge} {clk} or {rst_sensitivity_expression})"
            next_value, _ = _cast_operation(f"{rst_test_expression} ? {rst_val_expression} : {input_expression}", 0, output_port, back_end)
            ret_val += f" {output_name} <= {next_value};\n"
        if self.reset_value_port.is_specialized():
            ret_val += f"initial {output_name} <= {rst_val_expression};\n"
        return ret_val

    def _get_members(self) -> Dict[int, Tuple[Junction, Junction, Any]]:
        """
        Returns each (leaf) member of the output, with the matching member of the input and the reset value, which is either a port
        or a constant. The key is the id of the member.
        """
        if self.members is None:
            def members_of(port: Junction) -> Sequence[Junction]:
                return port.get_leaf_member_junctions() if port.is_composite() else (port, )

            outputs = members_of(self.output_port)
            if self.reset_value_port.has_driver():
                reset_values = members_of(self.reset_value_port)
            else:
                reset_values = tuple(
                    adapt(output.get_net_type().get_default_sim_value(), output.get_net_type(), implicit=False, force=False, allow_memberwise_adapt=False)
                    for output in outputs
                )
            self.members = OrderedDict((id(members[0]), members) for members in zip(outputs, members_of(self.input_port), reset_values))
        return self.members

    def get_unknown_sim_value(self, output: Junction) -> Any:
        # If either the reset or the enable is X, we don't know which value gets loaded. The generated RTL is a series
        # of ?: operators: the result is X, unless all possible values are the same.
        _, input, reset_value = self._get_members()[id(output)]
        reset = self.reset_port.sim_value if self.reset_port.has_driver() else 0
        enable = self.clock_en.sim_value if self.clock_en.has_driver() else 1
        candidates = []
        if _is_unknown(reset) or reset == 1:
            candidates.append(reset_value.sim_value if is_junction(reset_value) else reset_value)
        if _is_unknown(reset) or reset != 1:
            if _is_unknown(enable) or enable == 1:
                # We don't know the value of an input that changes together with the clock either
                candidates.append(None if input.get_sim_edge() != EdgeType.NoEdge else input.sim_value)
            if _is_unknown(enable) or enable != 1:
                candidates.append(output.sim_value)
        if any(_is_unknown(candidate) or candidate != candidates[0] for candidate in candidates):
            return None
        return candidates[0]

    def _get_clocked_sim_expressions(self, value_of: Callable) -> Optional[ClockedSimExpressions]:
        if not self.sync_reset:
            return None
        reset = value_of(self.reset_port) if self.reset_port.has_driver() else None
        enable = value_of(self.clock_en) if self.clock_en.has_driver() else None
        if enable is None:
            condition = "True"
        else:
            condition = enable if reset is None else f"{enable} or {reset}"
        values = OrderedDict()
        for output, input, reset_value in self._get_members().values():
            values[output] = value_of(input) if reset is None else f"{value_of(reset_value)} if {reset} else {value_of(input)}"
        # The reset value is the initial value as well
        return ClockedSimExpressions(self.clock_port, self.clk_edge, condition, values, self._reset if self.reset_value_port.has_driver() else None)

    def _reset(self) -> None:
        for output, _, reset_value in self._get_members().values():
            output <<= reset_value

    def simulate(self) -> TSimEvent:
        members = tuple(self._get_members().values())
        has_reset = self.reset_port.has_driver()
        has_async_reset = has_reset and not self.sync_reset
        has_clk_en = self.clock_en.has_driver()

        # There's nothing to do on the other edge of the clock, so don't even wake up for that
        clock_edge = EdgeTrigger(self.clock_port, self.clk_edge)
        wait_for = (self.reset_port, clock_edge) if has_async_reset else (clock_edge, )
        if self.reset_value_port.has_driver():
            # The reset value is the initial value as well. Modules like this one run first at time 0, so it takes
            # two rounds for the logic that provides the reset value to settle.
            yield 0
            yield 0
            self._reset()
        while True:
            yield wait_for
            if has_async_reset and self.reset_port.sim_value == 1:
                self._reset()
                continue
            edge_type = self.clock_port.get_sim_edge()
            if edge_type is EdgeType.Undefined:
                for output, _, _ in members:
                    output <<= None
            elif edge_type is self.clk_edge:
                reset_value = self.reset_port.sim_value if has_reset else 0
                enable = self.clock_en.sim_value if has_clk_en else 1
                if _is_unknown(reset_value) or _is_unknown(enable):
                    for output, _, _ in members:
                        output <<= self.get_unknown_sim_value(output)
                elif reset_value == 1:
                    self._reset()
                elif enable == 1:
                    for output, input, _ in members:
                        # We don't know if an input that changes together with the clock is sampled before or after the change
                        output <<= None if input.get_sim_edge() != EdgeType.NoEdge else input

class PosReg(GenericReg):
    def __new__(cls, *args, **kwargs):
        return Module.__new__(cls, *args, **kwargs)
    def __init__(self, *args, **kwargs):
        super().__init__(EdgeType.Positive)

class NegReg(GenericReg):
    def __new__(cls, *args, **kwargs):
        return Module.__new__(cls, *args, **kwargs)
    def __init__(self, *args, **kwargs):
        super().__init__(EdgeType.Negative)

Reg = PosReg

class GenericLatchReg(GenericModule):
    output_port = Output()
    input_port = Input()
    clock_port = ClkPort()
    reset_port = RstPort()
    reset_value_port = RstValPort()
    enable = Input(logic)

    def construct(self, clk_edge: EdgeType) -> None:
        self.clk_edge = clk_edge

    def body(self):
        _check_no_reversed_members(self.input_port, "register") # Otherwise, the error would be about the Select below
        r = GenericReg(self.clk_edge)
        r.input_port <<= self.input_port
        r.clock_port <<= self.clock_port
        r.reset_port <<= self.reset_port
        r.reset_value_port <<= self.reset_value_port
        r.clock_en <<= self.enable

        self.output_port <<= Select(self.enable, r.output_port, self.input_port)

class PosLatchReg(GenericLatchReg):
    def __new__(cls, *args, **kwargs):
        return Module.__new__(cls, *args, **kwargs)
    def __init__(self, *args, **kwargs):
        super().__init__(EdgeType.Positive)

class NegLatchReg(GenericLatchReg):
    def __new__(cls, *args, **kwargs):
        return Module.__new__(cls, *args, **kwargs)
    def __init__(self, *args, **kwargs):
        super().__init__(EdgeType.Negative)

LatchReg = PosLatchReg

def SRReg(set, reset):
    state = Wire(logic)
    state <<= Reg(Select(
        set,
        Select(
            reset,
            state,
            0
        ),
        1
    ))
    return state

def RSReg(set, reset):
    state = Wire(logic)
    state <<= Reg(Select(
        reset,
        Select(
            set,
            state,
            1
        ),
        0
    ))
    return state




class GenericLatch(GenericModule):
    output_port = Output()
    input_port = Input()
    latch_port = Input()
    reset_port = RstPort()
    reset_value_port = RstValPort()

    def construct(self, latch_level: int) -> None:
        self.latch_level = latch_level


    def body(self) -> None:
        check_inputs_have_type(self, ("input_port", ))
        new_net_type = self.input_port.get_net_type() if self.input_port.is_specialized() else None
        if new_net_type is None:
            raise SyntaxErrorException(f"Can't figure out output port type for Reg")
        _check_no_reversed_members(self.input_port, "latch")
        assert not self.output_port.is_specialized() or self.output_port.get_net_type() is new_net_type
        if not self.output_port.is_specialized():
            self.output_port.set_net_type(new_net_type)
        value_ports = (self.input_port, self.reset_value_port) if self.reset_value_port.has_driver() else (self.input_port, )
        _set_generic_member_types(self.output_port, value_ports)
        _check_reset_value(self)


    def generate(self, netlist: 'Netlist', back_end: 'BackEnd') -> str:
        assert False

    def get_inline_block(self, back_end: 'BackEnd', target_namespace: Module) -> Generator[InlineBlock, None, None]:
        assert len(self.get_outputs()) == 1
        if self.output_port.is_composite():
            if self.input_port.get_net_type() is not self.output_port.get_net_type():
                raise SyntaxErrorException(f"Can only latch composite types if the input and output types are the same.")

            input_members = self.input_port.get_leaf_member_junctions()
            output_members = self.output_port.get_leaf_member_junctions()

            if self.reset_value_port.is_specialized():
                if self.input_port.get_net_type() is not self.reset_value_port.get_net_type():
                    raise SyntaxErrorException(f"Can only latch composite types if the input and reset_value_port types are the same.")
                reset_value_members = self.reset_value_port.get_leaf_member_junctions()
            else:
                assert not self.reset_value_port.has_driver(), f"Strange: didn't expect a non-specialized input to have a driver..."
                # will cause the logic inside generate_inline_statement to go down the proper path to generate default reset values
                reset_value_members = (self.reset_value_port, ) * len(output_members)

            inline_block = InlineComposite(self.output_port)
            for input_member, output_member, reset_value_member in zip(input_members, output_members, reset_value_members):
                statement = self.generate_inline_statement(back_end, target_namespace, output_member, input_member, reset_value_member)
                sub_block = InlineStatement(output_member, statement)
                inline_block.add_member_inlines((sub_block, ))
            yield inline_block
        else:
            yield InlineStatement((self.output_port,), self.generate_inline_statement(back_end, target_namespace, self.output_port, self.input_port, self.reset_value_port))

    def generate_inline_statement(self, back_end: 'BackEnd', target_namespace: Module, output_port: Junction, input_port: Junction, reset_value_port: Junction) -> str:
        assert back_end.language == "SystemVerilog"

        # A latch holds state, which 'always_comb' forbids: tools (Yosys for one) refuse to infer latches from it
        # always_latch has the same single-writer rule as always_ff, which the 'initial' assignment of a reset value
        # would break: use 'always @(*)' then.
        if back_end.support_always_ff and not self.reset_value_port.is_specialized():
            always = "always_latch"
        else:
            always = "always @(*)"

        assert is_module(target_namespace)
        output_name = output_port.get_lhs_name(back_end, target_namespace)
        assert output_name is not None
        latch, _ = self.latch_port.get_rhs_expression(back_end, target_namespace, None, back_end.get_operator_precedence("()")) # Get parenthesis around the expression if it's anything complex
        # Test the enable on its own, not with '== level': that comparison sizes its operands to 32 bits, so '(~clk) == 1'
        # is never true ('~' inverts the zero-extended bits as well). The condition of an 'if' is evaluated at its own width.
        latch_test = latch if self.latch_level else f"!{latch}"
        input_expression, input_precedence = _get_value_expression(input_port, back_end, target_namespace, None, None, output_port)
        if not self.reset_port.has_driver():
            input_expression, _ = back_end.wrap_expression(input_expression, input_precedence, back_end.get_operator_precedence("<="))
            ret_val = f"{always} if ({latch_test}) {output_name} = {input_expression};\n"
        else:
            rst_expression, rst_precedence = self.reset_port.get_rhs_expression(back_end, target_namespace)
            if reset_value_port.has_driver():
                rst_val_expression, _ = _get_value_expression(reset_value_port, back_end, target_namespace, output_port.get_net_type(), back_end.get_operator_precedence("?:"), output_port)
            else:
                rst_val_expression = output_port.get_net_type().get_default_value(back_end)
            input_expression, _ = back_end.wrap_expression(input_expression, input_precedence, back_end.get_operator_precedence("?:"))
            rst_sensitivity_expression, _ = back_end.wrap_expression(rst_expression, rst_precedence, back_end.get_operator_precedence("()"))
            rst_test_expression, _ = back_end.wrap_expression(rst_expression, rst_precedence, back_end.get_operator_precedence("?:"))
            ret_val = f"{always} if ({rst_test_expression}) {output_name} = {rst_val_expression}; else if ({latch_test}) {output_name} = {input_expression};\n"
        if self.reset_value_port.is_specialized():
            # Not '<=': that would take effect after the 'always @(*)' at time 0 and overwrite its result with
            # an earlier value of the expression, which is X if the reset value is a signal.
            ret_val += f"initial {output_name} = {rst_val_expression};\n"
        return ret_val

    def simulate(self) -> TSimEvent:
        def reset():
            if self.reset_value_port.has_driver():
                self.output_port <<= self.reset_value_port
            else:
                if self.output_port.is_composite():
                    members = self.output_port.get_leaf_member_junctions()
                    for member in members:
                        member <<= member.get_net_type().get_default_sim_value()
                else:
                    self.output_port <<= self.output_port.get_net_type().get_default_sim_value()

        has_reset = self.reset_port.has_driver()
        wait_for = (self.latch_port, self.input_port)
        if has_reset:
            wait_for = (self.reset_port, ) + wait_for
            # The output follows the reset value as well while reset is active
            if self.reset_value_port.has_driver():
                wait_for += (self.reset_value_port, )
        if self.reset_value_port.has_driver():
            # The reset value is the initial value as well. Modules like this one run first at time 0, so it takes
            # two rounds for the logic that provides the reset value to settle.
            yield 0
            yield 0
            reset()
            if self.reset_port.sim_value != 1 and self.latch_port.sim_value == self.latch_level:
                self.output_port <<= self.input_port
        while True:
            yield wait_for

            if has_reset and self.reset_port.sim_value == 1:
                reset()
            else:
                if self.latch_port.sim_value is None:
                    self.output_port <<= None
                elif self.latch_port.sim_value == self.latch_level:
                    self.output_port <<= self.input_port

class HighLatch(GenericLatch):
    def __new__(cls, *args, **kwargs):
        return Module.__new__(cls, *args, **kwargs)
    def __init__(self, *args, **kwargs):
        super().__init__(1)

class LowLatch(GenericLatch):
    def __new__(cls, *args, **kwargs):
        return Module.__new__(cls, *args, **kwargs)
    def __init__(self, *args, **kwargs):
        super().__init__(0)

Latch = LowLatch



class RSFlop(Module):
    q = Output(logic)
    r = Input(logic)
    s = Input(logic)

    def generate(self, netlist: 'Netlist', back_end: 'BackEnd') -> str:
        return """
module RSFlop (
    input logic r,
    input logic s,
    output logic q
);

    always_latch begin
        if (s & r)
            q = 1'bx;
        else if (r)
            q = 1'b0;
        else if (s)
            q = 1'b1;
    end
endmodule
"""

    def simulate(self) -> TSimEvent:
        while True:
            yield (self.r, self.s)

            if self.r.sim_value is None or self.s.sim_value is None or (self.r.sim_value == 1 and self.s.sim_value == 1):
                self.q <<= None
            elif self.r.sim_value == 1:
                self.q <<= 0
            elif self.s.sim_value == 1:
                self.q <<= 1
            else:
                pass
