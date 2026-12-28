#!/usr/bin/python3
import sys
from pathlib import Path
sys.path.append(str(Path(__file__).parent / ".."))

from typing import *

from silicon import *
from test_utils import *
import inspect
import pytest
from random import Random

def test_cdc_reg():
    class top(Module):
        clk_a = Input(logic)
        clk_b = Input(logic)
        rst_b = Input(logic)
        bit_in = Input(logic)
        gray_in = Input(Unsigned(4))
        bit_out = Output(logic)
        gray_out = Output(Unsigned(4))

        def body(self):
            self.bit_out <<= CdcReg()(Reg(self.bit_in, clock_port=self.clk_a), clock_port=self.clk_b)

            self.sync_gray = CdcReg(stages=3)
            self.sync_gray.input_port <<= Reg(self.gray_in, clock_port=self.clk_a)
            self.sync_gray.clock_port <<= self.clk_b
            self.sync_gray.reset_port <<= self.rst_b
            self.sync_gray.reset_value_port <<= 8
            self.gray_out <<= self.sync_gray.output_port

    test.rtl_generation(top, inspect.currentframe().f_code.co_name)

@pytest.mark.parametrize("stages", (None, 2, 3, 5))
@pytest.mark.parametrize("reset_value", (None, 9))
def test_cdc_reg_sim(stages: Optional[int], reset_value: Optional[int]):
    """
    The output is the value that the input had 'stages' clock edges ago. The input changes at any time.
    """
    checked = []

    class top(Module):
        clk = ClkPort()
        rst = RstPort()
        i = Input(Unsigned(4))
        o = Output(Unsigned(4))

        def body(self):
            self.sync = CdcReg() if stages is None else CdcReg(stages=stages)
            self.sync.input_port <<= self.i
            if reset_value is not None:
                self.sync.reset_value_port <<= reset_value
            self.o <<= self.sync.output_port

        def simulate(self) -> TSimEvent:
            def cycle():
                # Changes several times between the edges: only the last value counts
                yield 1
                for _ in range(rnd.randint(1, 3)):
                    value = rnd.randint(0, 15)
                    self.i <<= value
                    yield 2
                self.clk <<= 1
                yield 1
                self.clk <<= 0
                return value
            rnd = Random(1)
            self.clk <<= 0
            self.rst <<= 1
            yield from cycle()
            yield 1
            history = [reset_value or 0] * (stages or 2)
            assert self.o.sim_value == history[0]
            self.rst <<= 0
            for _ in range(200):
                history.append((yield from cycle()))
                history.pop(0)
                yield 1
                assert self.o.sim_value == history[0]
                checked.append(history[0])

    with Netlist().elaborate() as netlist:
        top()
    netlist.simulate(False)
    assert len(checked) == 200 and len(set(checked)) == 16

@pytest.mark.parametrize("stages", (0, 1, 2.5, "2"))
def test_cdc_reg_invalid_stages(stages):
    class top(Module):
        clk = ClkPort()
        i = Input(logic)
        o = Output(logic)
        def body(self):
            self.o <<= CdcReg(stages=stages)(self.i)
    with pytest.raises(SyntaxErrorException) as error:
        with Netlist().elaborate():
            top()
    assert f"CdcReg needs at least 2 stages, as an integer. It is {stages}" in " ".join(str(error.value).split())

@pytest.mark.parametrize("inputs", (("increment", ), ("decrement", ), ("increment", "decrement")))
def test_cdc_counter(inputs):
    class top(Module):
        clk_a = Input(logic)
        rst_a = Input(logic)
        clk_b = Input(logic)
        rst_b = Input(logic)
        up = Input(logic)
        down = Input(logic)
        count_a = Output(Unsigned(4))
        count_b = Output(Unsigned(4))

        def body(self):
            self.counter = CdcCounter(length=4, stages=3)
            self.counter.input_clock_port <<= self.clk_a
            self.counter.input_reset_port <<= self.rst_a
            self.counter.output_clock_port <<= self.clk_b
            self.counter.output_reset_port <<= self.rst_b
            if "increment" in inputs:
                self.counter.increment <<= self.up
            if "decrement" in inputs:
                self.counter.decrement <<= self.down
            self.count_a <<= self.counter.input_count
            self.count_b <<= self.counter.output_count

    test.rtl_generation(top, f"{inspect.currentframe().f_code.co_name}_{'_'.join(inputs)}")

@pytest.mark.parametrize("inputs", (("increment", ), ("decrement", ), ("increment", "decrement")))
@pytest.mark.parametrize("length, stages", ((1, 2), (2, 3), (4, 2), (7, 3)))
@pytest.mark.parametrize("period_a, period_b", ((100, 100), (100, 110), (110, 100), (100, 370), (370, 100)))
def test_cdc_counter_sim(period_a: int, period_b: int, length: int, stages: int, inputs):
    """
    The clocks have different frequencies, but never an edge at the same time
    """
    results = []

    class top(Module):
        clk_a = Input(logic)
        rst_a = Input(logic)
        clk_b = Input(logic)
        rst_b = Input(logic)
        change = Input(Unsigned(len(inputs)))
        input_count = Output(Unsigned(length))
        next_input_count = Output(Unsigned(length))
        output_count = Output(Unsigned(length))

        def body(self):
            self.counter = CdcCounter(length, stages=stages)
            self.counter.input_clock_port <<= self.clk_a
            self.counter.input_reset_port <<= self.rst_a
            self.counter.output_clock_port <<= self.clk_b
            self.counter.output_reset_port <<= self.rst_b
            for idx, name in enumerate(inputs):
                port = getattr(self.counter, name)
                port <<= self.change[idx]
            self.input_count <<= self.counter.input_count
            self.next_input_count <<= self.counter.next_input_count
            self.output_count <<= self.counter.output_count

        def simulate(self) -> TSimEvent:
            def next_change() -> int:
                """ Applies the next inputs. Returns the next count """
                change = [int(rnd.random() < 0.7) for _ in inputs]
                self.change <<= sum(value << idx for idx, value in enumerate(change))
                return (count + sum(value * (1 if name == "increment" else -1) for name, value in zip(inputs, change))) % (1 << length)

            rnd = Random(length)
            for port in (self.clk_a, self.clk_b, self.change):
                port <<= 0
            for port in (self.rst_a, self.rst_b):
                port <<= 1
            for clk in (self.clk_a, self.clk_b) * (stages + 1):
                yield 10
                clk <<= 1
                yield 10
                clk <<= 0
            for port in (self.rst_a, self.rst_b):
                port <<= 0

            edges = sorted([(idx * period_a, "a") for idx in range(1, 300)] + [(idx * period_b + 5, "b") for idx in range(1, 300 * period_a // period_b)])
            now = 0
            count = 0
            seen = [0] * stages # The counts in the stages of the output side
            next_count = next_change()
            for time, clock in edges:
                yield time - now
                assert self.next_input_count.sim_value == next_count
                old_gray = self.counter.input_gray.sim_value
                clk = self.clk_a if clock == "a" else self.clk_b
                clk <<= 1
                yield 1
                if clock == "a":
                    count = next_count
                    # This is what makes the crossing safe
                    assert (self.counter.input_gray.sim_value ^ old_gray).bit_count() <= 1
                else:
                    seen.append(count)
                    seen.pop(0)
                    results.append(self.output_count.sim_value)
                assert self.input_count.sim_value == count
                assert self.output_count.sim_value == seen[0]
                clk <<= 0
                if clock == "a":
                    # Right after the edge, so that there are edges of the other clock before this gets registered
                    next_count = next_change()
                now = time + 1

    with Netlist().elaborate() as netlist:
        top()
    netlist.simulate(False)
    assert len(set(results)) > 1 and (length > 2 or len(set(results)) == 1 << length)

def _elaborate_cdc_counter(length, **connections):
    class top(Module):
        clk = ClkPort()
        i = Input(logic)
        o = Output()
        def body(self):
            counter = CdcCounter(length)
            for name in connections.get("clocks", ("input_clock_port", "output_clock_port")):
                port = getattr(counter, name)
                port <<= self.clk
            if connections.get("connect_input", True):
                counter.increment <<= self.i
            self.o <<= counter.output_count
    with pytest.raises(SyntaxErrorException) as error:
        with Netlist().elaborate():
            top()
    return " ".join(str(error.value).split())

@pytest.mark.parametrize("length", (0, -1, 2.5, "4"))
def test_cdc_counter_invalid_length(length):
    assert f"The length of CdcCounter must be a positive integer. It is {length}" in _elaborate_cdc_counter(length)

def test_cdc_counter_without_inputs():
    assert "CdcCounter needs at least one of increment and decrement to be connected" in _elaborate_cdc_counter(4, connect_input=False)

@pytest.mark.parametrize("missing", ("input_clock_port", "output_clock_port"))
def test_cdc_counter_needs_both_clocks(missing: str):
    """
    A 'clk' in the enclosing module must not be used for either of them
    """
    message = _elaborate_cdc_counter(4, clocks=tuple(name for name in ("input_clock_port", "output_clock_port") if name != missing))
    assert "Can't auto-connect port" in message and missing in message

if __name__ == "__main__":
    test_cdc_reg()
