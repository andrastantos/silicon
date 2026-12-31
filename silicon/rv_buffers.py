from typing import Any, Dict, Optional, Tuple
from enum import Enum
from .module import Module, GenericModule
from .rv_interface import ReadyValid
from .port import Input, Output, Wire, Junction
from .auto_input import ClkPort, RstPort, RstValPort
from .primitives import Select, Reg, SelectOne
from .exceptions import SyntaxErrorException
from .number import Number, Unsigned, logic
from .utils import is_power_of_two
from .memory import MemoryPortConfig, MemoryConfig, Memory
from .fsm import FSM
from .cdc import CdcCounter, CdcReg
from .net_type import NetType

class ForwardBufLogic(Module):
    clock_port = ClkPort()
    reset_port = RstPort()

    input_valid = Input(logic)
    input_ready = Output(logic)
    output_valid = Output(logic)
    output_ready = Input(logic)

    out_reg_en = Output(logic)

    clear = Input(logic, default_value=0)

    def body(self):
        in_ready = self.input_ready
        in_valid = self.input_valid

        out_ready = Wire(logic)
        buf_valid = Wire(logic)

        self.out_reg_en <<= in_valid & in_ready
        buf_valid <<= Reg(Select(self.clear, Select(in_valid & in_ready, Select(out_ready & buf_valid, buf_valid, 0), 1), 0))

        self.output_valid <<= buf_valid
        out_ready <<= self.output_ready
        in_ready <<= ~buf_valid | out_ready

        # Clean up the namespace
        del(out_ready)
        del(in_valid)
        del(in_ready)

class ForwardBuf(Module):
    input_port = Input()
    output_port = Output()
    clock_port = ClkPort()
    reset_port = RstPort()
    out_reg_en = Output(keyword_only = True)

    clear = Input(logic, default_value=0)

    '''
    This old implementation generates better RTL at the moment.
    This will continue to be the case until full module inlining starts working...

    def body(self):
        in_ready = self.input_port.ready
        in_valid = self.input_port.valid

        self.output_port.set_net_type(self.input_port.get_net_type())

        data = self.input_port.get_data_members()

        out_ready = Wire(logic)
        buf_valid = Wire(logic)
        buf_data = Wire(data.get_net_type()) # At this point we have to create a typed wire. TODO: can we make it so that we don't?

        buf_data <<= Reg(Select(in_valid & in_ready, buf_data, data))
        buf_valid <<= Reg(Select(in_valid & in_ready, Select(out_ready & buf_valid, buf_valid, 0), 1))

        self.output_port.set_data_members(buf_data)

        self.output_port.valid <<= buf_valid
        out_ready <<= self.output_port.ready
        in_ready <<= ~buf_valid | out_ready

        # Clean up the namespace
        del(out_ready)
        del(in_valid)
        del(data)
    '''
    def body(self):
        self.output_port.set_net_type(self.input_port.get_net_type())

        fsm = ForwardBufLogic()
        self.input_port.ready <<= fsm.input_ready
        fsm.input_valid <<= self.input_port.valid
        fsm.output_ready <<= self.output_port.ready
        self.output_port.valid <<= fsm.output_valid
        fsm.clear <<= self.clear
        self.out_reg_en <<= fsm.out_reg_en

        data = self.input_port.get_data_members()

        buf_data = Wire(data.get_net_type()) # At this point we have to create a typed wire. TODO: can we make it so that we don't?

        buf_data <<= Reg(data, clock_en=self.out_reg_en)

        self.output_port.set_data_members(buf_data)

        # Clean up the namespace
        del(data)



class ReverseBuf(Module):
    """
    Cuts the combinational path of 'ready' between the output and the input. (ForwardBuf does the same for 'valid' and the data.)

    Items go through in the same cycle. If the output isn't ready, a single item gets stored.
    """
    input_port = Input()
    output_port = Output()
    clock_port = ClkPort()
    reset_port = RstPort()

    clear = Input(logic, default_value=0)

    def body(self):
        buf_valid = Wire(logic)
        buf_load = Wire(logic)

        in_ready = self.input_port.ready
        in_valid = self.input_port.valid
        data = self.input_port.get_data_members()

        self.output_port.set_net_type(self.input_port.get_net_type())

        buf_data = Wire(data.get_net_type()) # At this point we have to create a typed wire. TODO: can we make it so that we don't?
        buf_data <<= Reg(Select(buf_load, buf_data, data))

        out_ready = self.output_port.ready
        # The input can always send as long as the buffer is free. It must not wait for out_ready: the output is allowed to wait for
        # 'valid', so neither of them would ever start.
        in_ready <<= ~buf_valid

        buf_load <<= in_valid & in_ready & ~out_ready

        buf_valid <<= Reg(Select(self.clear, Select(out_ready, Select(buf_load, buf_valid, 1), 0), 0))

        # An item that can't leave right away goes to the buffer, and the output shows it from there. Its valid and data don't depend
        # on out_ready, as the ready/valid contract demands.
        self.output_port.valid <<= buf_valid | in_valid

        out_data = Wire(data.get_net_type())
        out_data <<= Select(buf_valid, data, buf_data)
        self.output_port.set_data_members(out_data)

        # Clean up the namespace
        del(out_data)
        del(data)
        del(out_ready)
        del(in_valid)


class FifoFlagLogic(Enum):
    counter = 0
    ptr_diff = 1

def _construct_fifo(fifo: GenericModule, depth: int, almost_full: Optional[int], almost_empty: Optional[int], flag_logic: FifoFlagLogic) -> None:
    """
    Common implementation of construct() for all kinds of FIFOs. Creates the optional output ports.
    """
    try:
        fifo.depth = int(depth)
    except TypeError:
        raise SyntaxErrorException("Fifo depth must be an integer")
    if fifo.depth < 0:
        raise SyntaxErrorException(f"Fifo depth can't be negative. It is {fifo.depth}")
    if not isinstance(flag_logic, FifoFlagLogic):
        raise SyntaxErrorException(f"Fifo flag_logic must be a FifoFlagLogic, not {flag_logic}")
    for name, threshold in (("almost_full", almost_full), ("almost_empty", almost_empty)):
        if threshold is None:
            continue
        if type(threshold) is not int:
            raise SyntaxErrorException(f"Fifo {name} must be an integer")
        if fifo.depth < 2:
            raise SyntaxErrorException(f"Fifo {name} is only supported if the depth is at least 2")
        if threshold < 0 or threshold >= fifo.depth:
            raise SyntaxErrorException(f"Fifo {name} must be between 0 and {fifo.depth - 1} for a depth of {fifo.depth}. It is {threshold}")
        setattr(fifo, name, Output(logic))
    fifo.almost_full_threshold = almost_full
    fifo.almost_empty_threshold = almost_empty
    fifo.flag_logic = flag_logic

class Fifo(GenericModule):
    """
    A FIFO for 'depth' items.

    There are two optional outputs, which only exist if their threshold is specified:
    - almost_full is 1 if there are at most that many free slots left. If the source of the FIFO needs N cycles to stop, use N.
    - almost_empty is 1 if there are at most that many items in the FIFO.
    Both are registered and up to date in every cycle, just as 'ready' of the input and 'valid' of the output.

    'flag_logic' selects how these two are implemented. It makes no difference in their behavior.
    - FifoFlagLogic.counter counts the items, and only looks for the changes at the thresholds. It hardly affects the speed.
    - FifoFlagLogic.ptr_diff subtracts the next addresses and compares the result. It needs fewer registers, but it's slower for large
      FIFOs. It's only smaller if the depth is a power of two: otherwise the difference has to be corrected for wrapped addresses.
    """
    input_port = Input()
    output_port = Output()
    clock_port = ClkPort()
    reset_port = RstPort()
    clear = Input(logic, default_value = 0)

    def construct(self, depth: int, *, almost_full: Optional[int] = None, almost_empty: Optional[int] = None, flag_logic: FifoFlagLogic = FifoFlagLogic.counter):
        _construct_fifo(self, depth, almost_full, almost_empty, flag_logic)

    def body(self):
        if self.depth == 0:
            self.output_port <<= self.input_port
        elif self.depth == 1:
            forward_buf = ForwardBuf()
            forward_buf.input_port <<= self.input_port
            forward_buf.clear <<= self.clear
            self.output_port <<= forward_buf.output_port
        else:
            full = Wire(logic)
            empty = Wire(logic)
            next_full = Wire(logic)
            next_empty = Wire(logic)

            self.output_port.set_net_type(self.input_port.get_net_type())

            input_data = self.input_port.get_data_members()

            self.input_port.ready <<= ~full
            self.output_port.valid <<= ~empty

            addr_type = Number(min_val=0, max_val=self.depth-1)
            data_type = input_data.get_net_type()

            output_data = Wire(data_type)

            push_addr = Wire(addr_type)
            next_push_addr = Wire(addr_type)
            pop_addr = Wire(addr_type)
            next_pop_addr = Wire(addr_type)

            push = ~full & self.input_port.valid
            pop = ~empty & self.output_port.ready

            looped = Wire(logic)
            next_looped = Wire(logic)

            push_will_wrap = push_addr == self.depth-1
            pop_will_wrap = pop_addr == self.depth-1
            next_push_addr <<= Select(push, push_addr, addr_type(Select(push_will_wrap, push_addr+1, 0)))
            incremented_pop_addr = addr_type(Select(pop_will_wrap, pop_addr+1, 0))
            next_pop_addr <<= Select(pop, pop_addr, incremented_pop_addr)

            next_looped <<= SelectOne(
                (push != 1) & (pop != 1), looped,
                (push == 1) & (pop != 1), Select(push_will_wrap, looped, 1),
                (push != 1) & (pop == 1), Select(pop_will_wrap, looped, 0),
                (push == 1) & (pop == 1), SelectOne(
                    (push_will_wrap != 1) & (pop_will_wrap != 1), looped,
                    (push_will_wrap == 1) & (pop_will_wrap != 1), 1,
                    (push_will_wrap != 1) & (pop_will_wrap == 1), 0,
                    (push_will_wrap == 1) & (pop_will_wrap == 1), looped
                ),
            )

            next_empty_or_full = next_push_addr == next_pop_addr
            next_empty <<= Select(next_empty_or_full, 0, ~next_looped)
            next_full <<= Select(next_empty_or_full, 0, next_looped)

            push_addr <<= Reg(Select(self.clear, next_push_addr, 0))
            pop_addr <<= Reg(Select(self.clear, next_pop_addr, 0))
            empty <<= Reg(Select(self.clear, next_empty, 1), reset_value_port = 1)
            full <<= Reg(Select(self.clear, next_full, 0))
            looped <<= Reg(Select(self.clear, next_looped, 0))

            if self.almost_full_threshold is not None or self.almost_empty_threshold is not None:
                if self.flag_logic == FifoFlagLogic.counter:
                    self._create_flags_from_counter(push, pop)
                else:
                    self._create_flags_from_ptr_diff(next_push_addr, next_pop_addr, next_looped, next_full)

            # Buffer memory
            mem_config = MemoryConfig((
                MemoryPortConfig(addr_type, data_type, registered_input=False, registered_output=True),
                MemoryPortConfig(addr_type, data_type, registered_input=False, registered_output=True)
            ))
            buffer_mem = Memory(mem_config)

            buffer_mem.port1_data_in <<= input_data
            buffer_mem.port1_addr <<= push_addr
            buffer_mem.port1_write_en <<= push
            # Since RAM has read-old-value semantics for the case where read and write address matches,
            # we need a bypass pass to get rid of the extra cycle of latency.
            # TODO: Can we do better? We could probably change the logic to take the extra cycle into account.
            #       This way output_data is not registered.
            reg_in_data = Reg(input_data)
            out_data_selector = (push_addr == incremented_pop_addr) & Reg(push)
            output_data <<= Select(
                out_data_selector,
                buffer_mem.port2_data_out,
                reg_in_data
            )
            buffer_mem.port2_addr <<= next_pop_addr
            self.output_port.set_data_members(output_data)

    def _create_flags_from_counter(self, push: Junction, pop: Junction) -> None:
        """
        The count changes by one at most, so the flags can only change if it's right next to the threshold. This way there's no
        need to calculate the next count first and then compare that.
        """
        count_bits = self.depth.bit_length()
        count = Wire(Unsigned(count_bits))
        no_change = push == pop
        next_count = Select(no_change, Select(push, (count - 1)[count_bits-1:0], (count + 1)[count_bits-1:0]), count)
        count <<= Reg(Select(self.clear, next_count, 0))

        if self.almost_full_threshold is not None:
            limit = self.depth - self.almost_full_threshold # The lowest count where almost_full is set
            almost_full = Wire(logic)
            next_almost_full = Select(no_change, Select(push, almost_full & (count != limit), almost_full | (count == limit - 1)), almost_full)
            almost_full <<= Reg(Select(self.clear, next_almost_full, 0))
            self.almost_full <<= almost_full
        if self.almost_empty_threshold is not None:
            limit = self.almost_empty_threshold # The highest count where almost_empty is set
            almost_empty = Wire(logic)
            next_almost_empty = Select(no_change, Select(push, almost_empty | (count == limit + 1), almost_empty & (count != limit)), almost_empty)
            almost_empty <<= Reg(Select(self.clear, next_almost_empty, 1), reset_value_port = 1)
            self.almost_empty <<= almost_empty

    def _create_flags_from_ptr_diff(self, next_push_addr: Junction, next_pop_addr: Junction, next_looped: Junction, next_full: Junction) -> None:
        if is_power_of_two(self.depth):
            # The difference is right even if the addresses wrapped around, except for a full FIFO, where it's 0.
            next_count = (next_push_addr - next_pop_addr)[(self.depth-1).bit_length()-1:0]
            next_almost_full = lambda limit: next_full | (next_count >= limit)
            next_almost_empty = lambda limit: ~next_full & (next_count <= limit)
        else:
            next_count = Select(next_looped, next_push_addr - next_pop_addr, next_push_addr + self.depth - next_pop_addr)
            next_almost_full = lambda limit: next_count >= limit
            next_almost_empty = lambda limit: next_count <= limit
        if self.almost_full_threshold is not None:
            self.almost_full <<= Reg(Select(self.clear, next_almost_full(self.depth - self.almost_full_threshold), 0))
        if self.almost_empty_threshold is not None:
            self.almost_empty <<= Reg(Select(self.clear, next_almost_empty(self.almost_empty_threshold), 1), reset_value_port = 1)

class ZeroDelayFifo(GenericModule):
    """
    A FIFO where items arriving while it's empty are on the output in the same cycle.

    It has the same options as Fifo. An item that's taken in the cycle it arrives in never gets stored, so it doesn't count for
    almost_full and almost_empty.
    """
    input_port = Input()
    output_port = Output()
    clock_port = ClkPort()
    reset_port = RstPort()

    clear = Input(logic, default_value=0)

    def construct(self, depth: int, *, almost_full: Optional[int] = None, almost_empty: Optional[int] = None, flag_logic: FifoFlagLogic = FifoFlagLogic.counter):
        _construct_fifo(self, depth, almost_full, almost_empty, flag_logic)

    def body(self):
        if self.depth == 0:
            self.output_port <<= self.input_port
            return

        data = self.input_port.get_data_members()

        fifo = Fifo(self.depth, almost_full=self.almost_full_threshold, almost_empty=self.almost_empty_threshold, flag_logic=self.flag_logic)

        fifo_input = Wire(self.input_port.get_net_type())
        fifo_output = Wire(self.input_port.get_net_type())
        self.output_port.set_net_type(self.input_port.get_net_type())


        fifo_input.set_data_members(data)
        fifo_empty = ~fifo_output.valid

        # An item arriving while the FIFO is empty is on the output in the same cycle, whatever the
        # output's ready: valid and data don't depend on ready. Only where the item goes does: if it
        # isn't taken (bypass), it's pushed into the FIFO, whose output shows it from the next cycle,
        # so the output holds the same item until it's taken.
        show_input = fifo_empty & self.input_port.valid & ~self.clear
        bypass = show_input & self.output_port.ready
        self.input_port.ready <<= fifo_input.ready
        fifo_input.valid <<= ~bypass & self.input_port.valid
        self.output_port.valid <<= (show_input | fifo_output.valid)
        fifo_output.ready <<= self.output_port.ready

        out_data = Wire(data.get_net_type())
        out_data <<= Select(fifo_empty, fifo_output.get_data_members(), data)
        self.output_port.set_data_members(out_data)

        fifo.input_port <<= fifo_input
        fifo_output <<= fifo.output_port

        fifo.clear <<= self.clear

        if self.almost_full_threshold is not None:
            self.almost_full <<= fifo.almost_full
        if self.almost_empty_threshold is not None:
            self.almost_empty <<= fifo.almost_empty

class CdcFifo(GenericModule):
    """
    A FIFO with its input and output in different clock domains.

    Each side learns about the other one with a delay. This is always safe: the input can see the FIFO fuller, the output can see it
    emptier than it really is.
    - An item gets to the output 'sync_stages' + 1 output clock edges after the input clock edge that stored it, or one more.
    - 'depth' must be a power of two. A slot takes a few cycles of both clocks to become available again, so small FIFOs can't transfer
      an item in every cycle. With similar clocks, that needs a depth of at least 2 * 'sync_stages' + 4.

    There are two optional outputs, which only exist if their threshold is specified. Both are registered:
    - almost_full (in the domain of the input) is 1 if there are at most that many free slots left.
    - almost_empty (in the domain of the output) is 1 if there are at most that many items in the FIFO.
    Because of the delay, both can stay 1 for a few cycles too long, but they are never 0 when they should be 1.

    'clear' is optional, and belongs to the domain of the output. No item that got into the FIFO before it comes out afterwards. As with
    Fifo, 'valid' is 0 from the next cycle on, but the input side only learns about it later:
    - Items that arrive in the first few cycles after 'clear' are dropped as well.
    - Then, the 'ready' of the input is 0 for a few cycles, while both sides start over. How long this takes doesn't depend on the depth.
    - almost_full and almost_empty are 1 during that time.
    'clear' can be active at any time and for any number of cycles, even if the last one is still in progress.

    Both sides have to be in reset at the same time, for at least two cycles of both clocks. The order they leave it doesn't matter.

    Both clocks and both resets have to be connected. None of them has a default, as connecting both sides to the same clock by accident
    would be hard to notice.

    Timing constraints have to make sure that the bits of the counts (from 'input_gray' to 'stage_1' in push_counter and pop_counter) arrive
    within a cycle of their source clock.
    """
    input_port = Input()
    output_port = Output()
    input_clock_port = ClkPort(auto_port_names=("input_clk", "input_clk_port", "input_clock", "input_clock_port"))
    input_reset_port = RstPort(auto_port_names=("input_rst", "input_rst_port", "input_reset", "input_reset_port"), optional=False)
    output_clock_port = ClkPort(auto_port_names=("output_clk", "output_clk_port", "output_clock", "output_clock_port"))
    output_reset_port = RstPort(auto_port_names=("output_rst", "output_rst_port", "output_reset", "output_reset_port"), optional=False)
    clear = Input(logic, can_be_deleted=True)

    def construct(self, depth: int, *, almost_full: Optional[int] = None, almost_empty: Optional[int] = None, sync_stages: int = 2):
        # The other side can move by several items at once, so counting the changes for the flags wouldn't work
        _construct_fifo(self, depth, almost_full, almost_empty, FifoFlagLogic.ptr_diff)
        if self.depth < 2 or not is_power_of_two(self.depth):
            raise SyntaxErrorException(f"CdcFifo depth must be a power of two and at least 2. It is {depth}")
        self.sync_stages = sync_stages # Gets checked by CdcReg

    def body(self):
        input_ports = {"clock_port": self.input_clock_port, "reset_port": self.input_reset_port}
        output_ports = {"clock_port": self.output_clock_port, "reset_port": self.output_reset_port}

        self.output_port.set_net_type(self.input_port.get_net_type())
        input_data = self.input_port.get_data_members()
        data_type = input_data.get_net_type()

        full = Wire(logic)
        empty = Wire(logic)
        self.input_port.ready <<= ~full
        self.output_port.valid <<= ~empty
        push = ~full & self.input_port.valid
        pop = ~empty & self.output_port.ready

        # The counts have one more bit than the address, to tell a full FIFO from an empty one
        addr_bits = (self.depth - 1).bit_length()
        self.push_counter = CdcCounter(addr_bits + 1, stages=self.sync_stages)
        self.push_counter.increment <<= push
        self.push_counter.input_clock_port <<= self.input_clock_port
        self.push_counter.output_clock_port <<= self.output_clock_port
        self.push_counter.output_reset_port <<= self.output_reset_port
        self.pop_counter = CdcCounter(addr_bits + 1, stages=self.sync_stages)
        self.pop_counter.increment <<= pop
        self.pop_counter.input_clock_port <<= self.output_clock_port
        self.pop_counter.output_clock_port <<= self.input_clock_port
        self.pop_counter.output_reset_port <<= self.input_reset_port

        next_push_count = self.push_counter.next_input_count
        next_pop_count = self.pop_counter.next_input_count
        pop_count_seen = self.pop_counter.output_count # In the input domain
        push_count_seen = self.push_counter.output_count # In the output domain

        next_full = next_push_count == (pop_count_seen ^ self.depth)
        next_empty = next_pop_count == push_count_seen
        if self.clear.has_driver():
            input_clearing, output_clearing = self._create_clear(input_ports, output_ports)
            next_full = next_full | input_clearing
            next_empty = next_empty | output_clearing
        else:
            input_clearing = output_clearing = None
            self.push_counter.input_reset_port <<= self.input_reset_port
            self.pop_counter.input_reset_port <<= self.output_reset_port

        full <<= Reg(next_full, **input_ports)
        empty <<= Reg(next_empty, reset_value_port=1, **output_ports)
        if self.almost_full_threshold is not None:
            next_input_items = (next_push_count - pop_count_seen)[addr_bits:0]
            next_almost_full = next_input_items >= self.depth - self.almost_full_threshold
            if input_clearing is not None:
                next_almost_full = next_almost_full | input_clearing
            self.almost_full <<= Reg(next_almost_full, **input_ports)
        if self.almost_empty_threshold is not None:
            next_output_items = (push_count_seen - next_pop_count)[addr_bits:0]
            next_almost_empty = next_output_items <= self.almost_empty_threshold
            if output_clearing is not None:
                next_almost_empty = next_almost_empty | output_clearing
            self.almost_empty <<= Reg(next_almost_empty, reset_value_port=1, **output_ports)

        # There's no need for a bypass: an item is in the memory long before the output side learns about it
        addr_type = Unsigned(addr_bits)
        buffer_mem = Memory(MemoryConfig((
            MemoryPortConfig(addr_type, data_type, registered_input=False, registered_output=True),
            MemoryPortConfig(addr_type, data_type, registered_input=False, registered_output=True)
        )))
        buffer_mem.port1_clk <<= self.input_clock_port
        buffer_mem.port1_data_in <<= input_data
        buffer_mem.port1_addr <<= self.push_counter.input_count[addr_bits-1:0]
        buffer_mem.port1_write_en <<= push
        buffer_mem.port2_clk <<= self.output_clock_port
        buffer_mem.port2_addr <<= next_pop_count[addr_bits-1:0]
        output_data = Wire(data_type)
        output_data <<= buffer_mem.port2_data_out
        self.output_port.set_data_members(output_data)

    def _create_clear(self, input_ports: Dict[str, Junction], output_ports: Dict[str, Junction]) -> Tuple[Junction, Junction]:
        """
        Resets both counters with a handshake. Resetting a counter changes several bits of its count at once, so the other side must not
        look at it until all of them have arrived:

        1. The output side stops and sends a request.
        2. The input side stops, resets push_counter and acknowledges the request.
        3. The output side resets pop_counter. It withdraws the request a cycle later, so that the count is there first.
        4. The input side starts again from an empty FIFO, and withdraws the acknowledge.
        5. The output side starts again. The count it gets has been changing by one at a time since step 4.

        Returns if the input and the output side has to be stopped in the next cycle.
        """
        clear_request = Wire(logic)
        clear_pending = Wire(logic)

        self.clear_request_sync = CdcReg(stages=self.sync_stages)
        self.clear_request_sync.input_port <<= clear_request
        self.clear_request_sync.clock_port <<= self.input_clock_port
        self.clear_request_sync.reset_port <<= self.input_reset_port
        request_seen = self.clear_request_sync.output_port
        clear_acknowledge = Reg(request_seen, **input_ports)
        self.push_counter.input_reset_port <<= self.input_reset_port | request_seen

        self.clear_acknowledge_sync = CdcReg(stages=self.sync_stages)
        self.clear_acknowledge_sync.input_port <<= clear_acknowledge
        self.clear_acknowledge_sync.clock_port <<= self.output_clock_port
        self.clear_acknowledge_sync.reset_port <<= self.output_reset_port
        acknowledge_seen = self.clear_acknowledge_sync.output_port
        self.pop_counter.input_reset_port <<= self.output_reset_port | acknowledge_seen
        pop_counter_cleared = Reg(acknowledge_seen, **output_ports)

        # While there's a request, the input side can't have started again, so another clear has nothing more to do. After that, it could
        # have new items already, so another clear has to wait for the end of this one and then start over.
        want_clear = self.clear | clear_pending
        idle = ~clear_request & ~acknowledge_seen
        clear_request <<= Reg(Select(clear_request, want_clear & idle, ~pop_counter_cleared), **output_ports)
        clear_pending <<= Reg(want_clear & ~clear_request & acknowledge_seen, **output_ports)

        return request_seen, want_clear | clear_request | acknowledge_seen

"""
TODO:

- DelayLine should have an implementation variant that uses a FiFo buffer - sort of line-buffer-style behavior
- These two delay-line implementations should be checked against one another for no difference in behavior
"""
class DelayLine(GenericModule):
    input_port = Input()
    output_port = Output()
    clock_port = ClkPort()
    reset_port = RstPort()

    def construct(self, depth:int):
        try:
            self.depth = int(depth)
        except TypeError:
            raise SyntaxErrorException("DelayLine depth must be an integer")
        if self.depth < 0:
            raise SyntaxErrorException(f"DelayLine depth can't be negative. It is {self.depth}")

    def body(self):
        intermediate = self.input_port
        for i in range(self.depth):
            intermediate = ForwardBuf(intermediate)
        self.output_port <<= intermediate


class Pacer(GenericModule):
    input_port = Input()
    output_port = Output()
    clock_port = ClkPort()
    reset_port = RstPort()

    def construct(self, wait_states:int):
        try:
            self.wait_states = int(wait_states)
        except TypeError:
            raise SyntaxErrorException("Number of wait states must be an integer")
        if self.wait_states < 1:
            raise SyntaxErrorException(f"Pacer lets one item through in every 'wait_states' cycles, so that must be at least 1. It is {self.wait_states}")

    def body(self):
        wait_cnt_type = Number(min_val=0, max_val=self.wait_states-1)

        wait_cnt = Wire(wait_cnt_type)
        next_wait_cnt = Wire(wait_cnt_type)


        self.output_port.set_net_type(self.input_port.get_net_type())

        input_data = self.input_port.get_data_members()

        wait_done = wait_cnt == self.wait_states-1

        self.input_port.ready <<= wait_done & self.output_port.ready
        self.output_port.valid <<= wait_done & self.input_port.valid

        transfer = self.input_port.valid & self.output_port.ready & wait_done

        next_wait_cnt <<= Select(transfer, wait_cnt_type(Select(wait_done, wait_cnt+1, self.wait_states-1)), 0)
        wait_cnt <<= Reg(next_wait_cnt)

        self.output_port.set_data_members(input_data)

class Stage(Module):
    input_port = Input()
    output_valid = Output(logic)
    output_ready = Input(logic)

    state = Output()
    next_state = Output()
    idle_state = Input()
    default_state = Input(default_value=None)

    clock_port = ClkPort()
    reset_port = RstPort()
    reset_value = RstValPort()

    advance = Output()
    stage_input = Output()
    stage_output = Input()

    def construct(self):
        self._transitions = []

    def add_transition(self, current_state: Any, condition: Junction, new_state: Any) -> None:
        self._transitions.append((current_state, condition, new_state))

    def body(self):
        self.fsm = FSM()

        reg_stage_out = Wire(self.input_port.get_net_type())
        reg_stage_out <<= ForwardBuf(self.input_port)

        # Hook up the FSM to pass-through ports
        self.fsm.default_state <<= self.default_state
        self.next_state <<= self.fsm.next_state
        self.state <<= self.fsm.state

        # Populate all the FSM state-transitions
        for (current_state, condition, new_state) in self._transitions:
            self.fsm.add_transition(current_state, condition, new_state)
        delattr(self, "_transitions") # This makes sure that any add_transition calls afterwords blow up

        going_to_idle = (self.fsm.next_state == self.idle_state)

        # The last step has to wait for the output: 'valid' must stay 1 until the transfer, and the next item starts from the idle state.
        advance = reg_stage_out.valid & (~going_to_idle | self.output_ready)
        self.fsm.clock_en <<= advance

        self.output_valid <<= going_to_idle & reg_stage_out.valid
        reg_stage_out.ready <<= going_to_idle & (self.output_ready | ~reg_stage_out.valid)

        self.advance <<= advance
        self.stage_input <<= reg_stage_out.get_data_members()
