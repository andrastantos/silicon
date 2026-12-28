from typing import Any
from .module import Module, GenericModule
from .rv_interface import ReadyValid
from .port import Input, Output, Wire, Junction
from .auto_input import ClkPort, RstPort, RstValPort
from .primitives import Select, Reg, SelectOne
from .exceptions import SyntaxErrorException
from .number import Number, logic
from .utils import increment
from .memory import MemoryPortConfig, MemoryConfig, Memory
from .fsm import FSM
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
        in_ready <<= Reg(out_ready)

        buf_load <<= in_valid & in_ready & ~out_ready

        buf_valid <<= Reg(Select(self.clear, Select(out_ready, Select(buf_load, buf_valid, 1), 0), 0))

        # Since in_ready is a registered copy of out_ready, the buffer can only hold data while in_ready is low:
        # it gets loaded in a cycle where out_ready is low, which de-asserts in_ready in the next cycle, and
        # stays loaded only for as long as out_ready stays low. So the output never needs to look at out_ready,
        # keeping the ready/valid contract: output valid and data don't depend on output ready.
        self.output_port.valid <<= buf_valid | (in_valid & in_ready)

        out_data = Wire(data.get_net_type())
        out_data <<= Select(buf_valid, data, buf_data)
        self.output_port.set_data_members(out_data)

        # Clean up the namespace
        del(out_data)
        del(data)
        del(out_ready)
        del(in_valid)


class Fifo(GenericModule):
    input_port = Input()
    output_port = Output()
    clock_port = ClkPort()
    reset_port = RstPort()
    clear = Input(logic, default_value = 0)

    def construct(self, depth:int):
        try:
            self.depth = int(depth)
        except TypeError:
            raise SyntaxErrorException("Fifo depth must be an integer")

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

class ZeroDelayFifo(GenericModule):
    input_port = Input()
    output_port = Output()
    clock_port = ClkPort()
    reset_port = RstPort()

    clear = Input(logic, default_value=0)

    def construct(self, depth:int):
        try:
            self.depth = int(depth)
        except TypeError:
            raise SyntaxErrorException("Fifo depth must be an integer")

    def body(self):
        data = self.input_port.get_data_members()

        fifo = Fifo(self.depth)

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

        advance = reg_stage_out.valid # (reg_stage_out.valid | (self.fsm.state != self.idle_state)

        # Hook up the FSM to pass-through ports
        self.fsm.default_state <<= self.default_state
        self.next_state <<= self.fsm.next_state
        self.state <<= self.fsm.state

        # Populate all the FSM state-transitions
        for (current_state, condition, new_state) in self._transitions:
            self.fsm.add_transition(current_state, condition, new_state)
        delattr(self, "_transitions") # This makes sure that any add_transition calls afterwords blow up

        self.fsm.clock_en <<= advance

        going_to_idle = (self.fsm.next_state == self.idle_state)

        self.output_valid <<= going_to_idle & reg_stage_out.valid
        reg_stage_out.ready <<= going_to_idle & (self.output_ready | ~reg_stage_out.valid)

        self.advance <<= advance
        self.stage_input <<= reg_stage_out.get_data_members()
