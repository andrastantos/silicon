"""
Building blocks for clock-domain crossing (CDC)
"""
from .module import GenericModule
from .port import Input, Output
from .auto_input import ClkPort, RstPort, RstValPort
from .primitives import Reg
from .exceptions import SyntaxErrorException

class CdcReg(GenericModule):
    """
    Brings a signal from another clock domain into the domain of 'clock_port', through a chain of 'stages' registers.

    The first register can become metastable if its input changes right at the clock edge. The rest of the chain gives it time to
    settle. The output follows the input 'stages' clock edges later, or one more if the first register just missed the change.

    What the source has to ensure:
    - The input must come directly from a register in its clock domain. Logic could create glitches, which might get captured.
    - Every value must be stable for more than a clock cycle of the destination, or it might get lost.
    - Only a single bit can change at a time. The bits of a wider signal don't arrive together, so anything with more than one bit has
      to be Gray-coded.

    Timing constraints can find the registers by their name: these are called stage_1, stage_2 and so on.
    """
    input_port = Input()
    output_port = Output()
    clock_port = ClkPort()
    reset_port = RstPort()
    reset_value_port = RstValPort()

    def construct(self, stages: int = 2):
        if type(stages) is not int or stages < 2:
            raise SyntaxErrorException(f"CdcReg needs at least 2 stages, as an integer. It is {stages}")
        self.stages = stages

    def body(self):
        reg_ports = {"reset_value_port": self.reset_value_port} if self.reset_value_port.has_driver() else {}
        value = self.input_port
        for idx in range(self.stages):
            value = Reg(value, **reg_ports)
            setattr(self, f"stage_{idx + 1}", value)
        self.output_port <<= value

        # Clean up the namespace
        del(value)
