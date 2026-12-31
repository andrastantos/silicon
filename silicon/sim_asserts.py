from .auto_input import ClkPort, RstPort
from .port import Input, EdgeType
from .module import GenericModule
from .exceptions import SimulationException
from .utils import EdgeTrigger

from inspect import getframeinfo, stack

def _fail(assertion: GenericModule, value, now: int) -> None:
    # X is either None or a NetValue that contains None
    unknown = " (the value is X)" if getattr(value, "value", value) is None else ""
    raise SimulationException(f"{assertion.message} at {now}{unknown}", assertion._impl)

class GenericAssertOnClk(GenericModule):
    clk = ClkPort()
    rst = RstPort()
    input_port = Input()

    def construct(self, edge: EdgeType, message: str):
        self.edge = edge
        self.message = message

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
                if not (value == 1): # Not the same as '!= 1': that's not true for X
                    _fail(self, value, now)

def AssertOnPosClk(assert_wire, message=None):
    if message is None:
        caller = getframeinfo(stack()[1][0])
        message = f"AssertOnPosClk failed at {caller.filename}:{caller.lineno}"

    return GenericAssertOnClk(EdgeType.Positive, message)(assert_wire)

def AssertOnNegClk(assert_wire, message=None):
    if message is None:
        caller = getframeinfo(stack()[1][0])
        message = f"AssertOnNegClk failed at {caller.filename}:{caller.lineno}"

    return GenericAssertOnClk(EdgeType.Negative, message)(assert_wire)

AssertOnClk = AssertOnPosClk

class GenericAssertAlways(GenericModule):
    input_port = Input()
    rst = RstPort()

    def construct(self, message: str):
        self.message = message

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
    if message is None:
        caller = getframeinfo(stack()[1][0])
        message = f"AssertAlways failed at {caller.filename}:{caller.lineno}"

    return GenericAssertAlways(message)(assert_wire)

