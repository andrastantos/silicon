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

if __name__ == "__main__":
    test_cdc_reg()
