#!/usr/bin/python3
from random import randint, random, Random
import sys
from pathlib import Path
sys.path.append(str(Path(__file__).parent / ".."))

from typing import *

from silicon import *
from test_utils import *

import inspect

class Data(ReadyValid):
    data = Unsigned(16)
    data2 = Signed(13)


class RvData(ReadyValid):
    data = Unsigned(8)

class Generator(RvSimSource):
    def construct(self, max_wait_state: int = 5):
        super().construct(RvData, None, max_wait_state)
        self.cnt = -1
    def generator(self, is_reset, simulator):
        if is_reset:
            return None
        self.cnt += 1
        if self.cnt == 256:
            self.cnt = 0
        return self.cnt

class Checker(RvSimSink):
    def construct(self, max_wait_state: int = 5):
        super().construct(None, max_wait_state)
        self.cnt = 0
    def checker(self, value, simulator):
        assert(value.data == self.cnt)
        self.cnt += 1
        if self.cnt == 256:
            self.cnt = 0


def test_gen_chk(mode: str = "rtl"):
    class top(Module):
        clk = ClkPort()
        rst = RstPort()

        def body(self):
            self.data = Wire(RvData)
            self.checker_module = Checker()
            self.generator = Generator()
            self.data <<= self.generator.output_port
            self.checker_module.input_port <<= self.data

        def simulate(self) -> TSimEvent:
            def clk() -> int:
                yield 10
                self.clk <<= ~self.clk & self.clk
                yield 10
                self.clk <<= ~self.clk
                yield 0

            print("Simulation started")

            self.rst <<= 1
            self.clk <<= 1
            yield 10
            for i in range(5):
                yield from clk()
            self.rst <<= 0
            for i in range(500):
                yield from clk()
            now = yield 10
            print(f"Done at {now}")

    if mode == "rtl":
        test.rtl_generation(top, inspect.currentframe().f_code.co_name)
    else:
        test.simulation(top, inspect.currentframe().f_code.co_name)


def test_forward_buf(mode: str = "rtl"):
    class top(Module):
        in1 = Input(RvData)
        out1 = Output(RvData)
        clk = ClkPort()
        rst = RstPort()

        def body(self):
            fb = ForwardBuf()
            fb.input_port <<= self.in1
            self.out1 <<= fb.output_port

    class sim_top(Module):
        clk = ClkPort()
        rst = RstPort()
        def body(self):
            self.data = Wire(RvData)
            self.checker_module = Checker()
            self.generator = Generator()
            self.data <<= self.generator.output_port
            dut = top()
            dut.rst <<= self.rst
            dut.clk <<= self.clk
            self.checker_module.input_port <<= dut(self.data)

        def simulate(self) -> TSimEvent:
            def clk() -> int:
                yield 10
                self.clk <<= ~self.clk & self.clk
                yield 10
                self.clk <<= ~self.clk
                yield 0

            print("Simulation started")

            self.rst <<= 1
            self.clk <<= 1
            yield 10
            for i in range(5):
                yield from clk()
            self.rst <<= 0
            for i in range(500):
                yield from clk()
            now = yield 10
            print(f"Done at {now}")

    if mode == "rtl":
        test.rtl_generation(top, inspect.currentframe().f_code.co_name)
    else:
        test.simulation(sim_top, inspect.currentframe().f_code.co_name)

def test_reverse_buf(mode: str = "rtl"):
    class top(Module):
        in1 = Input(RvData)
        out1 = Output(RvData)
        clk = ClkPort()
        rst = RstPort()

        def body(self):
            self.out1 <<= ReverseBuf(self.in1)

    class sim_top(Module):
        clk = ClkPort()
        rst = RstPort()
        def body(self):
            self.data = Wire(RvData)
            self.checker_module = Checker()
            self.generator = Generator()
            self.data <<= self.generator.output_port
            dut = top()
            dut.rst <<= self.rst
            dut.clk <<= self.clk
            self.checker_module.input_port <<= dut(self.data)

        def simulate(self) -> TSimEvent:
            def clk() -> int:
                yield 10
                self.clk <<= ~self.clk & self.clk
                yield 10
                self.clk <<= ~self.clk
                yield 0

            print("Simulation started")

            self.rst <<= 1
            self.clk <<= 1
            yield 10
            for i in range(5):
                yield from clk()
            self.rst <<= 0
            for i in range(500):
                yield from clk()
            now = yield 10
            print(f"Done at {now}")

    if mode == "rtl":
        test.rtl_generation(top, inspect.currentframe().f_code.co_name)
    else:
        test.simulation(sim_top, inspect.currentframe().f_code.co_name)


def _rv_contract_sim(test_name: str, make_dut: Callable, max_held: int, in_ready_registered: bool = False, zero_latency: bool = False, sink_waits: bool = False, min_transfers: int = 500):
    """
    Drives a ready/valid buffer directly with random traffic and checks, every cycle:
    - output valid and data don't depend on output ready (both values of ready are tried within the cycle), and stay the same until the transfer;
    - every accepted item comes out exactly once, in order;
    - it never holds more than max_held items;
    - with in_ready_registered, input ready doesn't depend on output ready in the same cycle;
    - with zero_latency, an item accepted while the buffer is empty is on the output in the same cycle.
    With sink_waits, output ready is only 1 if output valid is: sinks are allowed to do that.
    """
    class top(Module):
        in1 = Input(RvData)
        out1 = Output(RvData)
        clk = ClkPort()
        rst = RstPort()

        def body(self):
            self.out1 <<= make_dut(self.in1)

        def simulate(self) -> TSimEvent:
            from random import Random
            rnd = Random(1)
            def val(port):
                v = port.sim_value
                return None if v is None else int(v)

            self.rst <<= 1
            self.clk <<= 1
            self.in1.valid <<= 0
            self.in1.data <<= 0
            self.out1.ready <<= 0
            for i in range(4):
                yield 10
                self.clk <<= ~self.clk
            self.rst <<= 0
            yield 10
            self.clk <<= ~self.clk  # rising edge out of reset (clk is high after an even number of toggles)

            sent = []
            received = []
            next_data = 0
            transfers = 0
            waiting = None
            in_valid = False
            for cycle in range(2000):
                yield 1  # just past the rising edge
                # Phases of mostly-stalled and mostly-free output, so the buffer fills and drains
                stall = (cycle // 50) % 3 == 1
                in_valid = in_valid or rnd.random() < 0.7 # An item stays there until it's accepted
                self.in1.valid <<= int(in_valid)
                self.in1.data <<= next_data
                samples = []
                in_ready_samples = []
                for ready in (0, 1):
                    self.out1.ready <<= ready
                    yield 1
                    samples.append((val(self.out1.valid), val(self.out1.data) if val(self.out1.valid) else None))
                    in_ready_samples.append(val(self.in1.ready))
                assert samples[0] == samples[1], f"cycle {cycle}: output depends on ready: {samples}"
                out_ready = int(rnd.random() < (0.1 if stall else 0.6))
                if sink_waits:
                    out_ready &= samples[0][0]
                self.out1.ready <<= out_ready
                yield 1
                assert waiting in (None, samples[0]), f"cycle {cycle}: the output changed from {waiting} to {samples[0]} without a transfer"
                waiting = samples[0] if samples[0][0] and not out_ready else None
                in_ready = val(self.in1.ready)
                if in_ready_registered:
                    assert in_ready_samples[0] == in_ready_samples[1], f"cycle {cycle}: input ready depends on output ready"
                out_valid = val(self.out1.valid)
                if zero_latency and in_valid and in_ready and len(sent) == len(received):
                    assert out_valid and val(self.out1.data) == next_data, f"cycle {cycle}: an item arriving at an empty buffer isn't on the output"
                if in_valid and in_ready:
                    sent.append(next_data)
                    next_data = (next_data + 1) & 0xff
                    in_valid = False
                if out_valid and out_ready:
                    received.append(val(self.out1.data))
                    transfers += 1
                yield 6  # falling edge at +9 from the rising one, rising at +19 (period 20)
                self.clk <<= ~self.clk
                yield 10
                self.clk <<= ~self.clk
                assert received == sent[:len(received)], f"cycle {cycle}: data mismatch {received[-4:]} vs {sent[:len(received)][-4:]}"
                assert len(sent) - len(received) <= max_held, f"cycle {cycle}: more than {max_held} items held"
            assert transfers > min_transfers, f"too few transfers: {transfers}"
            print(f"Transfers: {transfers}")

    test.simulation(top, test_name)


def test_reverse_buf_contract():
    _rv_contract_sim(inspect.currentframe().f_code.co_name, lambda i: ReverseBuf(i), max_held=1, in_ready_registered=True, zero_latency=True)

@pytest.mark.parametrize("make_dut, message", (
    (lambda: Fifo(-1), "can't be negative"),
    (lambda: ZeroDelayFifo(-1), "can't be negative"),
    (lambda: DelayLine(-1), "can't be negative"),
    (lambda: Pacer(0), "must be at least 1"),
))
def test_wrong_depth(make_dut, message):
    class top(Module):
        clk = ClkPort()
        rst = RstPort()
        data_in = Input(RvData)
        data_out = Output(RvData)
        def body(self):
            self.data_out <<= make_dut()(self.data_in)
    with pytest.raises(SyntaxErrorException) as exception:
        with Netlist().elaborate():
            top()
    assert message in " ".join(str(exception.value).split())

def test_stage_contract():
    """The state machine must stop in its last step until the output is ready. It used to do the same item again, with 'valid' set to 0."""
    class States(Enum):
        idle = 0
        one = 1
        two = 2

    class SampleStage(Module):
        data_in = Input(RvData)
        data_out = Output(RvData)
        clk = ClkPort()
        rst = RstPort()
        def body(self):
            self.stage = Stage()
            self.stage.input_port <<= self.data_in
            self.stage.reset_value <<= States.idle
            self.stage.idle_state <<= States.idle
            stage_input = Wire(self.data_in.get_data_member_type())
            stage_input <<= self.stage.stage_input
            self.stage.stage_output <<= stage_input
            # Every fourth item is done in a single step
            self.stage.add_transition(States.idle, stage_input.data[1:0] != 0, States.one)
            self.stage.add_transition(States.one, 1, States.two)
            self.stage.add_transition(States.two, 1, States.idle)
            self.data_out.valid <<= self.stage.output_valid
            self.data_out.data <<= stage_input.data
            self.stage.output_ready <<= self.data_out.ready

    for sink_waits in (False, True):
        _rv_contract_sim(inspect.currentframe().f_code.co_name, lambda i: SampleStage()(i), max_held=1, sink_waits=sink_waits, min_transfers=300)

@pytest.mark.parametrize("make_dut, max_held", (
    (lambda: ForwardBuf(), 1), (lambda: ReverseBuf(), 1), (lambda: Fifo(1), 1), (lambda: Fifo(3), 3), (lambda: ZeroDelayFifo(2), 2), (lambda: DelayLine(2), 2)
), ids=("forward_buf", "reverse_buf", "fifo_1", "fifo_3", "zero_delay_fifo", "delay_line"))
def test_sink_waits_for_valid(make_dut, max_held):
    """There used to be a deadlock in ReverseBuf: it was waiting for the sink to be ready"""
    _rv_contract_sim(inspect.currentframe().f_code.co_name, lambda i: make_dut()(i), max_held=max_held, sink_waits=True)


def test_zero_delay_fifo_contract():
    for depth in (0, 1, 2, 4):
        _rv_contract_sim(f"{inspect.currentframe().f_code.co_name}_{depth}", lambda i: ZeroDelayFifo(depth)(i), max_held=depth, zero_latency=True)


@pytest.mark.parametrize("depth", (1, 2, 5))
@pytest.mark.parametrize("fifo_class", (Fifo, ZeroDelayFifo))
def test_fifo_clear(fifo_class, depth: int):
    """
    Nothing that was in the FIFO is left after a clear, and it works normally from then on
    """
    class Data(ReadyValid):
        data = Unsigned(8)

    received = []

    class top(Module):
        clk = ClkPort()
        rst = RstPort()
        clear = Input(logic)
        i = Input(Data)
        o = Output(Data)

        def body(self):
            self.dut = fifo_class(depth)
            self.dut.input_port <<= self.i
            self.dut.clear <<= self.clear
            self.o <<= self.dut.output_port

        def simulate(self) -> TSimEvent:
            def cycle(*, data: Optional[int] = None, ready: int = 0, clear: int = 0, reset: int = 0):
                self.i.valid <<= data is not None
                self.i.data <<= data
                self.o.ready <<= ready
                self.clear <<= clear
                self.rst <<= reset
                yield 5
                if ready and self.o.valid.sim_value:
                    received.append(self.o.data.sim_value)
                self.clk <<= 1
                yield 5
                self.clk <<= 0
            self.clk <<= 0
            yield from cycle(reset=1)
            for stored in range(1, depth + 1):
                for idx in range(stored):
                    yield from cycle(data=100 + idx)
                assert self.o.valid.sim_value == 1
                yield from cycle(clear=1)
                yield 1
                assert self.o.valid.sim_value == 0
                assert self.i.ready.sim_value == 1
                for idx in range(depth):
                    yield from cycle(data=stored * 10 + idx)
                for _ in range(depth + 1):
                    yield from cycle(ready=1)
                assert received == [stored * 10 + idx for idx in range(depth)]
                received.clear()
            received.append("done")

    with Netlist().elaborate() as netlist:
        top()
    netlist.simulate(False)
    assert received == ["done"]

class _FifoFlagsTop(Module):
    """
    Base class for testing almost_full and almost_empty
    """
    clk = ClkPort()
    rst = RstPort()
    clear = Input(logic)
    i = Input(RvData)
    o = Output(RvData)

    def create_fifo(self) -> Module: raise NotImplementedError

    def body(self):
        self.dut = self.create_fifo()
        self.dut.input_port <<= self.i
        self.dut.clear <<= self.clear
        self.o <<= self.dut.output_port

@pytest.mark.parametrize("flag_logic", FifoFlagLogic)
@pytest.mark.parametrize("fifo_class", (Fifo, ZeroDelayFifo))
@pytest.mark.parametrize("depth, almost_full, almost_empty", (
    (2, 0, 0), (2, 1, 1), (3, 1, 1), (3, 2, 2), (4, 1, 2), (4, 3, 3), (10, 0, 0), (10, 2, 3), (10, 9, 9), (16, 4, 1), (16, 15, 15), (10, 3, None), (16, None, 3),
))
def test_fifo_flags(depth: int, almost_full: Optional[int], almost_empty: Optional[int], fifo_class, flag_logic):
    """
    Compares the FIFO with a list in every cycle, with random traffic and sometimes a clear
    """
    counts = set()

    class top(_FifoFlagsTop):
        def create_fifo(self):
            return fifo_class(depth, almost_full=almost_full, almost_empty=almost_empty, flag_logic=flag_logic)

        def simulate(self) -> TSimEvent:
            rnd = Random(depth)
            stored = []
            self.clk <<= 0
            self.rst <<= 1
            self.clear <<= 0
            self.i.valid <<= 0
            self.o.ready <<= 0
            yield 5
            self.clk <<= 1
            yield 5
            self.clk <<= 0
            self.rst <<= 0
            for cycle in range(1500):
                # Fills up, stays in the middle, then gets empty
                valid_chance, ready_chance = ((0.9, 0.2), (0.5, 0.5), (0.2, 0.9))[(cycle // 75) % 3]
                valid, ready, clear = rnd.random() < valid_chance, rnd.random() < ready_chance, rnd.random() < 0.01
                data = cycle % 256
                self.i.valid <<= valid
                self.i.data <<= data
                self.o.ready <<= ready
                self.clear <<= clear
                yield 5
                count = len(stored)
                counts.add(count)
                assert self.i.ready.sim_value == (count < depth)
                shows_input = fifo_class is ZeroDelayFifo and count == 0 and valid and not clear
                assert self.o.valid.sim_value == (count > 0 or shows_input)
                if self.o.valid.sim_value:
                    assert self.o.data.sim_value == (stored[0] if count > 0 else data)
                if almost_full is not None:
                    assert self.dut.almost_full.sim_value == (depth - count <= almost_full)
                if almost_empty is not None:
                    assert self.dut.almost_empty.sim_value == (count <= almost_empty)
                if ready and count > 0:
                    stored.pop(0)
                if valid and count < depth and not (shows_input and ready):
                    stored.append(data)
                if clear:
                    stored.clear()
                self.clk <<= 1
                yield 5
                self.clk <<= 0

    with Netlist().elaborate() as netlist:
        top()
    netlist.simulate(False)
    assert counts == set(range(depth + 1))

def test_fifo_flags_are_optional():
    class top(_FifoFlagsTop):
        def create_fifo(self):
            return Fifo(4, almost_empty=1)
    with Netlist().elaborate() as netlist:
        inst = top()
    assert "almost_empty" in inst.dut.get_ports()
    assert "almost_full" not in inst.dut.get_ports()

@pytest.mark.parametrize("args, message", (
    ({"depth": 4, "almost_full": 4}, "Fifo almost_full must be between 0 and 3 for a depth of 4. It is 4"),
    ({"depth": 4, "almost_empty": -1}, "Fifo almost_empty must be between 0 and 3 for a depth of 4. It is -1"),
    ({"depth": 4, "almost_full": 1.5}, "Fifo almost_full must be an integer"),
    ({"depth": 1, "almost_full": 0}, "Fifo almost_full is only supported if the depth is at least 2"),
    ({"depth": 0, "almost_empty": 0}, "Fifo almost_empty is only supported if the depth is at least 2"),
    ({"depth": 4, "almost_full": 1, "flag_logic": "counter"}, "Fifo flag_logic must be a FifoFlagLogic, not counter"),
))
@pytest.mark.parametrize("fifo_class", (Fifo, ZeroDelayFifo))
def test_fifo_invalid_flags(fifo_class, args, message: str):
    class top(_FifoFlagsTop):
        def create_fifo(self):
            return fifo_class(**args)
    with pytest.raises(SyntaxErrorException) as error:
        with Netlist().elaborate():
            top()
    assert message in " ".join(str(error.value).split())

class _CdcFifoTop(Module):
    """
    Base class for testing CdcFifo
    """
    clk_a = Input(logic)
    rst_a = Input(logic)
    clk_b = Input(logic)
    rst_b = Input(logic)
    i = Input(RvData)
    o = Output(RvData)

    def create_fifo(self) -> Module:
        return CdcFifo(8)

    def body(self):
        self.dut = self.create_fifo()
        self.dut.input_port <<= self.i
        self.dut.input_clock_port <<= self.clk_a
        self.dut.input_reset_port <<= self.rst_a
        self.dut.output_clock_port <<= self.clk_b
        self.dut.output_reset_port <<= self.rst_b
        self.o <<= self.dut.output_port

def test_cdc_fifo():
    class top(_CdcFifoTop):
        almost_full = Output(logic)
        almost_empty = Output(logic)
        def create_fifo(self):
            return CdcFifo(16, almost_full=2, almost_empty=1, sync_stages=3)
        def body(self):
            super().body()
            self.almost_full <<= self.dut.almost_full
            self.almost_empty <<= self.dut.almost_empty
    test.rtl_generation(top, inspect.currentframe().f_code.co_name)

@pytest.mark.parametrize("depth, sync_stages, almost_full, almost_empty", ((2, 2, 1, 1), (4, 2, 0, 0), (8, 2, 2, 1), (8, 3, 7, 7), (16, 2, 3, 4)))
@pytest.mark.parametrize("period_a, period_b", ((100, 100), (100, 110), (110, 100), (100, 370), (370, 100)))
def test_cdc_fifo_sim(period_a: int, period_b: int, depth: int, sync_stages: int, almost_full: int, almost_empty: int):
    """
    Compares the FIFO with a model after every edge, with random traffic and jitter on both clocks, and with resets in between
    """
    item_counts = set()
    pop_count = 0

    class top(_CdcFifoTop):
        def create_fifo(self):
            return CdcFifo(depth, almost_full=almost_full, almost_empty=almost_empty, sync_stages=sync_stages)

        def simulate(self) -> TSimEvent:
            nonlocal pop_count
            rnd = Random(depth)
            now = 0
            next_edge = {"a": 100, "b": 102}
            clocks = {"a": self.clk_a, "b": self.clk_b}
            periods = {"a": period_a, "b": period_b}

            def edge():
                """ Creates the next clock edge and returns which clock it was. The two never have an edge at the same time """
                nonlocal now
                clock = min(next_edge, key=next_edge.get)
                yield next_edge[clock] - now
                before = (self.i.ready.sim_value, self.o.valid.sim_value, self.o.data.sim_value)
                clk = clocks[clock]
                clk <<= 1
                yield 1
                clk <<= 0
                now = next_edge[clock] + 1
                next_edge[clock] += (periods[clock] + rnd.randint(-10, 10)) // 4 * 4
                return clock, before

            def check(clock):
                if clock == "a":
                    assert self.i.ready.sim_value == (pushes - pops_seen < depth)
                    assert self.dut.almost_full.sim_value == (depth - (pushes - pops_seen) <= almost_full)
                else:
                    assert self.o.valid.sim_value == (pushes_seen > pops)
                    assert self.dut.almost_empty.sim_value == (pushes_seen - pops <= almost_empty)
                # Whatever the delays are, these must always be true
                assert len(stored) <= depth
                assert self.dut.almost_full.sim_value or depth - len(stored) > almost_full
                assert self.dut.almost_empty.sim_value or len(stored) > almost_empty

            for clk in clocks.values():
                clk <<= 0
            for round in range(6):
                # Both sides go into reset, and leave it in a random order. The FIFO still has items from the last round.
                valid = ready = 0
                self.i.valid <<= 0
                self.o.ready <<= 0
                self.rst_a <<= 1
                self.rst_b <<= 1
                edge_counts = {"a": 0, "b": 0}
                while min(edge_counts.values()) < 2:
                    clock, _ = yield from edge()
                    edge_counts[clock] += 1
                in_reset = {"a": rnd.randint(0, 8), "b": rnd.randint(0, 8)} # The number of edges to stay in reset for
                in_reset[rnd.choice("ab")] = 0
                self.rst_a <<= in_reset["a"] > 0
                self.rst_b <<= in_reset["b"] > 0
                stored = []
                pushes = pops = pushes_seen = pops_seen = 0
                push_stages, pop_stages = [0] * sync_stages, [0] * sync_stages # What's in the registers of the other side

                for step in range(800):
                    valid_chance, ready_chance = ((0.9, 0.1), (1, 1), (0.1, 0.9), (0.7, 0.7))[(step // 100) % 4]
                    clock, (was_ready, was_valid, was_data) = yield from edge()
                    if clock == "a":
                        if in_reset["a"] == 0:
                            if valid and was_ready:
                                stored.append(data)
                                pushes += 1
                            pops_seen = pop_stages.pop(0)
                            pop_stages.append(pops)
                        check("a")
                        in_reset["a"] = max(in_reset["a"] - 1, 0)
                        self.rst_a <<= in_reset["a"] > 0
                        # Right after the edge, so that there are edges of the other clock before this gets registered
                        valid = int(in_reset["a"] == 0 and rnd.random() < valid_chance)
                        data = rnd.randint(0, 255)
                        self.i.valid <<= valid
                        self.i.data <<= data
                    else:
                        if in_reset["b"] == 0:
                            if ready and was_valid:
                                assert was_data == stored.pop(0)
                                pops += 1
                            pushes_seen = push_stages.pop(0)
                            push_stages.append(pushes)
                        check("b")
                        in_reset["b"] = max(in_reset["b"] - 1, 0)
                        self.rst_b <<= in_reset["b"] > 0
                        ready = int(in_reset["b"] == 0 and rnd.random() < ready_chance)
                        self.o.ready <<= ready
                    item_counts.add(len(stored))
                pop_count += pops

    with Netlist().elaborate() as netlist:
        top()
    netlist.simulate(False)
    assert {0, depth} <= item_counts
    assert pop_count > 6 * depth # Enough to wrap around in every round

@pytest.mark.parametrize("sync_stages", (2, 3))
def test_cdc_fifo_throughput(sync_stages: int):
    """
    An item in every cycle, if the FIFO is large enough
    """
    valids = []

    class top(_CdcFifoTop):
        def create_fifo(self):
            return CdcFifo(8 * (sync_stages - 1), sync_stages=sync_stages)
        def simulate(self) -> TSimEvent:
            for port, value in ((self.clk_a, 0), (self.clk_b, 0), (self.rst_a, 1), (self.rst_b, 1), (self.i.valid, 1), (self.i.data, 0), (self.o.ready, 1)):
                port <<= value
            for cycle in range(200):
                if cycle == 4:
                    self.rst_a <<= 0
                    self.rst_b <<= 0
                yield 5
                self.clk_a <<= 1
                self.clk_b <<= 1
                yield 5
                self.clk_a <<= 0
                self.clk_b <<= 0
                valids.append(self.o.valid.sim_value)

    with Netlist().elaborate() as netlist:
        top()
    netlist.simulate(False)
    assert valids[:4 + sync_stages + 1] == [0] * (4 + sync_stages + 1)
    assert valids[4 + sync_stages + 1:] == [1] * (200 - 4 - sync_stages - 1)

@pytest.mark.parametrize("args, message", (
    ({"depth": 0}, "CdcFifo depth must be a power of two and at least 2. It is 0"),
    ({"depth": 1}, "CdcFifo depth must be a power of two and at least 2. It is 1"),
    ({"depth": 10}, "CdcFifo depth must be a power of two and at least 2. It is 10"),
    ({"depth": 8, "almost_full": 8}, "Fifo almost_full must be between 0 and 7 for a depth of 8. It is 8"),
    ({"depth": 8, "sync_stages": 1}, "CdcReg needs at least 2 stages"),
))
def test_cdc_fifo_invalid_args(args, message: str):
    class top(_CdcFifoTop):
        def create_fifo(self):
            return CdcFifo(**args)
    with pytest.raises(SyntaxErrorException) as error:
        with Netlist().elaborate():
            top()
    assert message in " ".join(str(error.value).split())

@pytest.mark.parametrize("missing", ("input_clock_port", "output_clock_port", "input_reset_port", "output_reset_port"))
def test_cdc_fifo_missing_connection(missing: str):
    """
    The 'clk' and 'rst' of the enclosing module must not be used for any of them
    """
    class top(Module):
        clk = ClkPort()
        rst = RstPort()
        i = Input(RvData)
        o = Output(RvData)
        def body(self):
            fifo = CdcFifo(8)
            fifo.input_port <<= self.i
            for name, source in (("input_clock_port", self.clk), ("output_clock_port", self.clk), ("input_reset_port", self.rst), ("output_reset_port", self.rst)):
                if name != missing:
                    port = getattr(fifo, name)
                    port <<= source
            self.o <<= fifo.output_port
    with pytest.raises(SyntaxErrorException) as error:
        with Netlist().elaborate():
            top()
    message = " ".join(str(error.value).split())
    assert "Can't auto-connect port" in message and missing in message

class _CdcData(ReadyValid):
    data = Unsigned(16)

class _CdcFifoClearTop(Module):
    """
    Base class for testing the clear of CdcFifo. The data is wide enough to give a different number to each item.
    """
    clk_a = Input(logic)
    rst_a = Input(logic)
    clk_b = Input(logic)
    rst_b = Input(logic)
    i = Input(_CdcData)
    o = Output(_CdcData)
    clear = Input(logic)

    def create_fifo(self) -> Module: raise NotImplementedError

    def body(self):
        self.dut = self.create_fifo()
        self.dut.input_port <<= self.i
        self.dut.input_clock_port <<= self.clk_a
        self.dut.input_reset_port <<= self.rst_a
        self.dut.output_clock_port <<= self.clk_b
        self.dut.output_reset_port <<= self.rst_b
        self.dut.clear <<= self.clear
        self.o <<= self.dut.output_port

def test_cdc_fifo_clear():
    class top(_CdcFifoClearTop):
        almost_full = Output(logic)
        almost_empty = Output(logic)
        def create_fifo(self):
            return CdcFifo(8, almost_full=2, almost_empty=1)
        def body(self):
            super().body()
            self.almost_full <<= self.dut.almost_full
            self.almost_empty <<= self.dut.almost_empty
    test.rtl_generation(top, inspect.currentframe().f_code.co_name)

def _create_skewed_cdc_reg(period_a: int, period_b: int, jitter: int) -> type:
    """
    Creates a replacement for CdcReg, where each bit arrives with its own random delay of almost a cycle of the source clock.
    """
    class SkewedCdcReg(GenericModule):
        input_port = Input()
        output_port = Output()
        clock_port = ClkPort()
        reset_port = RstPort()

        def construct(self, stages: int):
            self.stages = stages

        def body(self):
            self.output_port.set_net_type(self.input_port.get_net_type())

        def simulate(self, simulator) -> TSimEvent:
            rnd = Random(self.input_port.get_net_type().length)
            values = [0] * self.stages
            current = arrived = 0
            arrivals = [] # Time, bit
            last_edge = None
            max_delay = 0
            self.output_port <<= 0
            while True:
                yield (self.input_port, self.clock_port)
                value = self.input_port.sim_value or 0
                for bit in range(value.bit_length() + current.bit_length()):
                    if (value ^ current) >> bit & 1:
                        arrivals.append((simulator.now + rnd.choice((0, rnd.random(), 1)) * max_delay, bit))
                current = value
                if self.clock_port.get_sim_edge() == EdgeType.Positive:
                    if last_edge is not None:
                        # The source clock is the one that's not ours. If we can't tell, take the shorter one.
                        period = simulator.now - last_edge
                        max_delay = min(other for own, other in ((period_a, period_b), (period_b, period_a)) if abs(period - own) <= jitter) - jitter - 1
                    last_edge = simulator.now
                    for _, bit in filter(lambda arrival: arrival[0] < simulator.now, arrivals):
                        arrived ^= 1 << bit
                    arrivals = [arrival for arrival in arrivals if arrival[0] >= simulator.now]
                    values = [0] * self.stages if self.reset_port.sim_value else [arrived] + values[:-1]
                    self.output_port <<= values[-1]
    return SkewedCdcReg

@pytest.mark.parametrize("skewed", (False, True))
@pytest.mark.parametrize("depth, sync_stages, almost_full, almost_empty", ((2, 2, 1, 1), (4, 3, 0, 0), (8, 2, 2, 1), (16, 2, 3, 4)))
@pytest.mark.parametrize("period_a, period_b", ((100, 100), (100, 110), (110, 100), (100, 370), (370, 100)))
def test_cdc_fifo_clear_sim(period_a: int, period_b: int, depth: int, sync_stages: int, almost_full: int, almost_empty: int, skewed: bool, monkeypatch):
    """
    The data is the number of the item. This way we can tell for each one if it's allowed to come out.
    """
    jitter = 12
    if skewed:
        import silicon.cdc, silicon.rv_buffers
        for module in (silicon.cdc, silicon.rv_buffers):
            monkeypatch.setattr(module, "CdcReg", _create_skewed_cdc_reg(period_a, period_b, jitter))
    max_items = 0
    clear_count = 0
    clears_in_progress = 0
    items_after_clear = 0

    class top(_CdcFifoClearTop):
        def create_fifo(self):
            return CdcFifo(depth, almost_full=almost_full, almost_empty=almost_empty, sync_stages=sync_stages)

        def simulate(self) -> TSimEvent:
            nonlocal max_items, clear_count, clears_in_progress, items_after_clear
            rnd = Random(depth)
            now = 0
            next_edge = {"a": 100, "b": 102}
            clocks = {"a": self.clk_a, "b": self.clk_b}
            resets = {"a": self.rst_a, "b": self.rst_b}
            periods = {"a": period_a, "b": period_b}
            for port in (self.clk_a, self.clk_b, self.i.valid, self.i.data, self.o.ready, self.clear):
                port <<= 0
            for reset in resets.values():
                reset <<= 1
            accepted = 0 # The number of the next item
            popped = 0 # The last item that came out + 1
            restart = 0 # The first item after the input side started again
            barrier = 0 # Nothing before this one is allowed to come out
            expected = 0 # The next item to come out, None after a clear
            valid = ready = clear = 0
            in_reset = {"a": 3, "b": 3}
            both_in_reset = {"a": 0, "b": 0}
            after_clear = False
            for step in range(6000):
                clock = min(next_edge, key=next_edge.get)
                yield next_edge[clock] - now
                was_ready, was_valid, was_data = self.i.ready.sim_value, self.o.valid.sim_value, self.o.data.sim_value
                stopping = self.dut.clear_request_sync.output_port.sim_value
                in_progress = self.dut.clear_request_sync.input_port.sim_value or self.dut.clear_acknowledge_sync.output_port.sim_value
                clk = clocks[clock]
                clk <<= 1
                yield 1
                clk <<= 0
                now = next_edge[clock] + 1
                next_edge[clock] += (periods[clock] + rnd.randint(2 - jitter, jitter - 2)) // 4 * 4

                draining = step % 2000 >= 1700
                phase = (step // 300) % 3 # Fills up with hardly any clears, then more and more of them
                if clock == "a":
                    if not in_reset["a"]:
                        if valid and was_ready:
                            accepted += 1
                        if stopping:
                            restart = accepted
                            assert self.i.ready.sim_value == 0
                            assert self.dut.almost_full.sim_value == 1
                    valid = int(not draining and rnd.random() < (0.95, 0.3, 1)[phase])
                    self.i.valid <<= valid
                    self.i.data <<= accepted
                else:
                    if not in_reset["b"]:
                        if ready and was_valid:
                            if expected is None:
                                # Everything that arrived since the input side started again has to come out
                                expected = restart
                                items_after_clear += 1
                            assert was_data == expected
                            assert was_data >= barrier
                            expected += 1
                            popped = expected
                        if clear:
                            barrier = accepted
                            expected = None
                            clear_count += 1
                            clears_in_progress += bool(in_progress)
                            assert self.o.valid.sim_value == 0
                    ready = int(draining or rnd.random() < (0.1, 0.9, 1)[phase])
                    clear = int(not draining and rnd.random() < (0.7 if clear else (0.003, 0.05, 0.1)[phase]))
                    self.o.ready <<= ready
                    self.clear <<= clear

                # Both sides go into reset at the same time sometimes, whatever they are doing, and leave it in a random order
                if step % 2000 == 1200:
                    in_reset = {"a": rnd.randint(3, 8), "b": rnd.randint(3, 8)}
                    both_in_reset = {"a": 0, "b": 0}
                elif in_reset[clock]:
                    both_in_reset[clock] += 1
                    if min(both_in_reset.values()) >= 2:
                        in_reset[clock] = max(in_reset[clock] - 1, 0)
                for name, reset in resets.items():
                    reset <<= in_reset[name] > 0
                if in_reset["a"]:
                    valid = 0
                    self.i.valid <<= 0
                if in_reset["b"]:
                    ready = clear = 0
                    self.o.ready <<= 0
                    self.clear <<= 0
                if min(both_in_reset.values()) < 2:
                    # Everything gets lost
                    restart = popped = barrier = expected = accepted
                    continue

                # Whatever the delays are, these must always be true
                item_count = accepted - max(restart, popped)
                max_items = max(max_items, item_count)
                assert item_count <= depth
                assert self.dut.almost_full.sim_value or depth - item_count > almost_full
                if expected is None and clear_count and self.o.valid.sim_value == 0:
                    assert self.dut.almost_empty.sim_value
                assert self.dut.almost_empty.sim_value or accepted - (restart if expected is None else expected) > almost_empty
                if step % 2000 == 1999:
                    # Everything had enough time to get out
                    assert self.i.ready.sim_value == 1 and self.o.valid.sim_value == 0
                    assert popped == accepted or (expected is None and restart == accepted)

    with Netlist().elaborate() as netlist:
        top()
    netlist.simulate(False)
    assert max_items == depth
    assert clear_count > 40 and clears_in_progress > 10 and items_after_clear > 10

@pytest.mark.parametrize("sync_stages", (2, 3))
def test_cdc_fifo_clear_time(sync_stages: int):
    """
    The time it takes to clear a full FIFO doesn't depend on its depth
    """
    def measure(depth: int) -> Tuple[int, int]:
        ready_low = []
        valid_low = []
        class top(_CdcFifoClearTop):
            def create_fifo(self):
                return CdcFifo(depth, sync_stages=sync_stages)
            def simulate(self) -> TSimEvent:
                for port, value in ((self.clk_a, 0), (self.clk_b, 0), (self.rst_a, 1), (self.rst_b, 1), (self.i.valid, 1), (self.i.data, 0), (self.o.ready, 0), (self.clear, 0)):
                    port <<= value
                for cycle in range(depth + 100):
                    if cycle == 4:
                        self.rst_a <<= 0
                        self.rst_b <<= 0
                    clear_cycle = cycle - depth - 30
                    if clear_cycle == 0:
                        assert self.i.ready.sim_value == 0 and self.o.valid.sim_value == 1
                    self.clear <<= clear_cycle == 0
                    yield 5
                    self.clk_a <<= 1
                    yield 1
                    self.clk_b <<= 1
                    yield 4
                    self.clk_a <<= 0
                    self.clk_b <<= 0
                    if clear_cycle >= 0:
                        ready_low.append(self.i.ready.sim_value == 0)
                        valid_low.append(self.o.valid.sim_value == 0)
        with Netlist().elaborate() as netlist:
            top()
        netlist.simulate(False)
        return ready_low.index(False), valid_low.index(False)
    times = measure(16)
    assert times == measure(128)
    # Three trips to the other side until 'ready' is back, one more for the first item
    assert times[0] <= 3 * (sync_stages + 1) + 2
    assert times[1] <= 4 * (sync_stages + 1) + 3

def test_fifo(mode: str = "rtl"):
    class top(Module):
        in1 = Input(RvData)
        out1 = Output(RvData)
        clk = ClkPort()
        rst = RstPort()

        def body(self):
            dut = Fifo(depth=10)
            self.out1 <<= dut(self.in1)

    class sim_top(Module):
        clk = ClkPort()
        rst = RstPort()
        def body(self):
            self.data = Wire(RvData)
            self.checker_module = Checker()
            self.generator = Generator()
            self.data <<= self.generator.output_port
            dut = top()
            dut.rst <<= self.rst
            dut.clk <<= self.clk
            self.checker_module.input_port <<= dut(self.data)

        def simulate(self) -> TSimEvent:
            def clk() -> int:
                yield 10
                self.clk <<= ~self.clk & self.clk
                yield 10
                self.clk <<= ~self.clk
                yield 0

            print("Simulation started")

            self.generator.max_wait_state = 10
            self.checker_module.max_wait_state = 2
            self.rst <<= 1
            self.clk <<= 1
            yield 10
            for i in range(5):
                yield from clk()
            self.rst <<= 0
            for i in range(500):
                yield from clk()
            self.generator.max_wait_state = 5
            self.checker_module.max_wait_state = 5
            for i in range(500):
                yield from clk()
            self.generator.max_wait_state = 2
            self.checker_module.max_wait_state = 10
            for i in range(500):
                yield from clk()
            now = yield 10
            print(f"Done at {now}")

    if mode == "rtl":
        test.rtl_generation(top, inspect.currentframe().f_code.co_name)
    else:
        test.simulation(sim_top, inspect.currentframe().f_code.co_name, add_unnamed_scopes=True)

def test_zero_delay_fifo(mode: str = "rtl"):
    class top(Module):
        in1 = Input(RvData)
        out1 = Output(RvData)
        clk = ClkPort()
        rst = RstPort()

        def body(self):
            dut = ZeroDelayFifo(depth=10)
            self.out1 <<= dut(self.in1)

    class sim_top(Module):
        clk = ClkPort()
        rst = RstPort()
        def body(self):
            self.data = Wire(RvData)
            self.checker_module = Checker()
            self.generator = Generator()
            self.data <<= self.generator.output_port
            dut = top()
            dut.rst <<= self.rst
            dut.clk <<= self.clk
            self.checker_module.input_port <<= dut(self.data)

        def simulate(self) -> TSimEvent:
            def clk() -> int:
                yield 10
                self.clk <<= ~self.clk & self.clk
                yield 10
                self.clk <<= ~self.clk
                yield 0

            print("Simulation started")

            self.generator.max_wait_state = 10
            self.checker_module.max_wait_state = 2
            self.rst <<= 1
            self.clk <<= 1
            yield 10
            for i in range(5):
                yield from clk()
            self.rst <<= 0
            for i in range(500):
                yield from clk()
            self.generator.max_wait_state = 5
            self.checker_module.max_wait_state = 5
            for i in range(500):
                yield from clk()
            self.generator.max_wait_state = 2
            self.checker_module.max_wait_state = 10
            for i in range(500):
                yield from clk()
            now = yield 10
            print(f"Done at {now}")

    if mode == "rtl":
        test.rtl_generation(top, inspect.currentframe().f_code.co_name)
    else:
        test.simulation(sim_top, inspect.currentframe().f_code.co_name, add_unnamed_scopes=True)


def test_delay_line(mode: str = "rtl"):
    class top(Module):
        in1 = Input(RvData)
        out1 = Output(RvData)
        clk = ClkPort()
        rst = RstPort()

        def body(self):
            dut = DelayLine(depth=5)
            self.out1 <<= dut(self.in1)

    class sim_top(Module):
        clk = ClkPort()
        rst = RstPort()
        def body(self):
            self.data = Wire(RvData)
            self.checker_module = Checker()
            self.generator = Generator()
            self.data <<= self.generator.output_port
            dut = top()
            dut.rst <<= self.rst
            dut.clk <<= self.clk
            self.checker_module.input_port <<= dut(self.data)

        def simulate(self) -> TSimEvent:
            def clk() -> int:
                yield 10
                self.clk <<= ~self.clk & self.clk
                yield 10
                self.clk <<= ~self.clk
                yield 0

            print("Simulation started")

            self.rst <<= 1
            self.clk <<= 1
            yield 10
            for i in range(5):
                yield from clk()
            self.rst <<= 0

            self.generator.max_wait_state = 10
            self.checker_module.max_wait_state = 2
            for i in range(100):
                yield from clk()
            self.generator.max_wait_state = 0
            self.checker_module.max_wait_state = 0
            for i in range(100):
                yield from clk()
            self.generator.max_wait_state = 2
            self.checker_module.max_wait_state = 10
            for i in range(100):
                yield from clk()
            now = yield 10
            print(f"Done at {now}")

    if mode == "rtl":
        test.rtl_generation(top, inspect.currentframe().f_code.co_name)
    else:
        test.simulation(sim_top, inspect.currentframe().f_code.co_name, add_unnamed_scopes=True)



def test_pacer(mode: str = "rtl"):
    class top(Module):
        in1 = Input(RvData)
        out1 = Output(RvData)
        clk = ClkPort()
        rst = RstPort()

        def body(self):
            dut = Pacer(3)
            self.out1 <<= dut(self.in1)

    class sim_top(Module):
        clk = ClkPort()
        rst = RstPort()
        def body(self):
            self.data = Wire(RvData)
            self.checker_module = Checker()
            self.generator = Generator()
            self.data <<= self.generator.output_port
            dut = top()
            dut.rst <<= self.rst
            dut.clk <<= self.clk
            self.checker_module.input_port <<= dut(self.data)

        def simulate(self) -> TSimEvent:
            def clk() -> int:
                yield 10
                self.clk <<= ~self.clk & self.clk
                yield 10
                self.clk <<= ~self.clk
                yield 0

            print("Simulation started")

            self.rst <<= 1
            self.clk <<= 1
            yield 10
            for i in range(5):
                yield from clk()
            self.rst <<= 0

            self.generator.max_wait_state = 1
            self.checker_module.max_wait_state = 1
            for i in range(500):
                yield from clk()
            self.generator.max_wait_state = 2
            self.checker_module.max_wait_state = 5
            for i in range(500):
                yield from clk()
            self.generator.max_wait_state = 5
            self.checker_module.max_wait_state = 2
            for i in range(500):
                yield from clk()
            now = yield 10
            print(f"Done at {now}")

    if mode == "rtl":
        test.rtl_generation(top, inspect.currentframe().f_code.co_name)
    else:
        test.simulation(sim_top, inspect.currentframe().f_code.co_name, add_unnamed_scopes=True)

def test_stage(mode: str = "sim"):
    class top(Module):
        in1 = Input(RvData)
        out1 = Output(RvData)
        clk = ClkPort()
        rst = RstPort()

        class SampleStage(Module):
            in1 = Input(RvData)
            out1 = Output(RvData)
            clk = ClkPort()
            rst = RstPort()

            def body(self):
                stage = Stage()

                class States(Enum):
                    idle = 0
                    one = 1
                    two = 2
                    three = 3
                    four = 4

                stage.input_port    <<= self.in1
                stage.reset_value   <<= States.idle
                stage.idle_state    <<= States.idle

                stage_input = Wire(self.in1.get_data_member_type())
                stage_input <<= stage.stage_input

                count = stage_input.data[1:0]

                stage.add_transition(States.idle, count == 0, States.idle)
                stage.add_transition(States.idle, count == 1, States.one)
                stage.add_transition(States.idle, count == 2, States.two)
                stage.add_transition(States.idle, count == 3, States.three)
                stage.add_transition(States.one, 1, States.idle)
                stage.add_transition(States.two, 1, States.one)
                stage.add_transition(States.three, 1, States.two)

                stage.stage_output <<= stage_input

                self.out1.valid <<= stage.output_valid
                stage.output_ready <<= self.out1.ready
                self.out1.data <<= stage_input.data

        def body(self):
            dut = top.SampleStage()
            self.out1 <<= dut(self.in1)

    class sim_top(Module):
        clk = ClkPort()
        rst = RstPort()
        def body(self):
            self.data = Wire(RvData)
            self.checker_module = Checker()
            self.generator = Generator()
            self.data <<= self.generator.output_port
            dut = top()
            dut.rst <<= self.rst
            dut.clk <<= self.clk
            self.checker_module.input_port <<= dut(self.data)

        def simulate(self) -> TSimEvent:
            def clk() -> int:
                yield 10
                self.clk <<= ~self.clk & self.clk
                yield 10
                self.clk <<= ~self.clk
                yield 0

            print("Simulation started")

            self.rst <<= 1
            self.clk <<= 1
            yield 10
            for i in range(5):
                yield from clk()
            self.rst <<= 0

            self.generator.max_wait_state = 1
            self.checker_module.max_wait_state = 1
            for i in range(500):
                yield from clk()
            self.generator.max_wait_state = 2
            self.checker_module.max_wait_state = 5
            for i in range(500):
                yield from clk()
            self.generator.max_wait_state = 5
            self.checker_module.max_wait_state = 2
            for i in range(500):
                yield from clk()
            now = yield 10
            print(f"Done at {now}")

    if mode == "rtl":
        test.rtl_generation(top, inspect.currentframe().f_code.co_name)
    else:
        test.simulation(sim_top, inspect.currentframe().f_code.co_name, add_unnamed_scopes=True)

def test_forward_buf_sim():
    test_forward_buf("sim")

def test_reverse_buf_sim():
    test_reverse_buf("sim")

def test_fifo_sim():
    test_fifo("sim")

def test_zero_delay_fifo_sim():
    test_zero_delay_fifo("sim")

def test_gen_chk_sim():
    test_gen_chk("sim")

def test_delay_line_sim():
    test_delay_line("sim")

def test_pacer_sim():
    test_pacer("sim")

@pytest.mark.parametrize("is_base_used", (False, True))
def test_derived_ready_valid(is_base_used: bool):
    """
    An interface derived from another ready/valid interface has the members of both, whether the base has been used already or not
    """
    class Base(ReadyValid):
        data = Unsigned(8)
    if is_base_used:
        Input(Base).get_data_member_type()
    class Packet(Base):
        last = logic
    class TaggedPacket(Packet):
        tag = Unsigned(4)
    assert list(Base.get_members()) == ["ready", "valid", "data"]
    assert list(Packet.get_members()) == ["ready", "valid", "data", "last"]
    assert list(TaggedPacket.get_members()) == ["ready", "valid", "data", "last", "tag"]
    for net_type, names in ((Base, ["data"]), (Packet, ["data", "last"]), (TaggedPacket, ["data", "last", "tag"])):
        assert list(Input(net_type).get_data_member_type().get_members()) == names
        # All ports share it
        assert Input(net_type).get_data_member_type() is Output(net_type).get_data_member_type()

    received = []
    class top(Module):
        clk = ClkPort()
        rst = RstPort()
        i = Input(TaggedPacket)
        o = Output(TaggedPacket)
        def body(self):
            self.o <<= ForwardBuf(self.i)
        def simulate(self) -> TSimEvent:
            self.clk <<= 0
            self.o.ready <<= 1
            for reset, value in ((1, None), (0, (17, 1, 5)), (0, (200, 0, 12)), (0, None)):
                self.rst <<= reset
                self.i.valid <<= value is not None
                self.i.data <<= value and value[0]
                self.i.last <<= value and value[1]
                self.i.tag <<= value and value[2]
                yield 5
                if self.o.valid.sim_value:
                    received.append((self.o.data.sim_value, self.o.last.sim_value, self.o.tag.sim_value))
                self.clk <<= 1
                yield 5
                self.clk <<= 0
    test.simulation(top, inspect.currentframe().f_code.co_name)
    assert received == [(17, 1, 5), (200, 0, 12)]

def test_derived_ready_valid_reverse():
    class Base(ReadyValid):
        data = Unsigned(8)
    with pytest.raises(SyntaxErrorException, match="doesn't support reverse members"):
        class Wrong(Base):
            response = Reverse(logic)

if __name__ == "__main__":
    #test_forward_buf("rtl")
    #test_reverse_buf("rtl")
    #test_fifo("rtl")
    #test_forward_buf("sim")
    #test_reverse_buf("sim")
    #test_fifo("sim")
    test_zero_delay_fifo("sim")
    #test_gen_chk("rtl")
    #test_gen_chk("sim")
    #test_delay_line("sim")
    #test_pacer("sim")
    #test_stage("rtl")
    #test_stage("sim")
