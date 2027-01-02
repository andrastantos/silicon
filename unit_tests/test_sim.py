#!/usr/bin/python3
import sys
from pathlib import Path
sys.path.append(str(Path(__file__).parent / ".."))

from typing import *

from silicon import *
from test_utils import *
import inspect
import os
from silicon.utils import EdgeTrigger
import pytest

def test_sim_gates():
    class top(Module):
        in_1 = Input(logic)
        in_2 = Input(logic)
        out_and = Output(logic)
        out_or = Output(logic)
        out_xor = Output(logic)

        def body(self):
            #A = and_gate()
            #self.out_1 = A.out
            #A.in_a = self.in_1
            #A.in_b = self.in_2
            self.out_and <<= self.in_1 & self.in_2
            self.out_or <<= self.in_1 | self.in_2
            self.out_xor <<= self.in_1 ^ self.in_2

        def simulate(self) -> TSimEvent:
            print("Simulation started")
            now = yield 10
            print(f"now: {now}")
            self.in_1 <<= 0
            self.in_2 <<= 0
            yield 10
            self.in_1 <<= 1
            self.in_2 <<= 0
            yield 10
            self.in_1 <<= 0
            self.in_2 <<= 1
            yield 10
            self.in_1 <<= 1
            self.in_2 <<= 1
            yield 10
            self.in_1 <<= None
            self.in_2 <<= None
            now = yield 10
            print(f"Done at {now}")

    test.simulation(top, inspect.currentframe().f_code.co_name)

def test_sim_select():
    class top(Module):
        def body(self):
            self.a = Wire(Unsigned(10))
            self.b = Wire(Unsigned(5))
            self.c = Wire(Unsigned(1))
            self.selectw = Wire(Unsigned(4))
            self.select_one_hot = Wire(Unsigned(4))
            #self.select1 = Wire()
            #self.select2 = Wire()
            #self.select3 = Wire()
            #self.select1 <<= Select(selector_port = self.selectw & 3, value_0 = self.a, value_1 = self.b, value_2 = self.c)
            #self.select2 <<= SelectFirst(selector_0 = self.selectw[0], value_0 = self.a, selector_1 = self.selectw[1], value_1 = self.b, selector_2 = self.selectw[2], value_2 = self.c)
            #self.select3 <<= SelectOne(selector_0 = self.select_one_hot[0], value_0 = self.a, selector_1 = self.select_one_hot[1], value_1 = self.b, selector_2 = self.select_one_hot[2], value_2 = self.c)
            self.select1 = Select(selector_port = self.selectw & 3, value_0 = self.a, value_1 = self.b, value_2 = self.c)
            self.select2 = SelectFirst(selector_0 = self.selectw[0], value_0 = self.a, selector_1 = self.selectw[1], value_1 = self.b, selector_2 = self.selectw[2], value_2 = self.c)
            self.select3 = SelectOne(selector_0 = self.select_one_hot[0], value_0 = self.a, selector_1 = self.select_one_hot[1], value_1 = self.b, selector_2 = self.select_one_hot[2], value_2 = self.c)

        def simulate(self) -> TSimEvent:
            print("Simulation started")
            self.a <<= 3
            self.b <<= 2
            self.c <<= 1
            for sel_val in range(15):
                sel_one_val = (1 << sel_val) & 15
                self.selectw <<= sel_val
                self.select_one_hot <<= sel_one_val
                yield 10

                if sel_val & 3 == 0:
                    assert self.select1.sim_value == self.a.sim_value
                elif sel_val & 3 == 1:
                    assert self.select1.sim_value == self.b.sim_value
                elif sel_val & 3 == 2:
                    assert self.select1.sim_value == self.c.sim_value
                else:
                    assert self.select1.sim_value is None

                if sel_val & 1 != 0:
                    assert self.select2.sim_value == self.a.sim_value
                elif sel_val & 2 != 0:
                    assert self.select2.sim_value == self.b.sim_value
                elif sel_val & 4 != 0:
                    assert self.select2.sim_value == self.c.sim_value
                else:
                    assert self.select2.sim_value is None

                if sel_one_val & 1 != 0:
                    assert self.select3.sim_value == self.a.sim_value
                elif sel_one_val & 2 != 0:
                    assert self.select3.sim_value == self.b.sim_value
                elif sel_one_val & 4 != 0:
                    assert self.select3.sim_value == self.c.sim_value
                else:
                    assert self.select3.sim_value is None
            print("Done")
    test.simulation(top, inspect.currentframe().f_code.co_name)

def test_sim_select1():
    class top(Module):
        def body(self):
            self.a = Wire(Unsigned(10))
            self.b = Wire(Unsigned(5))
            self.c = Wire(Unsigned(1))
            self.selectw = Wire(Unsigned(4))
            #self.select1 = Wire()
            #self.select1 <<= Select(selector_port = self.selectw & 3, value_0 = self.a, value_1 = self.b, value_2 = self.c)
            self.select1 = Select(selector_port = self.selectw & 3, value_0 = self.a, value_1 = self.b, value_2 = self.c)

        def simulate(self) -> TSimEvent:
            print("Simulation started")
            self.a <<= 3
            self.b <<= 2
            self.c <<= 1
            for sel_val in range(15):
                self.selectw <<= sel_val
                yield 10

                if sel_val & 3 == 0:
                    assert self.select1.sim_value == self.a.sim_value
                elif sel_val & 3 == 1:
                    assert self.select1.sim_value == self.b.sim_value
                elif sel_val & 3 == 2:
                    assert self.select1.sim_value == self.c.sim_value
                else:
                    assert self.select1.sim_value is None

            print("Done")
    test.simulation(top, inspect.currentframe().f_code.co_name)

def test_sim_counter():
    class top(Module):

        def body(self):
            self.clock = Wire(logic)
            self.reset = Wire(logic)
            self.count = Wire(Unsigned(4))

            self.count <<= Reg((self.count + 1)[3:0])

        def simulate(self) -> TSimEvent:
            print("Simulation started")
            now = yield 10
            print(f"now: {now} {self.count}")
            self.clock <<= 0
            self.reset <<= 1
            expected_count = 0
            for i in range(5):
                self.clock <<= 0
                now = yield 10
                print(f"now: {now} {self.count}")
                self.clock <<= 1
                now = yield 10
                print(f"now: {now} {self.count}")
            self.reset <<= 0
            print(f"now: {now} --------")
            for i in range(50):
                self.clock <<= 0
                now = yield 10
                print(f"now: {now} {self.count}")
                assert self.count.sim_value == expected_count
                expected_count = (expected_count + 1) & 15
                self.clock <<= 1
                now = yield 10
                print(f"now: {now} {self.count}")
            print(f"Done at {now}")

    test.simulation(top, "test_sim_counter")

def test_sim_concat():
    class top(Module):
        def body(self):
            self.uin1 = Wire(Unsigned(4))
            self.uin2 = Wire(Unsigned(4))
            self.uin3 = Wire(Unsigned(4))
            self.sin1 = Wire(Signed(4))
            self.out1 = Wire()
            self.out2 = Wire()
            self.out3 = Wire()

            # This type of concatenation is not supported at the moment
            #self.out1 <<= [self.uin1, self.uin2]
            #self.out2 <<= [self.sin1, self.uin1, self.uin2]
            self.out1 <<= concat(self.uin1, self.uin2)
            self.out2 <<= concat(self.sin1, self.uin1, self.uin2)
            self.out3 <<= concat(self.uin1, self.uin2, self.uin3)

        def simulate(self) -> TSimEvent:
            print("Simulation started")
            self.uin1 <<= 1
            self.uin2 <<= 2
            self.uin3 <<= "4'h3"
            self.sin1 <<= -1
            now = yield 10
            assert self.out1.sim_value == 0x12
            assert self.out2.sim_value == -238
            assert self.out3.sim_value == 0x123
            print("Done")
            pass

    test.simulation(top, inspect.currentframe().f_code.co_name)

@pytest.mark.parametrize("ending", ["quiet", "change", "assert", "end_time"])
def test_sim_vcd_end(ending, tmp_path):
    """
    The VCD file must last until the end of the simulation, even if nothing changes at that time
    """
    class top(Module):
        in_1 = Input(Unsigned(4))
        out_1 = Output(Unsigned(4))

        def body(self):
            self.out_1 <<= self.in_1

        def simulate(self):
            self.in_1 <<= 3
            yield 10
            self.in_1 <<= 5
            yield 90
            if ending == "change":
                self.in_1 <<= 6
            assert ending != "assert", "Failing on purpose"
            if ending == "end_time":
                while True:
                    yield 50

    vcd_file = tmp_path / "test.vcd"
    with Netlist().elaborate() as netlist:
        top()
    if ending == "assert":
        with pytest.raises(AssertionError, match="Failing on purpose"):
            netlist.simulate(vcd_file)
    else:
        netlist.simulate(vcd_file, end_time=200 if ending == "end_time" else None)

    # Collect the values recorded at each timestamp
    changes = {}
    for line in vcd_file.read_text().split("$enddefinitions $end")[1].splitlines():
        if line.startswith("#"):
            now = int(line[1:])
            assert now not in changes
            changes[now] = set()
        elif line.startswith("b"):
            changes[now].add(int(line[1:].split()[0], 2))
    expected = {0: {3}, 10: {5}, 100: {6} if ending == "change" else set()}
    if ending == "end_time":
        del expected[100]
        expected[200] = set()
    assert changes == expected

@pytest.mark.parametrize("wait_for, expected", [
    (lambda top: top.a, (10, 50, 90)),
    (lambda top: (top.a, ), (10, 50, 90)),
    (lambda top: top.p.x, (30, 70, 110)),
    (lambda top: [top.b, top.p.y], (20, 40, 60, 80, 100, 120)),
    (lambda top: top.p.get_all_member_junctions(add_self=True), (30, 40, 70, 80, 110, 120)),
    (lambda top: (top.p, top.p.x, top.p), (30, 40, 70, 80, 110, 120)),
    # Can only be iterated once
    (lambda top: (port for port in (top.b, top.a)), (10, 20, 50, 60, 90, 100)),
    # The same port, waited for in different ways
    (lambda top: top.a if len(top.wakes) % 2 == 0 else (top.a, ), (10, 50, 90)),
    # Different ports, one after the other
    (lambda top: (top.a, top.b, top.p.x, top.p.y)[len(top.wakes) % 4], (10, 20, 30, 40, 50, 60, 70, 80, 90, 100, 110, 120)),
    (lambda top: top.a if len(top.wakes) % 2 == 0 else 25, (10, 35, 50, 75, 90, 115)),
])
def test_sim_sensitivity_lists(wait_for, expected):
    """
    Wait for all kinds of things in a testbench
    """
    class Pair(Struct):
        x = Unsigned(8)
        y = Unsigned(8)

    class Driver(Module):
        a = Output(Unsigned(8))
        b = Output(Unsigned(8))
        p = Output(Pair)

        def simulate(self):
            for idx in range(3):
                for port in (self.a, self.b, self.p.x, self.p.y):
                    yield 10
                    port <<= idx

    class top(Module):
        a = Output(Unsigned(8))
        b = Output(Unsigned(8))
        p = Output(Pair)

        def body(self):
            self.driver = Driver()
            self.a <<= self.driver.a
            self.b <<= self.driver.b
            self.p <<= self.driver.p

        def simulate(self):
            self.wakes = []
            while True:
                self.wakes.append((yield wait_for(self)))

    with Netlist().elaborate() as netlist:
        inst = top()
    netlist.simulate(os.devnull)
    assert tuple(inst.wakes) == expected

@pytest.mark.parametrize("wait_for, expected", [
    # The testbench waits for these, one after the other. 'a' changes at 10, 30, 50, 'b' at 20, 40, 60
    (lambda t: [(t.a, t.b), 100, 5],                [10, 110, 115]),   # A delay is not cut short
    (lambda t: [(t.a, t.b), 15, 100],               [10, 25, 125]),
    (lambda t: [(t.a, t.b), t.a, t.a],              [10, 30, 50]),     # Not woken by a port it doesn't wait for anymore
    (lambda t: [(t.a, t.b), (t.a, ), t.b],          [10, 30, 40]),
    (lambda t: [(t.a, t.b), t.b, t.a],              [10, 20, 30]),     # Still woken by a port it keeps waiting for
    (lambda t: [(t.a, t.b), (t.b, t.a), (t.a, t.b)], [10, 20, 30]),
    (lambda t: [(t.a, t.b), 5, (t.a, t.b), 5],      [10, 15, 20, 25]), # Can wait for the same ports again
    (lambda t: [(t.a, t.b)],                        [10]),             # Can finish while the other port still changes
    (lambda t: [(t.a, t.b), 5],                     [10, 15]),
    (lambda t: [(t.a, t.b), (t.a, t.b)],            [10, 20]),
])
def test_sim_leftover_wakeups(wait_for, expected):
    """
    When one of several ports wakes a testbench, it doesn't wait for the others anymore
    """
    class Driver(Module):
        a = Output(Unsigned(8))
        b = Output(Unsigned(8))

        def simulate(self):
            for idx in range(3):
                for port in (self.a, self.b):
                    yield 10
                    port <<= idx

    class top(Module):
        a = Output(Unsigned(8))
        b = Output(Unsigned(8))

        def body(self):
            self.driver = Driver()
            self.a <<= self.driver.a
            self.b <<= self.driver.b

        def simulate(self):
            self.wakes = []
            for item in wait_for(self):
                self.wakes.append((yield item))

    with Netlist().elaborate() as netlist:
        inst = top()
    netlist.simulate(os.devnull)
    assert inst.wakes == expected

@pytest.mark.parametrize("reg_type, expected", [
    # The input is 5, 15, 25, ..., the clock changes in between, to these values:
    #          1     0     1     0     X     1     0     X     0     1
    (PosReg, [None, None,   25,   25, None, None, None, None, None,   95]),
    (NegReg, [None,   15,   15,   35, None, None,   65, None, None, None]),
])
def test_sim_reg_edges(reg_type, expected):
    """
    Registers only change on their own clock edge, or if the clock is undefined
    """
    class top(Module):
        clk = Input(logic)
        d = Input(Unsigned(8))
        q = Output(Unsigned(8))

        def body(self):
            self.q <<= reg_type(self.d)

        def simulate(self):
            self.values = []
            for idx, clk in enumerate((1, 0, 1, 0, None, 1, 0, None, 0, 1)):
                self.d <<= idx * 10 + 5
                yield 10
                self.clk <<= clk
                yield 1
                self.values.append(None if self.q.sim_value is None else int(self.q.sim_value))

    with Netlist().elaborate() as netlist:
        inst = top()
    netlist.simulate(os.devnull)
    assert inst.values == expected

def test_sim_reg_groups():
    """
    Compiled registers on the same edge of the same clock are simulated together. This must be the same as simulating them one by one
    """
    class top(Module):
        clk1 = Input(logic)
        clk2 = Input(logic)
        rst = Input(logic)
        en = Input(logic)
        d = Input(Unsigned(8))
        q = Output(Unsigned(8))

        def body(self):
            self.regs = []
            gated_clk = self.clk1 & self.en
            divided_clk = Wire(logic)
            divided_clk <<= Reg(~divided_clk, clock_port=self.clk1, reset_port=self.rst)
            for clk in (self.clk1, self.clk2, gated_clk, divided_clk):
                for reg_type in (PosReg, NegReg):
                    # The second one gets the output of the first: it must get the value from before the edge
                    first = reg_type(self.d, clock_port=clk, reset_port=self.rst)
                    second = reg_type(first, clock_port=clk, reset_port=self.rst, clock_en=self.en)
                    # Takes a value from another clock domain
                    third = reg_type(self.regs[-1] if self.regs else self.d, clock_port=clk)
                    self.regs += [first, second, third]
            result = self.regs[0]
            for reg in self.regs[1:]:
                result = result ^ reg
            self.q <<= result

        def simulate(self):
            from random import Random
            random = Random(1)
            self.values = []
            self.rst <<= 1
            self.en <<= 1
            self.clk1 <<= 0
            self.clk2 <<= 0
            for idx in range(3000):
                yield 5
                # Most of the time change the clocks, sometimes both of them, sometimes together with the data
                for port, chance, values in (
                    (self.clk1, 0.6, (0, 1)), (self.clk2, 0.4, (0, 1)), (self.d, 0.4, range(256)),
                    (self.en, 0.2, (0, 1, 1)), (self.rst, 0.2, (0, 0, 0, 0, 0, 0, 0, 1))
                ):
                    if random.random() < chance:
                        port <<= None if random.random() < 0.03 else random.choice(values)
                yield 5
                self.values.append(tuple(reg.sim_value for reg in self.regs))

    def simulate(compiled):
        with Netlist().elaborate() as netlist:
            inst = top()
        netlist.simulate(os.devnull, compiled=compiled)
        return inst.values

    together = simulate(compiled=True)
    one_by_one = simulate(compiled=False)
    assert together == one_by_one
    # Make sure that the stimulus is useful: all registers change a lot, and have X-es as well. The ones on the divided clock change
    # the least, because that clock is often X.
    for values in zip(*together):
        assert None in values and len(set(values)) > 5
        assert sum(before != after for before, after in zip(values, values[1:])) > 30

def _record_changes(stimulus: Callable) -> List[Tuple[int, Optional[int], EdgeType]]:
    """
    Runs 'stimulus' at time 20 with an output that is 1. Returns the time, the value and the edge for each time that a listener is woken
    """
    class Source(Module):
        a = Output(Unsigned(4))

        def simulate(self):
            yield 10
            self.a <<= 1
            yield 10
            yield from stimulus(self.a)

    class Listener(Module):
        a = Input(Unsigned(4))

        def simulate(self):
            self.changes = []
            while True:
                now = yield self.a
                self.changes.append((now, None if self.a.sim_value is None else int(self.a.sim_value), self.a.get_sim_edge()))

    class top(Module):
        def body(self):
            self.source = Source()
            self.listener = Listener()
            self.listener.a <<= self.source.a

    with Netlist().elaborate() as netlist:
        inst = top()
    netlist.simulate(os.devnull)
    assert inst.listener.changes[0] == (10, 1, EdgeType.Undefined)
    return inst.listener.changes[1:]

def _plain_value(value: Optional[int]) -> Optional[int]:
    return value

def _gate_value(value: Optional[int]) -> Optional[Number.NetValue]:
    """Gates assign these. They are handled differently from plain numbers in assignments."""
    return None if value is None else Number.NetValue(value)

@pytest.mark.parametrize("make_value", [_plain_value, _gate_value])
def test_sim_same_value(make_value):
    """
    Assigning the same value again is not a change: it doesn't wake anything
    """
    def stimulus(port):
        for value in (1, 1, 1, 2, 2, None, None, 1):
            port <<= make_value(value)
            yield 10

    assert _record_changes(stimulus) == [(50, 2, EdgeType.Undefined), (70, None, EdgeType.Undefined), (90, 1, EdgeType.Undefined)]

@pytest.mark.parametrize("make_value", [_plain_value, _gate_value])
@pytest.mark.parametrize("values, expected", [
    ((0, 1), []), # This is the current value: the 0 must not take effect
    ((None, 1), []),
    ((0, None, 1), []),
    ((1, 0), [(20, 0, EdgeType.Negative)]),
    ((0, 1, 0), [(20, 0, EdgeType.Negative)]),
    ((1, 1), []),
])
def test_sim_overwritten_value(values, expected, make_value):
    """
    If a port is assigned several times at once, the last one wins, even if that's the current value
    """
    def stimulus(port):
        for value in values:
            port <<= make_value(value)
        yield 10

    assert _record_changes(stimulus) == expected

@pytest.mark.parametrize("make_value", [_plain_value, _gate_value])
def test_sim_same_value_later(make_value):
    """
    A change that's scheduled for later is not ignored, even if the port has the same value when it's scheduled
    """
    def stimulus(port):
        port._set_sim_val(make_value(1), 50)
        yield 10
        port <<= 0
        yield 50

    assert _record_changes(stimulus) == [(30, 0, EdgeType.Negative), (50, 1, EdgeType.Positive)]

@pytest.mark.parametrize("reg_type, clk", [(PosReg, 1), (NegReg, 0)])
def test_sim_reg_input_race(reg_type, clk):
    """
    If the input changes together with the clock, there's no way to know which value gets loaded
    """
    class top(Module):
        clk = Input(logic)
        d = Input(Unsigned(8))
        steady = Input(Unsigned(8))
        q = Output(Unsigned(8))
        steady_q = Output(Unsigned(8))

        def body(self):
            self.q <<= reg_type(self.d)
            self.steady_q <<= reg_type(self.steady)

        def simulate(self):
            self.values = []
            self.steady <<= 7
            for idx in range(3):
                self.clk <<= 1 - clk
                yield 10
                self.clk <<= clk
                if idx == 1:
                    self.d <<= 20
                elif idx == 0:
                    self.d <<= self.d.sim_value # Not a change
                yield 5
                self.values.append((self.q.sim_value, self.steady_q.sim_value))
                self.d <<= 10 + idx
                yield 5

    with Netlist().elaborate() as netlist:
        inst = top()
    netlist.simulate(os.devnull)
    assert [None if q is None else int(q) for q, _ in inst.values] == [None, None, 11]
    assert [int(q) for _, q in inst.values] == [7, 7, 7]

def test_sim_reg_override():
    """
    Registers with their own 'simulate' method are not simulated together with the others
    """
    class MyReg(PosReg):
        def simulate(self):
            while True:
                yield self.input_port
                self.output_port <<= self.input_port

    class top(Module):
        clk = Input(logic)
        d = Input(Unsigned(8))
        q = Output(Unsigned(8))
        my_q = Output(Unsigned(8))

        def body(self):
            self.q <<= Reg(self.d)
            self.my_q <<= MyReg(self.d)

        def simulate(self):
            self.clk <<= 0
            self.d <<= 3
            yield 10
            self.values = (self.q.sim_value, self.my_q.sim_value)

    with Netlist().elaborate() as netlist:
        inst = top()
    netlist.simulate(os.devnull)
    assert inst.values[0] is None
    assert inst.values[1] == 3

@pytest.mark.parametrize("edge, expected", [
    # Changes from X (at 0 and 60) and to X (at 50) always trigger
    (EdgeType.Positive, [0, 10, 30, 50, 60, 70]),
    (EdgeType.Negative, [0, 20, 40, 50, 60]),
])
def test_sim_edge_trigger(edge, expected):
    class Driver(Module):
        clk = Output(logic)

        def simulate(self):
            self.clk <<= 0
            for value in (1, 0, 1, 0, None, 0, 1):
                yield 10
                self.clk <<= value

    class Watcher(Module):
        clk = Input(logic)

        def simulate(self):
            self.wakes = []
            trigger = EdgeTrigger(self.clk, edge)
            while True:
                self.wakes.append((yield (trigger, )))

    class top(Module):
        clk = Output(logic)

        def body(self):
            self.driver = Driver()
            self.clk <<= self.driver.clk
            self.watcher = Watcher()
            self.watcher.clk <<= self.driver.clk

    with Netlist().elaborate() as netlist:
        inst = top()
    netlist.simulate(os.devnull)
    assert inst.watcher.wakes == expected

@pytest.mark.parametrize("bad_value", [None, 1.5, "ab", (1, 2)])
def test_sim_bad_yield(bad_value):
    class top(Module):
        in_1 = Input(logic)
        out_1 = Output(logic)

        def body(self):
            self.out_1 <<= self.in_1

        def simulate(self):
            yield bad_value

    with Netlist().elaborate() as netlist:
        top()
    with pytest.raises(SimulationException, match="can only yield"):
        netlist.simulate(os.devnull)

@pytest.mark.parametrize("assert_type, rst, at_rise, at_fall, fails_at", [
    # The clock rises at 10, 30, 50 and falls at 20, 40, 60. The condition only matters on one of these, and only outside of reset
    (AssertOnPosClk, (1, 0, 0), (0, 1, 1), (0, 0, 0), None),
    (AssertOnPosClk, (1, 0, 0), (0, 1, 0), (1, 1, 1), 50),
    (AssertOnPosClk, (1, 1, 1), (0, 0, 0), (0, 0, 0), None),
    (AssertOnNegClk, (1, 0, 0), (0, 0, 0), (0, 1, 1), None),
    (AssertOnNegClk, (1, 0, 0), (1, 1, 1), (0, 0, 1), 40),
    (AssertOnNegClk, (1, 1, 1), (0, 0, 0), (0, 0, 0), None),
])
def test_sim_assert_on_clk(assert_type, rst, at_rise, at_fall, fails_at):
    class top(Module):
        clk = ClkPort()
        rst = RstPort()
        cond = Input(logic)
        out_1 = Output(logic)

        def body(self):
            self.out_1 <<= self.cond
            assert_type(self.cond, "condition failed")

        def simulate(self):
            self.clk <<= 0
            for cycle in range(3):
                self.rst <<= rst[cycle]
                self.cond <<= at_rise[cycle]
                yield 10 if cycle == 0 else 5
                self.clk <<= 1
                yield 5
                self.cond <<= at_fall[cycle]
                yield 5
                self.clk <<= 0
                yield 5

    with Netlist().elaborate() as netlist:
        top()
    if fails_at is None:
        netlist.simulate(os.devnull)
    else:
        with pytest.raises(SimulationException, match=f"condition failed at {fails_at}"):
            netlist.simulate(os.devnull)

_X = None
@pytest.mark.parametrize("assert_type, rst, values, fails", [
    # The value changes at 0, 10 and 20, the clock rises at 5, 15 and 25
    # No reset at all: always check
    (AssertOnPosClk, None, (1, 1, 1), None),
    (AssertOnPosClk, None, (1, 0, 1), "15"),
    (AssertAlways, None, (1, 1, 1), None),
    (AssertAlways, None, (1, 0, 1), "10"),
    # The value doesn't change when reset ends
    (AssertAlways, (1, 0, 0), (0, 0, 0), "10"),
    (AssertAlways, (1, 0, 0), (1, 1, 1), None),
    (AssertAlways, (1, 0, 0), (_X, _X, _X), "10 (the value is X)"),
    (AssertAlways, (1, 0, 0), (0, 1, 1), None), # Changes at the same time
    (AssertAlways, (1, 1, 1), (0, 0, 0), None),
    # We don't know if we're in reset
    (AssertOnPosClk, (_X, _X, 0), (0, _X, 1), None),
    (AssertOnPosClk, (_X, _X, 0), (0, _X, 0), "25"),
    (AssertAlways, (_X, _X, 0), (0, _X, 1), None),
    (AssertAlways, (0, _X, 0), (1, 1, 0), "20"),
    # We don't know the value
    (AssertOnPosClk, (1, 0, 0), (_X, _X, 1), "15 (the value is X)"),
    (AssertOnPosClk, None, (1, 1, _X), "25 (the value is X)"),
    (AssertOnPosClk, (1, 1, 0), (_X, _X, 1), None),
    (AssertAlways, (0, 0, 0), (1, 1, _X), "20 (the value is X)"),
    (AssertAlways, (1, 1, 0), (1, _X, 1), None),
])
@pytest.mark.parametrize("expression", [False, True])
def test_sim_assert_unknown(assert_type, rst, values, fails, expression):
    class top(Module):
        clk = ClkPort()
        cond = Input(logic)
        out_1 = Output(logic)
        if rst is not None:
            reset = RstPort()

        def body(self):
            self.out_1 <<= self.cond
            assert_type(self.cond == 1 if expression else self.cond, "condition failed")

        def simulate(self):
            self.clk <<= 0
            for cycle, value in enumerate(values):
                if rst is not None:
                    self.reset <<= rst[cycle]
                self.cond <<= value
                yield 5
                self.clk <<= 1
                yield 5
                self.clk <<= 0

    with Netlist().elaborate() as netlist:
        top()
    if fails is None:
        netlist.simulate(os.devnull)
    else:
        with pytest.raises(SimulationException) as ex:
            netlist.simulate(os.devnull)
        assert " ".join(str(ex.value).split()).endswith(f"condition failed at {fails}")

@pytest.mark.parametrize("assert_type", (AssertOnClk, AssertOnNegClk, AssertAlways))
@pytest.mark.parametrize("net_type, value, fails", (
    (Unsigned(2), 3, False),
    (Unsigned(2), 0, True),
    (Signed(1), -1, False),
    (Number(min_val=0, max_val=3, precision=1), 0.5, False),
    (Number(min_val=0, max_val=3, precision=1), 0, True),
))
def test_sim_assert_wide_condition(assert_type, net_type, value, fails):
    """Everything is true except for 0, as always in Python"""
    class top(Module):
        clk = ClkPort()
        cond = Input(net_type)
        out_1 = Output(net_type)
        def body(self):
            self.out_1 <<= self.cond
            assert_type(self.cond, "condition failed")
        def simulate(self):
            self.cond <<= value
            for clk in (0, 1, 0):
                self.clk <<= clk
                yield 5

    if fails:
        with pytest.raises(SimulationException, match="condition failed"):
            Build.simulation(top, False)
    else:
        Build.simulation(top, False)

@pytest.mark.parametrize("assert_type", (AssertOnClk, AssertOnNegClk, AssertAlways))
def test_sim_assert_location(assert_type):
    """The message has the instance that failed, and the line of the assertion"""
    class Checked(Module):
        clk = ClkPort()
        a = Input(logic)
        def body(self):
            assert_type(self.a, "a is low")
            self.line = inspect.currentframe().f_lineno - 1

    class top(Module):
        clk = ClkPort()
        a = Input(logic)
        def body(self):
            self.good = Checked()
            self.bad = Checked()
            self.good.a <<= 1
            self.bad.a <<= self.a
            lines.append(self)
        def simulate(self):
            self.a <<= 0
            for _ in range(2):
                self.clk <<= 0
                yield 5
                self.clk <<= 1
                yield 5

    lines = []
    with pytest.raises(SimulationException) as ex:
        Build.simulation(top, False)
    message = " ".join(str(ex.value).split())
    assert "top.bad." in message
    assert f"{__file__}:{lines[0].bad.line} a is low at" in message

def test_sim_assert_always_reset_logic():
    """The end of reset can change the condition through some logic. The assert must only see the final value"""
    class top(Module):
        clk = ClkPort()
        rst = RstPort()
        in_1 = Input(Unsigned(8))
        out_1 = Output(Unsigned(8))

        def body(self):
            self.out_1 <<= Reg(self.in_1)
            masked = Select(self.rst, self.in_1, 0)
            AssertAlways(((masked + 1) ^ 1) != 0, "condition failed")

        def simulate(self):
            self.clk <<= 0
            self.rst <<= 1
            self.in_1 <<= 5
            yield 10
            self.clk <<= 1
            yield 10
            self.rst <<= 0 # The condition changes from 0 to 1 because of this
            yield 10

    with Netlist().elaborate() as netlist:
        top()
    netlist.simulate(os.devnull)

@pytest.mark.parametrize("assert_type", [AssertOnPosClk, AssertOnNegClk, AssertAlways])
def test_sim_assert_default_message(assert_type):
    """Without a message, the location of the assert is reported"""
    class top(Module):
        clk = ClkPort()
        cond = Input(logic)
        out_1 = Output(logic)

        def body(self):
            self.out_1 <<= self.cond
            self.line = inspect.currentframe().f_lineno + 1
            assert_type(self.cond)

        def simulate(self):
            self.cond <<= 0
            for clk in (0, 1, 0):
                self.clk <<= clk
                yield 5

    with Netlist().elaborate() as netlist:
        inst = top()
    with pytest.raises(SimulationException) as ex:
        netlist.simulate(os.devnull)
    # Long messages are broken up into lines
    message = "".join(str(ex.value).split())
    assert f"{assert_type.__name__}failedat" in message
    assert f"test_sim.py:{inst.line}at" in message

@pytest.mark.parametrize("pattern", [".", "in_1|val"])
def test_sim_vcd_names(tmp_path, pattern):
    """All the names of a net are in the VCD file, but its changes are only stored once"""
    from vcd.reader import TokenKind, tokenize
    class E1(Enum):
        first = 0
        second = 1

    class Inner(Module):
        val = Input(Unsigned(8))
        flag = Input(logic)
        choice = Input(EnumNet(E1))
        out_1 = Output(Unsigned(8))
        out_2 = Output(EnumNet(E1))

        def body(self):
            self.copy = Wire(Unsigned(8))
            self.copy <<= self.val
            self.out_1 <<= self.copy
            self.out_2 <<= self.choice

    class top(Module):
        in_1 = Input(Unsigned(8))
        in_2 = Input(logic)
        in_3 = Input(EnumNet(E1))
        out_1 = Output(Unsigned(8))
        out_2 = Output(EnumNet(E1))
        out_3 = Output(logic)

        def body(self):
            self.inner = Inner()
            self.inner.val <<= self.in_1
            self.inner.flag <<= self.in_2
            self.inner.choice <<= self.in_3
            self.out_1 <<= self.inner.out_1
            self.out_2 <<= self.inner.out_2
            self.out_3 <<= ~self.in_2

        def simulate(self):
            for i in range(1, 4):
                self.in_1 <<= 10 * i
                self.in_2 <<= i % 2
                self.in_3 <<= E1.second if i == 2 else E1.first
                yield 5

    with Netlist().elaborate() as netlist:
        top()
    vcd = tmp_path / "names.vcd"
    netlist.simulate(vcd, signal_pattern=pattern)

    scope = []
    ids = {}
    changes = {}
    with vcd.open("rb") as f:
        for token in tokenize(f):
            if token.kind is TokenKind.SCOPE:
                scope.append(token.scope.ident)
            elif token.kind is TokenKind.UPSCOPE:
                scope.pop()
            elif token.kind is TokenKind.VAR:
                ids[".".join(scope + [token.var.reference])] = token.var.id_code
            elif token.kind in (TokenKind.CHANGE_VECTOR, TokenKind.CHANGE_SCALAR, TokenKind.CHANGE_STRING):
                changes.setdefault(token.data.id_code, []).append(token.data.value)
    def values(name):
        return changes[ids[name]]

    assert values("top.in_1") == [10, 20, 30]
    if pattern != ".":
        assert set(ids) == {"top.in_1", "top.inner.val"}
        assert values("top.inner.val") == [10, 20, 30]
        return
    for name in ("top.out_1", "top.inner.val", "top.inner.copy", "top.inner.out_1"):
        assert values(name) == [10, 20, 30], name
    assert [str(value) for value in values("top.in_2")] == ["1", "0", "1"]
    assert [str(value) for value in values("top.inner.flag")] == ["1", "0", "1"]
    assert [str(value) for value in values("top.out_3")] == ["0", "1", "0"]
    for name in ("top.in_3", "top.out_2", "top.inner.choice", "top.inner.out_2"):
        assert values(name) == ["first", "second", "first"], name
    # One for each net that we drive, and one for the output of the inverter
    assert len(changes) == 4

def test_sim_sensitivity_list_changes():
    """The simulator remembers what generators wait for. That must not get in the way if that changes, even within the same object"""
    wakes = []
    class top(Module):
        in_1 = Input(logic)
        in_2 = Input(logic)
        out_1 = Output(logic)

        def body(self):
            self.watcher = watcher()
            self.watcher.in_1 <<= self.in_1
            self.watcher.in_2 <<= self.in_2
            self.out_1 <<= self.watcher.out_1

        def simulate(self, simulator):
            for i in range(1, 9):
                yield 10
                if i % 2 == 1:
                    self.in_1 <<= i // 2 % 2
                else:
                    self.in_2 <<= i // 2 % 2

    class watcher(Module):
        in_1 = Input(logic)
        in_2 = Input(logic)
        out_1 = Output(logic)

        def body(self):
            self.out_1 <<= self.in_1

        def simulate(self, simulator):
            both = (self.in_1, self.in_2)
            ports = [self.in_1]
            for wait_for in (ports, ports, both, both, self.in_2, self.in_2):
                yield wait_for
                wakes.append(simulator.now)
                if len(wakes) == 1:
                    ports[0] = self.in_2 # Same list, different content

    with Netlist().elaborate() as netlist:
        top()
    netlist.simulate(os.devnull)
    # in_1 changes at 10, 30, 50, 70, in_2 at 20, 40, 60, 80
    assert wakes == [10, 20, 30, 40, 60, 80]

@pytest.mark.parametrize("bad_value", [None, 1.5, (1, 2)])
def test_sim_bad_yield_later(bad_value):
    class top(Module):
        in_1 = Input(logic)
        out_1 = Output(logic)

        def body(self):
            self.out_1 <<= self.in_1

        def simulate(self):
            self.in_1 <<= 1
            yield [self.in_1]
            yield bad_value

    with Netlist().elaborate() as netlist:
        top()
    with pytest.raises(SimulationException, match="can only yield"):
        netlist.simulate(os.devnull)

def test_sim_zero_delay():
    """Yielding 0 continues at the same time, but in the next delta: after everything else that's caused by the previous changes"""
    class top(Module):
        in_1 = Input(Unsigned(8))
        out_1 = Output(Unsigned(8))

        def body(self):
            value = self.in_1
            for _ in range(5):
                value = (value + 1)[7:0]
            self.out_1 <<= value

        def simulate(self, simulator):
            yield 10
            for i in range(5):
                self.in_1 <<= i
                yield 0
                assert self.out_1.sim_value == i + 5
                assert simulator.now == 10

    with Netlist().elaborate() as netlist:
        top()
    netlist.simulate(os.devnull)

@pytest.mark.parametrize("is_combinational", (False, True))
def test_sim_zero_delay_in_primitive(is_combinational):
    """The same for a module that has a higher rank"""
    class Delay(Module):
        a = Input(logic)
        y = Output(logic)

        def body(self):
            pass

        def simulate(self, simulator):
            while True:
                yield self.a
                deltas = [simulator.delta]
                for _ in range(2):
                    yield 0
                    deltas.append(simulator.delta)
                assert deltas == [deltas[0], deltas[0] + 1, deltas[0] + 2]
                self.y <<= self.a

        def is_combinational(self):
            return is_combinational

    class top(Module):
        a = Input(logic)
        y = Output()
        inverted = Output()

        def body(self):
            self.y <<= Delay(~self.a)
            self.inverted <<= ~self.y

        def simulate(self, simulator):
            for a in (0, 1, 0):
                start = simulator.now
                self.a <<= a
                while True:
                    now = yield self.inverted
                    if self.inverted.sim_value is not None:
                        break
                # Everything has happened without any time passing
                assert now == start
                assert self.y == 1 - a
                assert self.inverted == a
                results.append(a)
                yield 10

    for compiled in (False, True):
        results = []
        with Netlist().elaborate() as netlist:
            top()
        netlist.simulate(False, compiled=compiled)
        assert results == [0, 1, 0]

class _LoopInverter(Module):
    """Doesn't say that it's combinational, so nobody finds the loop during elaboration"""
    a = Input(logic)
    y = Output(logic)

    def body(self):
        pass

    def simulate(self):
        self.y <<= 0
        while True:
            yield self.a
            self.y <<= None if self.a.sim_value is None else 1 - self.a.sim_value

def _simulate(top_class, **kwargs):
    with Netlist().elaborate() as netlist:
        top_class()
    netlist.simulate(False, **kwargs)

@pytest.mark.parametrize("compiled", (False, True))
def test_sim_endless_loop(compiled):
    class top(Module):
        start = Input(logic)
        settled = Output(logic)

        def body(self):
            feedback = Wire(logic)
            first = _LoopInverter(feedback)
            feedback <<= Select(self.start, 0, first)
            self.settled <<= ~self.start

        def simulate(self):
            self.start <<= 0
            yield 10
            self.start <<= 1
            yield 10
            assert False, "The simulation should never get here"

    with pytest.raises(SimulationException) as error:
        _simulate(top, compiled=compiled)
    message = " ".join(str(error.value).split())
    assert "doesn't get any further than 10: there were more than 10000 deltas" in message
    assert "These nets are still changing: top.first, top.feedback." in message

def test_sim_endless_loop_many_nets():
    class top(Module):
        y = Output(logic)

        def body(self):
            nets = [_LoopInverter() for _ in range(15)]
            for net in nets:
                net.a <<= net.y
            self.y <<= nets[0].y

    with pytest.raises(SimulationException) as error:
        _simulate(top)
    assert "and 5 more." in " ".join(str(error.value).split())

def test_sim_endless_yield():
    class top(Module):
        a = Input(logic)

        def simulate(self):
            self.a <<= 1
            while True:
                yield 0

    with pytest.raises(SimulationException) as error:
        _simulate(top)
    message = " ".join(str(error.value).split())
    assert "No net is changing anymore, but these still yield 0:" in message
    assert "top.simulate." in message

def test_sim_max_deltas():
    class top(Module):
        a = Input(Unsigned(16))

        def simulate(self, simulator):
            for value in range(20000):
                self.a <<= value
                yield 0
                assert self.a == value
            finished.append(simulator.delta)

    finished = []
    with pytest.raises(SimulationException, match=r"more\s+than\s+10000\s+deltas"):
        _simulate(top)
    with pytest.raises(SimulationException, match=r"more\s+than\s+19998\s+deltas"):
        _simulate(top, max_deltas=19998)
    assert finished == []
    _simulate(top, max_deltas=19999) # The first one is still delta 0
    _simulate(top, max_deltas=None)
    Build.simulation(top, False, max_deltas=None)
    assert finished == [19999] * 3

def test_sim_max_deltas_restarts():
    """Only the deltas at the same point in time count"""
    class top(Module):
        a = Input(logic)

        def simulate(self):
            for _ in range(10):
                for _ in range(8):
                    yield 0
                yield 1

    _simulate(top, max_deltas=10)

@pytest.mark.parametrize("wait_for", ("time", "net", "sequence", "edge"))
def test_sim_order_at_same_time(wait_for):
    """Modules that run at the same time always do so in the order in which they started to wait, which is the order of their creation here"""
    COUNT = 50
    order = []

    class Listener(GenericModule):
        clk = Input(logic)

        def construct(self, idx: int):
            self.idx = idx

        def body(self):
            pass

        def simulate(self):
            sensitivity = {"time": 10, "net": self.clk, "sequence": (self.clk, ), "edge": (EdgeTrigger(self.clk, EdgeType.Positive), )}[wait_for]
            for _ in range(3):
                yield sensitivity
                order.append(self.idx)

    class top(Module):
        clk = Input(logic)

        def body(self):
            for idx in range(COUNT):
                listener = Listener(idx)
                listener.clk <<= self.clk

        def simulate(self):
            for _ in range(4):
                self.clk <<= 0
                yield 5
                self.clk <<= 1
                yield 5

    with Netlist().elaborate() as netlist:
        top()
    netlist.simulate(False)
    assert order == list(range(COUNT)) * 3

def test_sim_parameter_name():
    """The first parameter of 'simulate' can have any name, and it can return a generator that belongs to something else"""
    values = []
    class top(Module):
        a = Input(logic)
        b = Output(logic)

        def body(self):
            self.b <<= ~self.a

        def simulate(this):
            def run():
                for value in (0, 1):
                    this.a <<= value
                    yield 5
                    values.append(this.b.sim_value)
            return run()

    Build.simulation(top, False)
    assert values == [1, 0]

def test_sim_print_composite():
    class Pixel(Struct):
        r = Unsigned(8)
        g = Unsigned(8)

    class Pair(Struct):
        first = Pixel
        valid = logic

    values = []
    class top(Module):
        a = Input(Pair)
        b = Output(Pair)

        def body(self):
            self.b <<= self.a

        def simulate(self):
            self.a.first <<= (1, 2)
            yield 5
            values.append(str(self.b.sim_value))
            self.a.valid <<= 1
            yield 5
            values.append(f"{self.b.sim_value}")

    Build.simulation(top, False)
    assert values == ["(first=(r=1, g=2), valid=None)", "(first=(r=1, g=2), valid=1)"]

if __name__ == "__main__":
    #test_sim_gates()
    test_sim_counter()
    #test_sim_select()
    #test_sim_select1()
    #test_sim_concat()

"""
An idea from PyRTL: use <<= as the 'bind' operator. Could re-use the same for simulation assignment, though that's ugly. (not that the current hack isn't either)

Alternatives:
    PyRTL - https://ucsbarchlab.github.io/PyRTL/
    pyverilog - https://pypi.org/project/pyverilog/ <-- actually, no, this is a Verilog parser and co. in Python.
    pyMTL - https://github.com/cornell-brg/pymtl
    myHDL - http://www.myhdl.org/

    All of them seem to take the road of trying to understand and convert python to RTL as opposed to 'describe' RTL in python.
"""