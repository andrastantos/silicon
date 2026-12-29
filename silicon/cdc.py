"""
Building blocks for clock-domain crossing (CDC)
"""
from .module import GenericModule
from .port import Input, Output, Wire
from .auto_input import ClkPort, RstPort, RstValPort
from .primitives import Reg, Select, concat
from .number import Unsigned, logic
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

    Synthesis tools can turn the registers into a shift register in a memory or a LUT, which is a bad synchronizer. Use the back-end for
    the tool (such as QuartusSystemVerilog) to prevent that: it adds the necessary attributes.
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
            value = Reg(value, **reg_ports).mark_synchronizer()
            setattr(self, f"stage_{idx + 1}", value)
        self.output_port <<= value

        # Clean up the namespace
        del(value)

class CdcCounter(GenericModule):
    """
    A counter with 'length' bits in the domain of 'input_clock_port', with its value available in the domain of 'output_clock_port' too.

    - increment and decrement change the count by one. Both are optional, but at least one has to be connected. There's no logic for the
      other one in that case. If both of them are active, the count doesn't change. It wraps around in both directions.
    - input_count is the count in the input domain, next_input_count is what it's going to be after the next clock edge.
    - output_count is the count in the output domain. It follows input_count 'stages' output clock edges later, or one more if it just
      missed the change. It can skip values, if the output clock is slower, but it's always a count that input_count really had.

    The count crosses in Gray code, where only a single bit changes at a time. That's true for the wrap as well.

    Both sides reset to 0, and have to be in reset at the same time: resetting only one of them would change several bits at once.

    The clocks have no default, as connecting both to the same one by accident would be hard to notice.
    """
    increment = Input(logic, can_be_deleted=True)
    decrement = Input(logic, can_be_deleted=True)
    input_count = Output()
    next_input_count = Output()
    output_count = Output()
    input_clock_port = ClkPort(auto_port_names=("input_clk", "input_clk_port", "input_clock", "input_clock_port"))
    input_reset_port = RstPort(auto_port_names=("input_rst", "input_rst_port", "input_reset", "input_reset_port"))
    output_clock_port = ClkPort(auto_port_names=("output_clk", "output_clk_port", "output_clock", "output_clock_port"))
    output_reset_port = RstPort(auto_port_names=("output_rst", "output_rst_port", "output_reset", "output_reset_port"))

    def construct(self, length: int, stages: int = 2):
        if type(length) is not int or length < 1:
            raise SyntaxErrorException(f"The length of CdcCounter must be a positive integer. It is {length}")
        self.length = length
        self.stages = stages # Gets checked by CdcReg

    def body(self):
        length = self.length
        input_ports = {"clock_port": self.input_clock_port}
        if self.input_reset_port.has_driver():
            input_ports["reset_port"] = self.input_reset_port

        count = Wire(Unsigned(length))
        can_increment, can_decrement = self.increment.has_driver(), self.decrement.has_driver()
        if can_increment and can_decrement:
            changed_count = Select(self.increment, (count - 1)[length-1:0], (count + 1)[length-1:0])
            next_count = Select(self.increment ^ self.decrement, count, changed_count)
        elif can_increment:
            next_count = Select(self.increment, count, (count + 1)[length-1:0])
        elif can_decrement:
            next_count = Select(self.decrement, count, (count - 1)[length-1:0])
        else:
            raise SyntaxErrorException("CdcCounter needs at least one of increment and decrement to be connected")
        count <<= Reg(next_count, **input_ports)
        self.input_count <<= count
        self.next_input_count <<= next_count

        # The Gray code must not have any glitches when it crosses, so it has to come directly from a register.
        self.input_gray = Reg(next_count ^ (next_count >> 1) if length > 1 else next_count, **input_ports)
        self.sync = CdcReg(stages=self.stages)
        self.sync.input_port <<= self.input_gray
        self.sync.clock_port <<= self.output_clock_port
        if self.output_reset_port.has_driver():
            self.sync.reset_port <<= self.output_reset_port
        output_gray = self.sync.output_port

        # Every bit is the XOR of all the Gray-coded bits from the highest one down to its own
        bits = [output_gray[length - 1]]
        for idx in range(length - 2, -1, -1):
            bits.append(bits[-1] ^ output_gray[idx])
        self.output_count <<= concat(*bits) if length > 1 else output_gray
