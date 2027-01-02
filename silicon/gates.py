from .module import Module, InlineBlock, InlineExpression
from typing import Dict, Optional, Tuple, Any, Generator, Union, Callable, Iterable
from .port import Input, Output, Port, is_junction_base, get_operator_function, _has_type_operator
from .number import logic, Number
from .exceptions import SyntaxErrorException, InvalidPortError
from .utils import first, get_common_net_type, check_inputs_have_type, TSimEvent, adjust_precision, NetValue, get_sim_bits, int_to_str

def _is_sim_none(arg: Any) -> bool:
    return arg is None or get_sim_bits(arg.sim_value) is None

def _sim_value(arg: Any) -> Any:
    try:
        raw_val = arg.sim_value
    except AttributeError:
        raw_val = arg
    if type(raw_val) is int or isinstance(raw_val, NetValue):
        return raw_val
    try:
        return raw_val.as_number()
    except AttributeError:
        return raw_val
    #if is_junction(arg):
    #    return arg.sim_value
    #return arg

def _covers_unknown(value: Any, unknown: 'Junction', output: 'Junction') -> bool:
    """
    Returns True if 'value' has a 1 in every bit of 'output' that 'unknown' (an input that is X) can influence. In that
    case, ORing the two gives 'value', no matter what the unknown bits are.

    An unsigned input can only influence its own bits, a signed one is sign-extended to the width of the output.
    """
    # All inputs and the output have the same precision: result_type doesn't allow anything else
    unknown_bits = (1 << (output if _is_signed(unknown) else unknown).get_num_bits()) - 1
    return unknown_bits & ~get_sim_bits(value) == 0

def _invert(value: Any, output: 'Junction') -> Union[int, 'Number.NetValue']:
    """
    Inverts all bits of 'value' (which is not X and has the precision of 'output'), in the type of 'output'.
    """
    return output.get_net_type().bits_to_net_value(~get_sim_bits(value))

def _get_invert_expression(value: str, output: 'Junction') -> str:
    """
    The same as _invert for 'get_sim_expressions'
    """
    # The inverse of a signed number is always representable
    if output.signed:
        return f"~({value})"
    return f"~({value}) & {int_to_str((1 << output.get_num_bits()) - 1)}"

def _is_signed(port: 'Junction') -> bool:
    if not port.is_specialized():
        return False
    return bool(getattr(port.get_net_type(), "signed", False))


def get_operand_expression(
    port: 'Junction',
    back_end: 'BackEnd',
    target_namespace: Module,
    default_type: Optional['NetType'],
    outer_precedence: Optional[int],
    context_bits: Optional[int],
    context_signed: bool = False
) -> Tuple[str, int]:
    """
    Returns the RHS expression of 'port' for use as an operand of a Verilog operation that is 'context_bits' wide and
    signed if 'context_signed' is set.

    Verilog sizes most operators by their context, not by their operands: in 'a4 + b8' the expression 'a4' is evaluated
    at 8 bits (or wider). For a plain name that's the zero- or sign-extension Silicon means, but for an expression such
    as '~a4' it isn't: the inversion happens after the extension, so the extended bits become 1s. And if any operand of
    an operation is unsigned, Verilog evaluates the whole operation as unsigned, zero-extending the signed operands.

    So:
    - an unsigned operand of a signed operation becomes '$signed({1'b0, x})': zero-extended, and signed.
    - an operand that Verilog evaluates at more bits than the context has is cast to its own size. Otherwise, it would widen the
      whole operation. This happens if the result of an operation is narrower than its operands, such as for 'a & 3'h7'.
    - an operand narrower than the context that isn't a plain name is put in a concatenation: '{x}' (or '$signed({x})'),
      whose operand is evaluated at its own width.
    Anything else is returned as get_rhs_expression would (with parentheses as needed for 'outer_precedence').
    """
    from .number import is_number, get_back_end_width
    braces_precedence = back_end.get_operator_precedence("{}")
    expression, precedence = port.get_rhs_expression(back_end, target_namespace, default_type, braces_precedence)
    if not port.is_specialized() or not is_number(port.get_net_type()):
        return back_end.wrap_expression(expression, precedence, outer_precedence)
    signed = _is_signed(port)
    needs_sign_bit = context_signed and not signed
    if context_bits is not None:
        back_end_width = get_back_end_width(port, back_end, target_namespace)
        if back_end_width > port.get_num_bits() and back_end_width + (1 if needs_sign_bit else 0) > context_bits:
            expression, precedence = f"{port.get_num_bits()}'({expression})", back_end.cast_precedence()
    if needs_sign_bit:
        return back_end.signed_cast(f"{{1'b0, {expression}}}"), 0
    if context_bits is not None and port.get_num_bits() < context_bits and precedence > back_end.get_operator_precedence("()"):
        expression = f"{{{expression}}}"
        if signed:
            expression = back_end.signed_cast(expression)
        return expression, 0
    return back_end.wrap_expression(expression, precedence, outer_precedence)

def restore_operand_sign(port: 'Junction', operand: str, adjusted: str, precedence: int, back_end: 'BackEnd', context_signed: bool) -> Tuple[str, int]:
    """
    Makes sure that an operand ('operand', as returned by get_operand_expression) of a signed operation stays signed after
    its precision got adjusted (to 'adjusted').

    Padding the fractional bits is a concatenation, which is unsigned. adjust_precision restores the sign of signed ports, but
    doesn't know about unsigned ones that were made signed for the sake of the operation. Without the cast, the whole operation
    would become unsigned.
    """
    if context_signed and not _is_signed(port) and adjusted != operand:
        return back_end.signed_cast(adjusted), 0
    return adjusted, precedence


def size_inverted_operand(gate: 'Gate', operand: str, precedence: int, back_end: 'BackEnd', target_namespace: Module) -> Tuple[str, int]:
    """
    Makes sure that the operand of an inversion has the width of the output of the gate.

    '~a' has as many bits as 'a'. If that's a 4-bit net adapted to 8 bits, the upper bits are only inverted if the context happens
    to be (at least) 8 bits wide. If it's the 2-bit result of 'x >> 2', there are extra 1s above it. The same happens if the operands
    are wider than the output, such as for 'nand_gate(a, 7)', or if they get a sign bit. Neither matters for signed values: inverting a
    sign-extended value is the same as sign-extending the inverted one.
    """
    from .number import has_exact_width
    output_port = gate.output_port
    inputs = tuple(gate.get_inputs().values())
    if output_port.signed:
        return operand, precedence
    if gate.get_widest_operand_bits(back_end) == output_port.length and all(has_exact_width(input, back_end, target_namespace) for input in inputs):
        return operand, precedence
    return f"{output_port.length}'({operand})", back_end.cast_precedence()


class Gate(Module):
    output_port = Output()

    sim_expressions_describe = ("simulate", "sim_op", "final_sim_op")

    def construct(self):
        self.max_input_cnt = None
        self.replaceable_operands = () # The operands and the names of their operators, see '_create_operator_gate'
    def generate_output_type(self) -> Optional['NumberMeta']:
        from .number import Number
        common_net_type = get_common_net_type(self.get_inputs().values())
        if common_net_type is None:
            raise SyntaxErrorException(f"Can't figure out output port type for gate {self}")
        output_type = common_net_type.result_type(tuple(input.get_net_type() for input in self.get_inputs().values()), self.get_operation_str())
        return output_type
    def get_operation_str(self) -> str:
        raise NotImplementedError

    def get_replacement(self) -> Optional[Callable[[], Any]]:
        """
        If a net type has its own version of the operator that created this gate, that should've been called instead. That wasn't
        possible if the type of the operand wasn't known at that time.
        """
        inputs = tuple(self.get_inputs().values())
        if not any(_has_type_operator(input, name) for input, (_, name) in zip(inputs, self.replaceable_operands)):
            return None
        operator_function = get_operator_function(first(name for _, name in self.replaceable_operands if name is not None))
        # Nets come from our inputs, because they have a type by now. Everything else, such as integers, is passed on as it was.
        operands = tuple(
            input.get_source() if is_junction_base(operand) else operand
            for input, (operand, _) in zip(inputs, self.replaceable_operands)
        )
        return lambda: operator_function(*operands)

    def body(self) -> None:
        check_inputs_have_type(self, self.get_inputs().keys())
        new_net_type = self.generate_output_type()
        assert not self.output_port.is_specialized() or new_net_type is None
        if new_net_type is not None:
            self.output_port.set_net_type(new_net_type)
    def create_positional_port_callback(self, idx: int, net_type: Optional['NetType'] = None) -> Tuple[str, Port]:
        name = f"input_port_{idx}"
        return (name, self.create_named_port_callback(name, net_type))
    def create_named_port_callback(self, name: str, net_type: Optional['NetType'] = None) -> Optional[Port]:
        from .number import Number

        if self.max_input_cnt is not None and len(self.get_inputs()) > self.max_input_cnt:
            raise InvalidPortError()

        if name.startswith("input_port_"):
            return Input(net_type)
        else:
            raise InvalidPortError()

    def get_operand_precision(self) -> Optional[int]:
        """
        Returns the precision that all operands are adjusted to, to align their binary points. None, if the operation doesn't need that.
        """
        return self.output_port.precision

    def get_added_precision(self, input: 'Junction') -> int:
        """
        Returns the number of fractional bits that 'input' gets in addition to its own ones
        """
        precision = self.get_operand_precision()
        return 0 if precision is None else max(precision - input.precision, 0)

    def adjust_fractional(self, input: 'Junction', input_expression: str, input_precedence: int, back_end: 'BackEnd') -> Tuple[str, int]:
        precision = self.get_operand_precision()
        if precision is None:
            return input_expression, input_precedence
        return adjust_precision(input, input_expression, input_precedence, precision, back_end)

    def get_operand_context(self, back_end: 'BackEnd') -> Tuple[Optional[int], bool]:
        """
        Returns the bit-width and the signedness the target language evaluates the operands of this gate's operation at
        (see get_operand_expression). By default that's the widest of the output and the inputs (with their binary points aligned),
        signed if any of them is.
        """
        assert back_end.language == "SystemVerilog"
        ports = list(self.get_inputs().values())
        widths = [input.get_num_bits() + self.get_added_precision(input) for input in ports if input.is_specialized()]
        if self.output_port.is_specialized():
            ports.append(self.output_port)
            widths.append(self.output_port.get_num_bits())
        bits = max(widths, default=None)
        signed = any(_is_signed(p) for p in ports)
        return bits, signed

    def get_widest_operand_bits(self, back_end: 'BackEnd') -> int:
        """
        Returns the width of the widest operand in the generated expression. Unsigned operands of signed operations have an extra bit.
        """
        _, context_signed = self.get_operand_context(back_end)
        return max(
            input.get_num_bits() + self.get_added_precision(input) + (1 if context_signed and not _is_signed(input) else 0)
            for input in self.get_inputs().values()
        )

    def is_back_end_signed(self, back_end: 'BackEnd') -> bool:
        """
        Returns True if the expression generated for 'back_end' is signed in the target language. That can be different from the signedness
        of the output: 'a & b' can't be negative if only one of the inputs can, but it's a signed operation in Verilog.

        All operands are made signed if any of the inputs or the output is (see get_operand_context), and that makes the expression signed.
        """
        assert back_end.language == "SystemVerilog"
        return self.get_operand_context(back_end)[1]

    def has_exact_width(self, output_port: 'Junction', back_end: 'BackEnd', target_namespace: Module) -> bool:
        _, context_signed = self.get_operand_context(back_end)
        for input in self.get_inputs().values():
            bits = input.get_num_bits() + self.get_added_precision(input)
            if bits > output_port.length:
                return False
            if context_signed and not _is_signed(input) and bits >= output_port.length:
                return False # Unsigned operands of signed operations get an extra bit
        return super().has_exact_width(output_port, back_end, target_namespace)

    def get_adjusted_operand_expression(
        self,
        input: 'Junction',
        back_end: 'BackEnd',
        target_namespace: Module,
        outer_precedence: Optional[int],
        context_bits: Optional[int],
        context_signed: bool
    ) -> Tuple[str, int]:
        """
        Returns the expression for an input, adjusted to the width, signedness and precision of the operation
        """
        if context_bits is not None:
            context_bits -= self.get_added_precision(input) # Those are appended to the operand
        operand, precedence = get_operand_expression(input, back_end, target_namespace, self.output_port.get_net_type(), outer_precedence, context_bits, context_signed)
        expression, precedence = self.adjust_fractional(input, operand, precedence, back_end)
        return restore_operand_sign(input, operand, expression, precedence, back_end, context_signed)

    def generate(self, netlist: 'Netlist', back_end: 'BackEnd') -> str:
        raise SyntaxErrorException(f"Gates don't support 'outlining'.")

    def is_combinational(self) -> bool:
        """
        Returns True if the module is purely combinational, False otherwise
        """
        return True

"""
==========================================================================================================================
=== N-input operations
==========================================================================================================================
"""
class NInputGate(Gate):
    """
    A generic gate implementation for things where 'N' repeated operations over similar structures is supported. Things, such as (A & B & C) or (aa + bb + cc).
    """
    def sim_op(self, next_value: Any, partial_output: Any) -> Any:
        """
        Combines the value of an input with the result so far. Neither of them is X.
        """
        raise NotImplementedError
    def sim_op_unknown(self, unknown_input: Port, partial_output: Any) -> Any:
        """
        Combines an input that is X with the result so far, which is not X. Returns None if the result is X.
        """
        return None
    def final_sim_op(self, output: Any) -> Any:
        """
        Computes the output from the combined value of all inputs, which is not X.
        """
        return output
    def simulate(self) -> TSimEvent:
        inputs = tuple(self.get_inputs().values())
        while True:
            yield inputs
            self.output_port <<= self._get_sim_output(inputs)
    def get_unknown_sim_value(self, output: 'Junction') -> Any:
        return self._get_sim_output(self.get_inputs().values())
    def _get_sim_output(self, inputs: Iterable[Port]) -> Any:
        # We take all the known inputs first, then the ones that are X.
        # The reason is the following: let's assume we compute the two-bit OR of None | 1 | 2.
        # In this case, the result should be 3. But, if we initialize the partial output with
        # None first, then we never arrive at the right conclusion
        unknown_inputs = []
        out_val = None
        for input in inputs:
            value = input.sim_value
            if type(value) is not int: # By far the most common case
                value = _sim_value(value)
                if get_sim_bits(value) is None:
                    value = None
            if value is None:
                unknown_inputs.append(input)
            elif out_val is None:
                out_val = value
            else:
                out_val = self.sim_op(value, out_val)
        for input in unknown_inputs:
            if out_val is None:
                break
            out_val = self.sim_op_unknown(input, out_val)
        return None if out_val is None else self.final_sim_op(out_val)
    def get_joined_sim_expression(self, value_of: Callable, operator: str) -> str:
        return f" {operator} ".join(value_of(input) for input in self.get_inputs().values())
    def generate_op(self, back_end: str) -> Tuple[str, int]:
        raise NotImplementedError
    def generate_final_op(self, back_end: str) -> Tuple[str, int]:
        return None, None
    def get_inline_block(self, back_end: 'BackEnd', target_namespace: Module) -> Generator[InlineBlock, None, None]:
        assert len(self.get_outputs()) == 1
        back_end_width = self.get_widest_operand_bits(back_end)
        yield InlineExpression(self.output_port, *self.generate_inline_expression(back_end, target_namespace), back_end_width, self.is_back_end_signed(back_end))

    def generate_inline_expression(self, back_end: 'BackEnd', target_namespace: Module) -> Tuple[str, int]:
        assert back_end.language == "SystemVerilog"
        ret_val = ""
        first = True
        op, op_precedence = self.generate_op(back_end)
        context_bits, context_signed = self.get_operand_context(back_end)
        for input in self.get_inputs().values():
            if not first:
                ret_val += f" {op} "
            first = False
            input_expression, _ = self.get_adjusted_operand_expression(input, back_end, target_namespace, op_precedence, context_bits, context_signed)
            ret_val += input_expression
        final_op, final_precedence = self.generate_final_op(back_end)
        if final_op is not None:
            assert final_precedence is not None
            # The only final operation we have is the inversion
            sized_operand, sized_precedence = size_inverted_operand(self, ret_val, op_precedence, back_end, target_namespace)
            if sized_operand == ret_val:
                ret_val = f"{final_op}({ret_val})"
            else:
                sized_operand, _ = back_end.wrap_expression(sized_operand, sized_precedence, final_precedence - 1)
                ret_val = f"{final_op}{sized_operand}"
            op_precedence = final_precedence
        return ret_val, op_precedence

class and_gate(NInputGate):
    def sim_op(self, next_value: Any, partial_output: Any) -> Any:
        return next_value & partial_output
    def sim_op_unknown(self, unknown_input: Port, partial_output: Any) -> Any:
        return 0 if partial_output == 0 else None
    def get_sim_expressions(self, value_of: Callable) -> Dict['Junction', str]:
        return {self.output_port: self.get_joined_sim_expression(value_of, "&")}
    def generate_op(self, back_end: 'BackEnd') -> Tuple[str, int]:
        assert back_end.language == "SystemVerilog"
        return "&", back_end.get_operator_precedence("&", back_end.BINARY)
    def get_operation_str(self) -> str:
        return "AND"

class nand_gate(NInputGate):
    def sim_op(self, next_value: Any, partial_output: Any) -> Any:
        return next_value & partial_output
    def sim_op_unknown(self, unknown_input: Port, partial_output: Any) -> Any:
        return 0 if partial_output == 0 else None
    def final_sim_op(self, output):
        return _invert(output, self.output_port)
    def get_sim_expressions(self, value_of: Callable) -> Dict['Junction', str]:
        return {self.output_port: _get_invert_expression(self.get_joined_sim_expression(value_of, "&"), self.output_port)}
    def generate_op(self, back_end: 'BackEnd') -> Tuple[str, int]:
        assert back_end.language == "SystemVerilog"
        return "&", back_end.get_operator_precedence("&", back_end.BINARY)
    def generate_final_op(self, back_end):
        assert back_end.language == "SystemVerilog"
        op = "~"
        return op, back_end.get_operator_precedence(op, back_end.UNARY)
    def has_exact_width(self, output_port: 'Junction', back_end: 'BackEnd', target_namespace: Module) -> bool:
        # See size_inverted_operand
        return not output_port.signed or super().has_exact_width(output_port, back_end, target_namespace)
    def get_operation_str(self) -> str:
        return "NAND"



class or_gate(NInputGate):
    def sim_op(self, next_value: Any, partial_output: Any) -> Any:
        return next_value | partial_output
    def sim_op_unknown(self, unknown_input: Port, partial_output: Any) -> Any:
        return partial_output if _covers_unknown(partial_output, unknown_input, self.output_port) else None
    def get_sim_expressions(self, value_of: Callable) -> Dict['Junction', str]:
        return {self.output_port: self.get_joined_sim_expression(value_of, "|")}
    def generate_op(self, back_end: 'BackEnd') -> Tuple[str, int]:
        assert back_end.language == "SystemVerilog"
        return "|", back_end.get_operator_precedence("|", back_end.BINARY)
    def get_operation_str(self) -> str:
        return "OR"

class nor_gate(NInputGate):
    def sim_op(self, next_value: Any, partial_output: Any) -> Any:
        return next_value | partial_output
    def sim_op_unknown(self, unknown_input: Port, partial_output: Any) -> Any:
        return partial_output if _covers_unknown(partial_output, unknown_input, self.output_port) else None
    def final_sim_op(self, output):
        return _invert(output, self.output_port)
    def get_sim_expressions(self, value_of: Callable) -> Dict['Junction', str]:
        return {self.output_port: _get_invert_expression(self.get_joined_sim_expression(value_of, "|"), self.output_port)}
    def generate_op(self, back_end: 'BackEnd') -> Tuple[str, int]:
        assert back_end.language == "SystemVerilog"
        return "|", back_end.get_operator_precedence("|", back_end.BINARY)
    def generate_final_op(self, back_end):
        assert back_end.language == "SystemVerilog"
        op = "~"
        return op, back_end.get_operator_precedence(op, back_end.UNARY)
    def has_exact_width(self, output_port: 'Junction', back_end: 'BackEnd', target_namespace: Module) -> bool:
        # See size_inverted_operand
        return not output_port.signed or super().has_exact_width(output_port, back_end, target_namespace)
    def get_operation_str(self) -> str:
        return "NOR"

class xor_gate(NInputGate):
    def sim_op(self, next_value: Any, partial_output: Any) -> Any:
        return next_value ^ partial_output
    def get_sim_expressions(self, value_of: Callable) -> Dict['Junction', str]:
        return {self.output_port: self.get_joined_sim_expression(value_of, "^")}
    def generate_op(self, back_end: 'BackEnd') -> Tuple[str, int]:
        assert back_end.language == "SystemVerilog"
        return "^", back_end.get_operator_precedence("^", back_end.BINARY)
    def get_operation_str(self) -> str:
        return "XOR"

class sum_gate(NInputGate):
    def sim_op(self, next_value: Any, partial_output: Any) -> Any:
        return next_value + partial_output
    def get_sim_expressions(self, value_of: Callable) -> Dict['Junction', str]:
        return {self.output_port: self.get_joined_sim_expression(value_of, "+")}
    def generate_op(self, back_end: 'BackEnd') -> Tuple[str, int]:
        assert back_end.language == "SystemVerilog"
        return "+", back_end.get_operator_precedence("+", back_end.BINARY)
    def get_operation_str(self) -> str:
        return "SUM"

class prod_gate(NInputGate):
    def sim_op(self, next_value: Any, partial_output: Any) -> Any:
        return next_value * partial_output
    def get_sim_expressions(self, value_of: Callable) -> Dict['Junction', str]:
        return {self.output_port: self.get_joined_sim_expression(value_of, "*")}
    def generate_op(self, back_end: 'BackEnd') -> Tuple[str, int]:
        assert back_end.language == "SystemVerilog"
        return "*", back_end.get_operator_precedence("*", back_end.BINARY)
    def get_operation_str(self) -> str:
        return "PROD"
    def get_operand_precision(self) -> Optional[int]:
        return None






"""
==========================================================================================================================
=== Unary operations
==========================================================================================================================
"""

class UnaryGate(Gate):
    def construct(self):
        super().construct()
        self.max_input_cnt = 1
    def generate_op(self, back_end: 'BackEnd') -> Tuple[str, int]:
        raise NotImplementedError

    def get_inline_block(self, back_end: 'BackEnd', target_namespace: Module) -> Generator[InlineBlock, None, None]:
        assert len(self.get_outputs()) == 1
        yield InlineExpression(self.output_port, *self.generate_inline_expression(back_end, target_namespace), self.get_back_end_width(back_end), self.is_back_end_signed(back_end))

    def get_back_end_width(self, back_end: 'BackEnd') -> Optional[int]:
        """
        Returns the width the target language evaluates the expression at on its own, or None if that's the width of the output.
        """
        return None

    def generate_inline_expression(self, back_end: 'BackEnd', target_namespace: Module) -> Tuple[str, int]:
        assert back_end.language == "SystemVerilog"
        ret_val = ""
        op, op_precedence = self.generate_op(back_end)
        ret_val += f" {op} "
        # The operation happens at the output's width and signedness: '-a' of an unsigned 'a' is a signed negation
        context_bits, context_signed = self.get_operand_context(back_end)
        input_expression, input_precedence = get_operand_expression(self.input_port_0, back_end, target_namespace, self.output_port.get_net_type(), op_precedence, context_bits, context_signed)
        input_expression, input_precedence = self.adjust_fractional(self.input_port_0, input_expression, input_precedence, back_end)
        input_expression, input_precedence = self.size_operand(input_expression, input_precedence, back_end, target_namespace)
        # The operand of a unary operator must be a primary: '~ ~a' is not legal Verilog (Yosys accepts it, Icarus doesn't), it has to be '~ (~a)'
        input_expression, _ = back_end.wrap_expression(input_expression, input_precedence, op_precedence - 1)
        ret_val += input_expression
        return ret_val, op_precedence

    def size_operand(self, operand: str, precedence: int, back_end: 'BackEnd', target_namespace: Module) -> Tuple[str, int]:
        return operand, precedence

    def sim_op(cls, input: Port) -> Any:
        raise NotImplementedError
    def simulate(self) -> TSimEvent:
        inputs = tuple(self.get_inputs().values())
        while True:
            yield inputs
            self.output_port <<= self.sim_op(self.input_port_0)

class not_gate(UnaryGate):
    def sim_op(self, input: Port) -> Any:
        input_val = _sim_value(input)
        if get_sim_bits(input_val) is None:
            return None
        return _invert(input_val, self.output_port)
    def get_sim_expressions(self, value_of: Callable) -> Dict['Junction', str]:
        return {self.output_port: _get_invert_expression(value_of(self.input_port_0), self.output_port)}
    def generate_op(self, back_end: 'BackEnd') -> Tuple[str, int]:
        assert back_end.language == "SystemVerilog"
        return "~", back_end.get_operator_precedence("~", back_end.UNARY)
    def size_operand(self, operand: str, precedence: int, back_end: 'BackEnd', target_namespace: Module) -> Tuple[str, int]:
        return size_inverted_operand(self, operand, precedence, back_end, target_namespace)
    def has_exact_width(self, output_port: 'Junction', back_end: 'BackEnd', target_namespace: Module) -> bool:
        # See size_inverted_operand
        return not output_port.signed or super().has_exact_width(output_port, back_end, target_namespace)
    def get_operation_str(self) -> str:
        return "NOT"

class neg_gate(UnaryGate):
    def sim_op(cls, input: Port) -> Any:
        input = _sim_value(input)
        if input is None:
            return None
        return -input
    def get_sim_expressions(self, value_of: Callable) -> Dict['Junction', str]:
        return {self.output_port: f"-{value_of(self.input_port_0)}"}
    def get_back_end_width(self, back_end: 'BackEnd') -> Optional[int]:
        assert back_end.language == "SystemVerilog"
        # The most negative value needs an extra bit when negated. Unsigned inputs got one already, when they were made signed.
        return self.input_port_0.get_num_bits() + (0 if _is_signed(self.input_port_0) else 1)
    def generate_op(self, back_end: 'BackEnd') -> Tuple[str, int]:
        assert back_end.language == "SystemVerilog"
        return "-", back_end.get_operator_precedence("-", back_end.UNARY)
    def get_operation_str(self) -> str:
        return "NEG"

class pos_gate(UnaryGate):
    """
    Only needed until the type of the input is known. After that, it's replaced by the operator of the type, or by the input itself.
    """
    def get_replacement(self) -> Optional[Callable[[], Any]]:
        source = self.input_port_0.get_source()
        return super().get_replacement() or (lambda: source)

class abs_gate(UnaryGate):
    def sim_op(cls, input: Port) -> Any:
        input = _sim_value(input)
        if input is None:
            return None
        return abs(input)
    def get_sim_expressions(self, value_of: Callable) -> Dict['Junction', str]:
        return {self.output_port: f"abs({value_of(self.input_port_0)})"}
    def generate_inline_expression(self, back_end: 'BackEnd', target_namespace: Module) -> Tuple[str, int]:
        assert back_end.language == "SystemVerilog"
        context_bits, context_signed = self.get_operand_context(back_end)
        input_expression, input_precedence = get_operand_expression(self.input_port_0, back_end, target_namespace, self.output_port.get_net_type(), None, context_bits, context_signed)
        input_expression, input_precedence = self.adjust_fractional(self.input_port_0, input_expression, input_precedence, back_end)
        if not _is_signed(self.input_port_0):
            return input_expression, input_precedence # Can't be negative
        # The operand of a unary operator must be a primary
        input_expression, _ = back_end.wrap_expression(input_expression, input_precedence, back_end.get_operator_precedence("-", back_end.UNARY) - 1)
        # The zero must be signed: comparing with an unsigned 1'b0 makes the comparison unsigned, and a negative input 'greater'
        return f"{input_expression} > 1'sb0 ? {input_expression} : -{input_expression}", back_end.get_operator_precedence("?:", None)
    def get_back_end_width(self, back_end: 'BackEnd') -> Optional[int]:
        assert back_end.language == "SystemVerilog"
        return self.input_port_0.get_num_bits()
    def get_operation_str(self) -> str:
        return "ABS"

class ChangeByOneGate(UnaryGate):
    """
    Common implementation of 'increment' and 'decrement'
    """
    operator = None
    def generate_output_type(self) -> Optional['NumberMeta']:
        from .number import Number, is_number
        input_type = self.input_port_0.get_net_type()
        if not is_number(input_type):
            raise SyntaxErrorException(f"Only numbers can be used with '{type(self).__name__}', not {input_type.get_type_name()}")
        return Number(length=input_type.length, signed=input_type.signed, precision=input_type.precision)
    def sim_op(self, input: Port) -> Any:
        input_bits = get_sim_bits(_sim_value(input))
        if input_bits is None:
            return None
        one = 1 << self.output_port.precision
        return self.output_port.get_net_type().bits_to_net_value(input_bits + one if self.operator == "+" else input_bits - one)
    def get_sim_expressions(self, value_of: Callable) -> Dict['Junction', str]:
        # Fractional numbers are not supported here: those use 'simulate'
        input_type = self.input_port_0.get_net_type()
        change = 1 if self.operator == "+" else -1
        return {self.output_port: self.output_port.get_net_type().bits_to_sim_expression(
            f"({value_of(self.input_port_0)} {self.operator} 1)", input_type.min_val + change, input_type.max_val + change
        )}
    def generate_inline_expression(self, back_end: 'BackEnd', target_namespace: Module) -> Tuple[str, int]:
        assert back_end.language == "SystemVerilog"
        input = self.input_port_0
        bits, signed = self.output_port.length, self.output_port.signed
        precedence = back_end.get_operator_precedence(self.operator, back_end.BINARY)
        input_expression, _ = get_operand_expression(input, back_end, target_namespace, self.output_port.get_net_type(), precedence, bits, signed)
        # Without integer bits, there's nothing to change
        one = f"{bits}'{'sh' if signed else 'h'}{(1 << self.output_port.precision) & ((1 << bits) - 1):x}"
        # The cast removes the carry. Without that, the result would have more bits as a part of a wider expression.
        return f"{bits}'({input_expression} {self.operator} {one})", back_end.cast_precedence()

class increment(ChangeByOneGate):
    """
    Returns its input + 1, using the same number of bits as the input. The result is signed if the input is.

    The result wraps around when it runs out of bits: from 15 to 0 for Unsigned(4), and from 7 to -8 for Signed(4).

    NOTE: only the number of bits matters, not the range: 9 becomes 10 for Number(min_val=0, max_val=9), so the result is Unsigned(4).
          The range of an expression is calculated by Silicon, so wrapping around at the end of that would be a surprise.
    """
    operator = "+"

class decrement(ChangeByOneGate):
    """
    Returns its input - 1, using the same number of bits as the input. See 'increment' for the details.
    """
    operator = "-"

class bool_gate(UnaryGate):
    def construct(self):
        super().construct()
        from .number import logic
        self.output_port.set_net_type(logic)
    def sim_op(cls, input: Port) -> Any:
        input = _sim_value(input)
        if input is None:
            return None
        return 1 if input else 0
    def get_sim_expressions(self, value_of: Callable) -> Dict['Junction', str]:
        return {self.output_port: f"1 if {value_of(self.input_port_0)} else 0"}
    def generate_output_type(self) -> Optional['NumberMeta']:
        return None
    def is_back_end_signed(self, back_end: 'BackEnd') -> bool:
        assert back_end.language == "SystemVerilog"
        return False
    def generate_inline_expression(self, back_end: 'BackEnd', target_namespace: Module) -> Tuple[str, int]:
        assert back_end.language == "SystemVerilog"
        op_precedence = back_end.get_operator_precedence("==", True)
        input_expression, _ = self.input_port_0.get_rhs_expression(back_end, target_namespace, self.output_port.get_net_type(), op_precedence)
        # True for any non-zero value, as in simulation (sim_op returns bool(input))
        return f"{input_expression} != 1'b0", op_precedence





"""
==========================================================================================================================
=== Binary operations
==========================================================================================================================
"""

class BinaryGate(Gate):
    def construct(self):
        super().construct()
        self.max_input_cnt = 2

    def generate_op(self, back_end: str) -> Tuple[str, int]:
        raise NotImplementedError

    def get_inline_block(self, back_end: 'BackEnd', target_namespace: Module) -> Generator[InlineBlock, None, None]:
        assert len(self.get_outputs()) == 1
        yield InlineExpression(self.output_port, *self.generate_inline_expression(back_end, target_namespace), self.get_back_end_width(back_end), self.is_back_end_signed(back_end))

    def generate_inline_expression(self, back_end: 'BackEnd', target_namespace: Module) -> Tuple[str, int]:
        assert back_end.language == "SystemVerilog"
        ret_val = ""
        first = True
        op, op_precedence = self.generate_op(back_end)
        for idx, input in enumerate(self.get_inputs().values()):
            if not first:
                ret_val += f" {op} "
            first = False
            context_bits, context_signed = self.get_input_operand_context(idx, back_end)
            # Operators of the same precedence are evaluated from left to right, so on the right side they need parentheses: a - (b - c)
            outer_precedence = op_precedence if idx == 0 else op_precedence - 1
            input_expression, _ = self.get_adjusted_operand_expression(input, back_end, target_namespace, outer_precedence, context_bits, context_signed)
            ret_val += input_expression
        return ret_val, op_precedence
    def get_input_operand_context(self, idx: int, back_end: 'BackEnd') -> Tuple[Optional[int], bool]:
        return self.get_operand_context(back_end)
    def sim_op(cls, input_0: Port, input_1: Any) -> Any:
        raise NotImplementedError
    def simulate(self) -> TSimEvent:
        inputs = tuple(self.get_inputs().values())
        while True:
            yield inputs
            self.output_port <<= self.sim_op(self.input_port_0, self.input_port_1)
    def get_back_end_width(self, back_end: 'BackEnd') -> int:
        raise NotImplementedError()

class sub_gate(BinaryGate):
    def sim_op(cls, input_0: Port, input_1: Any) -> Any:
        input_0 = _sim_value(input_0)
        input_1 = _sim_value(input_1)
        if input_0 is None or input_1 is None:
            return None
        return input_0 - input_1
    def get_sim_expressions(self, value_of: Callable) -> Dict['Junction', str]:
        return {self.output_port: f"{value_of(self.input_port_0)} - {value_of(self.input_port_1)}"}
    def generate_op(self, back_end: 'BackEnd') -> Tuple[str, int]:
        assert back_end.language == "SystemVerilog"
        return "-", back_end.get_operator_precedence("-", back_end.BINARY)
    def get_operation_str(self) -> str:
        return "SUB"
    def get_back_end_width(self, back_end: 'BackEnd') -> int:
        return self.get_widest_operand_bits(back_end)

class lshift_gate(BinaryGate):
    def sim_op(cls, input_0: Port, input_1: Any) -> Any:
        input_0 = _sim_value(input_0)
        input_1 = _sim_value(input_1)
        if input_0 is None or input_1 is None:
            return None
        return input_0 << input_1
    def get_sim_expressions(self, value_of: Callable) -> Dict['Junction', str]:
        return {self.output_port: f"{value_of(self.input_port_0)} << {value_of(self.input_port_1)}"}
    def generate_op(self, back_end: 'BackEnd') -> Tuple[str, int]:
        assert back_end.language == "SystemVerilog"
        if self.input_port_0.signed:
            return "<<<", back_end.get_operator_precedence("<<<", back_end.BINARY)
        else:
            return "<<", back_end.get_operator_precedence("<<", back_end.BINARY)
    def get_operation_str(self) -> str:
        return "SHL"
    def get_input_operand_context(self, idx: int, back_end: 'BackEnd') -> Tuple[Optional[int], bool]:
        assert back_end.language == "SystemVerilog"
        # Only the shifted operand is sized by the context (and keeps its own signedness); the shift amount is self-determined
        if idx == 0:
            return max(self.output_port.get_num_bits(), self.input_port_0.get_num_bits()), False
        return None, False
    def is_back_end_signed(self, back_end: 'BackEnd') -> bool:
        assert back_end.language == "SystemVerilog"
        return _is_signed(self.input_port_0)
    def get_operand_precision(self) -> Optional[int]:
        return None
    def get_back_end_width(self, back_end: 'BackEnd') -> int:
        assert back_end.language == "SystemVerilog"
        return self.input_port_0.get_num_bits()

class rshift_gate(BinaryGate):
    def sim_op(cls, input_0: Port, input_1: Any) -> Any:
        input_0 = _sim_value(input_0)
        input_1 = _sim_value(input_1)
        if input_0 is None or input_1 is None:
            return None
        return input_0 >> input_1
    def get_sim_expressions(self, value_of: Callable) -> Dict['Junction', str]:
        return {self.output_port: f"{value_of(self.input_port_0)} >> {value_of(self.input_port_1)}"}
    def generate_op(self, back_end: 'BackEnd') -> Tuple[str, int]:
        assert back_end.language == "SystemVerilog"
        if self.input_port_0.signed:
            return ">>>", back_end.get_operator_precedence(">>>", back_end.BINARY)
        else:
            return ">>", back_end.get_operator_precedence(">>", back_end.BINARY)
    def generate_inline_expression(self, back_end: 'BackEnd', target_namespace: Module) -> Tuple[str, int]:
        ret_val, op_precedence = super().generate_inline_expression(back_end, target_namespace)
        if self.input_port_0.signed:
            ret_val = f"$signed({ret_val})"
            op_precedence = 0
        return ret_val, op_precedence
    def get_operation_str(self) -> str:
        return "SHR"
    def get_input_operand_context(self, idx: int, back_end: 'BackEnd') -> Tuple[Optional[int], bool]:
        assert back_end.language == "SystemVerilog"
        # Only the shifted operand is sized by the context (and keeps its own signedness); the shift amount is self-determined
        if idx == 0:
            return max(self.output_port.get_num_bits(), self.input_port_0.get_num_bits()), False
        return None, False
    def is_back_end_signed(self, back_end: 'BackEnd') -> bool:
        assert back_end.language == "SystemVerilog"
        return _is_signed(self.input_port_0)
    def get_operand_precision(self) -> Optional[int]:
        return None
    def get_back_end_width(self, back_end: 'BackEnd') -> int:
        assert back_end.language == "SystemVerilog"
        return self.input_port_0.get_num_bits()


class ComparisonGate(BinaryGate):
    def construct(self):
        super().construct()
        from .number import logic
        self.output_port.set_net_type(logic)
    def generate_output_type(self) -> Optional['NumberMeta']:
        if any(input.is_composite() for input in self.get_inputs().values()):
            self.check_composite_types()
        return None
    def check_composite_types(self) -> None:
        """
        Raises an exception if the inputs can't be compared. Only called if at least one of them is a composite.
        """
        raise SyntaxErrorException("Structs and Arrays can only be compared with '==' and '!='. Compare their members, or convert them to numbers first")
    def get_operand_precision(self) -> Optional[int]:
        return max(input.precision for input in self.get_inputs().values())
    def get_back_end_width(self, back_end: 'BackEnd') -> int:
        assert back_end.language == "SystemVerilog"
        return 1
    def is_back_end_signed(self, back_end: 'BackEnd') -> bool:
        assert back_end.language == "SystemVerilog"
        return False
    def has_exact_width(self, output_port: 'Junction', back_end: 'BackEnd', target_namespace: Module) -> bool:
        return True

class lt_gate(ComparisonGate):
    def sim_op(cls, input_0: Port, input_1: Any) -> Any:
        input_0 = _sim_value(input_0)
        input_1 = _sim_value(input_1)
        if input_0 is None or input_1 is None:
            return None
        return Number.NetValue.lt(input_0, input_1)
    def get_sim_expressions(self, value_of: Callable) -> Dict['Junction', str]:
        return {self.output_port: f"1 if {value_of(self.input_port_0)} < {value_of(self.input_port_1)} else 0"}
    def generate_op(self, back_end: 'BackEnd') -> Tuple[str, int]:
        assert back_end.language == "SystemVerilog"
        return "<", back_end.get_operator_precedence("<", back_end.BINARY)

class le_gate(ComparisonGate):
    def sim_op(cls, input_0: Port, input_1: Any) -> Any:
        input_0 = _sim_value(input_0)
        input_1 = _sim_value(input_1)
        if input_0 is None or input_1 is None:
            return None
        return Number.NetValue.le(input_0, input_1)
    def get_sim_expressions(self, value_of: Callable) -> Dict['Junction', str]:
        return {self.output_port: f"1 if {value_of(self.input_port_0)} <= {value_of(self.input_port_1)} else 0"}
    def generate_op(self, back_end: 'BackEnd') -> Tuple[str, int]:
        assert back_end.language == "SystemVerilog"
        return "<=", back_end.get_operator_precedence("<=", back_end.BINARY)

class EqualityGate(ComparisonGate):
    """
    Compares numbers, or two composites of the same type: those are equal if all of their members are.
    """
    operator = None
    combine_operator = None # Combines the results for the members of composites

    def check_composite_types(self) -> None:
        from .composite import has_reversed_members
        first_type, second_type = (input.get_net_type() for input in self.get_inputs().values())
        if first_type is not second_type:
            raise SyntaxErrorException(f"Structs and Arrays can only be compared to ones of the same type. These are {first_type.get_type_name()} and {second_type.get_type_name()}")
        if has_reversed_members(first_type):
            raise SyntaxErrorException(f"{first_type.get_type_name()} can't be compared: it has reversed members, which go in the other direction")
    def _get_member_pairs(self) -> Iterable[Tuple['Junction', 'Junction']]:
        return tuple(zip(self.input_port_0.get_leaf_member_junctions(), self.input_port_1.get_leaf_member_junctions()))
    def compare_values(self, value_0: Any, value_1: Any) -> Any:
        raise NotImplementedError
    def compare_composite_values(self, value_0: 'CompositeSimValue', value_1: 'CompositeSimValue') -> Any:
        raise NotImplementedError
    def sim_op(self, input_0: Port, input_1: Any) -> Any:
        if self.input_port_0.is_composite():
            return self.compare_composite_values(input_0.sim_value, input_1.sim_value)
        input_0 = _sim_value(input_0)
        input_1 = _sim_value(input_1)
        if input_0 is None or input_1 is None:
            return None
        return self.compare_values(input_0, input_1)
    def get_unknown_sim_value(self, output: 'Junction') -> Any:
        # Composites are different if any of their members are, even if others are unknown
        return self.sim_op(self.input_port_0, self.input_port_1)
    def get_sim_expressions(self, value_of: Callable) -> Dict['Junction', str]:
        pairs = self._get_member_pairs() if self.input_port_0.is_composite() else ((self.input_port_0, self.input_port_1), )
        combine_operator = {"&&": " and ", "||": " or "}[self.combine_operator]
        condition = combine_operator.join(f"{value_of(first)} {self.operator} {value_of(second)}" for first, second in pairs)
        return {self.output_port: f"1 if {condition} else 0"}
    def generate_op(self, back_end: 'BackEnd') -> Tuple[str, int]:
        assert back_end.language == "SystemVerilog"
        return self.operator, back_end.get_operator_precedence(self.operator, back_end.BINARY)
    def generate_inline_expression(self, back_end: 'BackEnd', target_namespace: Module) -> Tuple[str, int]:
        if not self.input_port_0.is_composite():
            return super().generate_inline_expression(back_end, target_namespace)
        op, precedence = self.generate_op(back_end)
        def get_operand(member: 'Junction', outer_precedence: int) -> str:
            return get_operand_expression(member, back_end, target_namespace, None, outer_precedence, member.get_num_bits(), _is_signed(member))[0]
        comparisons = tuple(f"{get_operand(first, precedence)} {op} {get_operand(second, precedence - 1)}" for first, second in self._get_member_pairs())
        if len(comparisons) == 1:
            return comparisons[0], precedence
        return f" {self.combine_operator} ".join(comparisons), back_end.get_operator_precedence(self.combine_operator, back_end.BINARY)

class eq_gate(EqualityGate):
    operator = "=="
    combine_operator = "&&"
    def compare_values(self, value_0: Any, value_1: Any) -> Any:
        return Number.NetValue.eq(value_0, value_1)
    def compare_composite_values(self, value_0: Any, value_1: Any) -> Any:
        return value_0 == value_1

class ne_gate(EqualityGate):
    operator = "!="
    combine_operator = "||"
    def compare_values(self, value_0: Any, value_1: Any) -> Any:
        return Number.NetValue.ne(value_0, value_1)
    def compare_composite_values(self, value_0: Any, value_1: Any) -> Any:
        return value_0 != value_1

class gt_gate(ComparisonGate):
    def sim_op(cls, input_0: Port, input_1: Any) -> Any:
        input_0 = _sim_value(input_0)
        input_1 = _sim_value(input_1)
        if input_0 is None or input_1 is None:
            return None
        return Number.NetValue.gt(input_0, input_1)
    def get_sim_expressions(self, value_of: Callable) -> Dict['Junction', str]:
        return {self.output_port: f"1 if {value_of(self.input_port_0)} > {value_of(self.input_port_1)} else 0"}
    def generate_op(self, back_end: 'BackEnd') -> Tuple[str, int]:
        assert back_end.language == "SystemVerilog"
        return ">", back_end.get_operator_precedence(">", back_end.BINARY)

class ge_gate(ComparisonGate):
    def sim_op(cls, input_0: Port, input_1: Any) -> Any:
        input_0 = _sim_value(input_0)
        input_1 = _sim_value(input_1)
        if input_0 is None or input_1 is None:
            return None
        return Number.NetValue.ge(input_0, input_1)
    def get_sim_expressions(self, value_of: Callable) -> Dict['Junction', str]:
        return {self.output_port: f"1 if {value_of(self.input_port_0)} >= {value_of(self.input_port_1)} else 0"}
    def generate_op(self, back_end: 'BackEnd') -> Tuple[str, int]:
        assert back_end.language == "SystemVerilog"
        return ">=", back_end.get_operator_precedence(">=", back_end.BINARY)

