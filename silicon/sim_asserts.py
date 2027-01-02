from .auto_input import ClkPort, RstPort
from .port import Input, EdgeType
from .module import GenericModule, Module, InlineBlock, InlineStatement
from .number import logic
from .exceptions import SimulationException
from .utils import EdgeTrigger

from inspect import getframeinfo, stack
from pathlib import Path
from typing import Generator, Optional, Tuple

def _fail(assertion: GenericModule, value, now: int) -> None:
    # X is either None or a NetValue that contains None
    unknown = " (the value is X)" if getattr(value, "value", value) is None else ""
    raise SimulationException(f"{assertion.message} at {now}{unknown}", assertion._impl)

def _get_messages(name: str, message: Optional[str]) -> Tuple[str, str]:
    """
    Returns the message for the simulation and the one for the generated code. Called directly from the functions that create the assertions.

    The default is the location of the caller. The generated code only has the name of the file, because it shouldn't depend on where the
    source is on this computer.
    """
    if message is not None:
        return message, message
    caller = getframeinfo(stack()[2][0])
    return f"{name} failed at {caller.filename}:{caller.lineno}", f"{name} failed at {Path(caller.filename).name}:{caller.lineno}"

class GenericAssert(GenericModule):
    """
    Common implementation of all assertions
    """
    input_port = Input()
    rst = RstPort()

    def construct(self, message: str, rtl_message: Optional[str] = None):
        self.message = message
        self.rtl_message = message if rtl_message is None else rtl_message

    def get_inline_block(self, back_end: 'BackEnd', target_namespace: Module) -> Generator[InlineBlock, None, None]:
        yield InlineStatement((), self.generate_inline_statement(back_end, target_namespace) if back_end.support_asserts else "")

    def generate_inline_statement(self, back_end: 'BackEnd', target_namespace: Module) -> str:
        raise NotImplementedError

    def get_reset_expression(self, back_end: 'BackEnd', target_namespace: Module) -> Optional[str]:
        if not self.rst.has_driver():
            return None
        return self.rst.get_rhs_expression(back_end, target_namespace, None, back_end.get_operator_precedence("==="))[0]

    def get_condition(self, back_end: 'BackEnd', target_namespace: Module) -> str:
        if self.input_port.get_net_type() is logic:
            return self.input_port.get_rhs_expression(back_end, target_namespace)[0]
        # Verilog could evaluate a longer expression with fewer bits than it has here, but not if it has a name
        return f"{self.input_port.get_rhs_expression(back_end, target_namespace, allow_expression=False)[0]} != 1'b0"

class GenericAssertOnClk(GenericAssert):
    clk = ClkPort()

    def construct(self, edge: EdgeType, message: str, rtl_message: Optional[str] = None):
        super().construct(message, rtl_message)
        self.edge = edge

    def generate_inline_statement(self, back_end: 'BackEnd', target_namespace: Module) -> str:
        clk, _ = self.clk.get_rhs_expression(back_end, target_namespace, None, back_end.get_operator_precedence("()"))
        reset = self.get_reset_expression(back_end, target_namespace)
        return back_end.generate_clocked_assert(self.edge, clk, reset, self.get_condition(back_end, target_namespace), self.rtl_message)

    def simulate(self):
        has_reset = self.rst.has_driver()
        wait_for = (EdgeTrigger(self.clk, self.edge), )
        while True:
            now = yield wait_for
            # Nothing should be checked during reset, or before we know if we're in reset
            if has_reset and not (self.rst.sim_value == 0):
                continue
            if self.clk.get_sim_edge() == self.edge:
                value = self.input_port.sim_value
                if not value: # Also true for X
                    _fail(self, value, now)

def AssertOnPosClk(assert_wire, message=None):
    return GenericAssertOnClk(EdgeType.Positive, *_get_messages("AssertOnPosClk", message))(assert_wire)

def AssertOnNegClk(assert_wire, message=None):
    return GenericAssertOnClk(EdgeType.Negative, *_get_messages("AssertOnNegClk", message))(assert_wire)

AssertOnClk = AssertOnPosClk

class GenericAssertAlways(GenericAssert):
    def generate_inline_statement(self, back_end: 'BackEnd', target_namespace: Module) -> str:
        reset = self.get_reset_expression(back_end, target_namespace)
        return back_end.generate_combinational_assert(self._impl.get_name(), reset, self.get_condition(back_end, target_namespace), self.rtl_message)

    def is_combinational(self) -> bool:
        # Makes sure that we only run after all the logic that drives our inputs, so we don't see values that are not final yet
        return True

    def simulate(self):
        has_reset = self.rst.has_driver()
        # The input might already be wrong when reset ends, so check it then as well
        wait_for = (self.input_port, self.rst) if has_reset else (self.input_port, )
        while True:
            now = yield wait_for
            # Nothing should be checked during reset, or before we know if we're in reset
            if has_reset and not (self.rst.sim_value == 0):
                continue
            value = self.input_port.sim_value
            if not value: # Also true for X
                _fail(self, value, now)

def AssertAlways(assert_wire, message=None):
    return GenericAssertAlways(*_get_messages("AssertAlways", message))(assert_wire)
