import sys
from pathlib import Path

sys.path.append(str(Path(__file__).parent / ".."))
sys.path.append(str(Path(__file__).parent / ".."/ "unit_tests"))

from typing import *

from silicon import *
from test_utils import *
import inspect
import re
import pytest
from silicon.sil_enum import Enum

class UseFSM(Module):
    # We're implementing a simple checksum module: get inputs until 'last', then output the sum of all received inputs
    clk = ClkPort()
    rst = RstPort()

    data_in_valid = Input(logic)
    data_last = Input(logic)
    data_in = Input(Unsigned(8))
    data_out = Output(Unsigned(8))
    data_out_valid = Output(logic)

    def body(self) -> None:
        my_fsm = FSM()
        self.my_fsm = my_fsm # Will need it during generate to save PDF

        class States(Enum):
            reset = 0
            idle = 1
            get_data = 2
            get_wait = 3
            get_first_data = 4
            send_data = 5

        my_fsm.reset_value <<= States.reset
        my_fsm.default_state <<= States.idle

        # You don't have to list transitions in any particular order. Do what makes sense for you
        my_fsm.add_transition(States.reset, 1, States.idle) # Always enter idle from reset
        my_fsm.add_transition(States.idle, self.data_in_valid & ~self.data_last, States.get_first_data)
        my_fsm.add_transition(States.get_data, ~self.data_in_valid, States.get_wait)
        my_fsm.add_transition(States.get_data, self.data_in_valid & ~self.data_last, States.get_data)
        my_fsm.add_transition(States.get_wait, ~self.data_in_valid, States.get_wait)
        my_fsm.add_transition(States.get_wait, self.data_in_valid & ~self.data_last, States.get_data)
        my_fsm.add_transition(States.get_data, self.data_in_valid & self.data_last, States.send_data)
        my_fsm.add_transition(States.get_wait, self.data_in_valid & self.data_last, States.send_data)
        my_fsm.add_transition(States.idle, self.data_in_valid & self.data_last, States.send_data)
        my_fsm.add_transition(States.send_data, ~self.data_in_valid, States.idle)
        my_fsm.add_transition(States.send_data, self.data_in_valid & ~self.data_last, States.get_first_data)
        my_fsm.add_transition(States.send_data, self.data_in_valid & self.data_last, States.send_data)
        my_fsm.add_transition(States.get_first_data, ~self.data_in_valid, States.get_wait)
        my_fsm.add_transition(States.get_first_data, self.data_in_valid & ~self.data_last, States.get_data)
        my_fsm.add_transition(States.get_first_data, self.data_in_valid & self.data_last, States.send_data)

        my_sum = Wire(Unsigned(8))
        next_my_sum = Wire(Unsigned(8))
        next_my_sum <<= SelectOne(
            my_fsm.next_state == States.reset, 0,
            my_fsm.next_state == States.idle, 0,
            my_fsm.next_state == States.get_first_data, self.data_in,
            my_fsm.next_state == States.get_data, (my_sum + self.data_in)[7:0],
            my_fsm.next_state == States.get_wait, my_sum,
            my_fsm.next_state == States.send_data, (my_sum + self.data_in)[7:0]
        )
        my_sum <<= Reg(next_my_sum)
        self.data_out <<= my_sum
        self.data_out_valid <<= my_fsm.state == States.send_data
    def generate(self, netlist: 'Netlist', back_end: 'BackEnd') -> str:
        ret_val = super().generate(netlist, back_end)
        graph = self.my_fsm.draw(back_end)
        graph.render("my_fsm")
        return ret_val

def test_fsm_gen():
    test.rtl_generation(UseFSM, "test_fsm_gen")

def test_fsm_sim():
    class UseFSM_tb(UseFSM):
        def simulate(self):
            def clk() -> int:
                yield 10
                self.clk <<= ~self.clk
                yield 10
                self.clk <<= ~self.clk
                yield 0

            def send_packet(byte_cnt: int, wait_cnt: int, initial_sum: int = 0):
                from random import randint
                chksum = initial_sum
                for idx in range(byte_cnt):
                    data = randint(0, 255)
                    chksum += data
                    last = idx == byte_cnt - 1
                    self.data_in <<= data
                    self.data_in_valid <<= 1
                    self.data_last <<= last
                    yield from clk()
                    if not last:
                        for wait in range(wait_cnt):
                            self.data_in_valid <<= 0
                            yield from clk()
                self.data_in_valid <<= 0
                self.expected_checksum = chksum & 255

            print("Simulation started")
            self.rst <<= 1
            self.clk <<= 1
            # The FSM looks at these as soon as it's idle
            self.data_in_valid <<= 0
            self.data_last <<= 0
            yield 10
            for i in range(5):
                yield from clk()
            print("Reset removed")
            self.rst <<= 0
            for i in range(5):
                yield from clk()

            yield from send_packet(5,0)
            yield from clk()
            assert self.data_out_valid == 1
            assert self.data_out == self.expected_checksum

            for i in range(5):
                yield from clk()

            yield from send_packet(1,0)
            yield from clk()
            assert self.data_out_valid == 1
            assert self.data_out == self.expected_checksum
            yield from send_packet(3,0)
            yield from clk()
            assert self.data_out_valid == 1
            assert self.data_out == self.expected_checksum
            yield from send_packet(4,0)
            self.data_in <<= 33
            self.data_in_valid <<= 1
            self.data_last <<= 0
            yield from clk()
            assert self.data_out_valid == 1
            assert self.data_out == self.expected_checksum
            yield from send_packet(5,0,33)
            yield from clk()
            assert self.data_out_valid == 1
            assert self.data_out == self.expected_checksum
            yield from send_packet(5,4)
            yield from clk()
            assert self.data_out_valid == 1
            assert self.data_out == self.expected_checksum
            print("Simulation ended")

    test.simulation(UseFSM_tb, "test_fsm_sim")

@pytest.mark.parametrize("connected_by_name", (False, True))
def test_clock_en(connected_by_name):
    """The state only changes if the clock is enabled. 'clock_en' used to be ignored."""
    class top(Module):
        clk = ClkPort()
        rst = RstPort()
        enable = Input(logic)
        state = Output()

        def body(self):
            if connected_by_name:
                clk_en = Wire(logic)
                clk_en <<= self.enable
            self.fsm = FSM()
            self.fsm.reset_value <<= 0
            for state in range(4):
                self.fsm.add_transition(state, 1, (state + 1) % 4)
            if not connected_by_name:
                self.fsm.clock_en <<= self.enable
            self.state <<= self.fsm.state

        def simulate(self):
            def clock():
                yield 5
                self.clk <<= 1
                yield 5
                self.clk <<= 0
                yield 1
            self.clk <<= 0
            self.enable <<= 0
            self.rst <<= 1
            yield from clock()
            self.rst <<= 0
            expected = 0
            for enable in (0, 1, 1, 0, 0, 1, 0, 1, 1):
                self.enable <<= enable
                yield from clock()
                expected = (expected + enable) % 4
                assert self.state.sim_value == expected
    Build.simulation(top, False)
    with Netlist().elaborate() as netlist:
        top()
    rtl = StrStream()
    netlist.generate(SystemVerilog(rtl))
    assert "local_state <= reset_port ? reset_value : clock_en ? local_next_state : local_state;" in str(rtl)

def test_const_fsm(mode="rtl"):
    class Top(Module):
        clk = ClkPort()
        rst = RstPort()

        def body(self):
            self.decode_fsm = FSM()

            self.decode_fsm.reset_value <<= 11
            self.decode_fsm.default_state <<= 12

            # We have serious problems with constant generation IFF we access state before any of the edge assignments
            # This doesn't happen if:
            # - We create some other gates (compare clk for example)
            # - If the access happens *after* the transition declarations
            # It does happen though if either state or next_state is accessed
            shouldnt_matter = Wire(Number(min_val=11,max_val=12))
            shouldnt_matter <<= self.decode_fsm.next_state

            # We're in a state where we don't have anything partial
            terminal_fsm_state = Wire(logic)
            self.decode_fsm.add_transition(11, 1, 12)

    if mode == "rtl":
        test.rtl_generation(Top, inspect.currentframe().f_code.co_name)
    else:
        test.simulation(Top, inspect.currentframe().f_code.co_name, add_unnamed_scopes=True)

class _DrawnStates(Enum):
    idle = 0
    working = 1
    done = 2

@pytest.mark.parametrize("back_end_type", (SystemVerilog, YosysSystemVerilog, VivadoSystemVerilog, GowinSystemVerilog, QuartusSystemVerilog), ids=lambda back_end_type: back_end_type.__name__)
@pytest.mark.parametrize("states", (tuple(_DrawnStates), (0, 1, 2), (10, 200, 3)), ids=("enum", "numbers", "big_numbers"))
def test_draw(states, back_end_type):
    """
    The reset and the default state have to point to the existing states, and not create new ones
    """
    idle, working, done = states
    class Top(Module):
        clk = ClkPort()
        rst = RstPort()
        start = Input(logic)
        finish = Input(logic)
        is_done = Output(logic)
        def body(self):
            self.fsm = FSM()
            self.fsm.reset_value <<= idle
            self.fsm.default_state <<= working
            self.fsm.add_transition(idle, self.start, working)
            self.fsm.add_transition(working, self.finish, done)
            self.fsm.add_transition(done, 1, idle)
            self.is_done <<= self.fsm.state == done
    with Netlist().elaborate() as netlist:
        top = Top()
    edges = set(re.findall(r"^\s*(\w+) -> (\w+)(?: \[(?:label=)?(.*)\])?$", top.fsm.draw(back_end_type()).source, re.MULTILINE))
    name = lambda state: getattr(state, "name", str(state))
    assert edges == {
        ("__reset__", name(idle), ""), ("__others__", name(working), "style=dashed"),
        (name(idle), name(working), "start"), (name(working), name(done), "finish"), (name(done), name(idle), '""')
    }

def test_draw_without_constants():
    """
    Neither the reset value nor the default state is needed, and the reset value can be a net
    """
    class Top(Module):
        clk = ClkPort()
        rst = RstPort()
        first = Input(Unsigned(2))
        go = Input(logic)
        state = Output()
        def body(self):
            self.fsm = FSM()
            self.fsm.reset_value <<= self.first
            self.fsm.add_transition(0, self.go, 3)
            self.simple = FSM()
            self.simple.add_transition(0, self.go, 1)
            self.state <<= concat(self.fsm.state, self.simple.state)
    with Netlist().elaborate() as netlist:
        top = Top()
    source = top.fsm.draw().source
    assert "__reset__ -> first" in source
    assert "__others__" not in source
    source = top.simple.draw().source
    assert "__reset__" not in source and "__others__" not in source

class _DrawnWorker(Module):
    clk = ClkPort()
    rst = RstPort()
    start = Input(logic)
    level = Input(Unsigned(4))
    done = Output(logic)
    def body(self):
        self.fsm = FSM()
        self.fsm.reset_value <<= _DrawnStates.idle
        self.fsm.default_state <<= _DrawnStates.idle
        self.fsm.add_transition(_DrawnStates.idle, self.start & (self.level > 3), _DrawnStates.working)
        self.fsm.add_transition(_DrawnStates.working, ~self.start, _DrawnStates.idle)
        self.done <<= self.fsm.state == _DrawnStates.idle

def _get_edges(fsm):
    return [line.strip() for line in fsm.draw().source.split("\n") if "->" in line]

def test_draw_all_instances():
    """
    Equivalent instances are only generated once, but each of them has a diagram
    """
    class Top(Module):
        clk = ClkPort()
        rst = RstPort()
        start = Input(logic)
        level = Input(Unsigned(4))
        done = Output()
        def body(self):
            self.worker_1 = _DrawnWorker()
            self.worker_2 = _DrawnWorker()
            for worker, start in ((self.worker_1, self.start), (self.worker_2, ~self.start)):
                worker.start <<= start
                worker.level <<= self.level
            del worker
            self.done <<= self.worker_1.done & self.worker_2.done
    expected = [
        "__reset__ -> idle", "__others__ -> idle [style=dashed]",
        """idle -> working [label="start & level > 2'h3"]""", 'working -> idle [label=" ~ start"]'
    ]
    def get_rtl(netlist):
        rtl = StrStream()
        netlist.generate(SystemVerilog(rtl))
        return str(rtl)
    with Netlist().elaborate() as netlist:
        top = Top()
    assert _get_edges(top.worker_1.fsm) == _get_edges(top.worker_2.fsm) == expected
    rtl = get_rtl(netlist)
    assert _get_edges(top.worker_1.fsm) == _get_edges(top.worker_2.fsm) == expected
    # Drawing doesn't have an influence on the generated code
    with Netlist().elaborate() as other_netlist:
        Top()
    assert get_rtl(other_netlist) == rtl

def test_draw_during_generation():
    """
    The back-end is in the middle of generating the same module when 'draw' is called
    """
    diagrams = []
    class Top(_DrawnWorker):
        def generate(self, netlist, back_end):
            first_part = self.fsm.draw(back_end)
            ret_val = super().generate(netlist, back_end)
            diagrams.extend((first_part.source, self.fsm.draw(back_end).source))
            return ret_val
    rtls = []
    for module in (Top, type("Top", (_DrawnWorker, ), {})):
        with Netlist().elaborate() as netlist:
            module()
        rtl = StrStream()
        netlist.generate(SystemVerilog(rtl))
        rtls.append(str(rtl))
    assert len(diagrams) == 2 and diagrams[0] == diagrams[1]
    assert rtls[0] == rtls[1]

if __name__ == "__main__":
    test_fsm_gen()
    #test_fsm_sim()
    #test_const_fsm()