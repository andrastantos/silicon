#!/usr/bin/python3
import sys
from pathlib import Path
sys.path.append(str(Path(__file__).parent / ".."))

from typing import *

from silicon import *
import silicon
from test_utils import *
from random import seed, randint, Random

import inspect
import pytest

def test_round_robin_arbiter():
    class top(Module):
        def body(self):
            self.clk = Wire(logic)
            self.rst = Wire(logic)
            self.requestors = Wire(Unsigned(8))
            self.grants = Wire(Unsigned(8))
            self.advance = Wire(logic)

            dut = RoundRobinArbiter(grant_encoding=ArbiterGrantEncoding.one_hot)
            self.grants <<= dut(self.requestors, self.advance)

        def simulate(self, simulator: Simulator):
            seed(0)
            def clk() -> TSimEvent:
                yield 5
                self.clk <<= ~self.clk & self.clk
                yield 5
                self.clk <<= ~self.clk
                yield 0

            print("Simulation started")

            self.rst <<= 1
            self.clk <<= 1
            self.advance <<= 0
            yield 10
            for i in range(5):
                yield from clk()
            self.rst <<= 0

            self.requestors <<= 0xff
            yield from clk()
            simulator.sim_assert(self.grants == 0x80)
            self.advance <<= 1
            for i in range(16):
                yield from clk()
                simulator.sim_assert(self.grants == (1 << (7-(i % 8))))

            for i in range(8):
                self.requestors <<= 1 << i
                for i in range(8):
                    yield from clk()
                    simulator.sim_assert(self.grants == self.requestors)

    test.simulation(top, inspect.currentframe().f_code.co_name, add_unnamed_scopes=True)

def test_round_robin_arbiter_binary():
    class top(Module):
        def body(self):
            self.clk = Wire(logic)
            self.rst = Wire(logic)
            self.requestors = Wire(Unsigned(8))
            self.grants = Wire(Unsigned(3))
            self.advance = Wire(logic)

            dut = RoundRobinArbiter(grant_encoding=ArbiterGrantEncoding.binary)
            self.grants <<= dut(self.requestors, self.advance)

        def simulate(self, simulator: Simulator):
            seed(0)
            def clk() -> TSimEvent:
                yield 5
                self.clk <<= ~self.clk & self.clk
                yield 5
                self.clk <<= ~self.clk
                yield 0

            print("Simulation started")

            self.rst <<= 1
            self.clk <<= 1
            self.advance <<= 0
            yield 10
            for i in range(5):
                yield from clk()
            self.rst <<= 0

            self.requestors <<= 0xff
            yield from clk()
            simulator.sim_assert(self.grants == 7)
            self.advance <<= 1
            for i in range(16):
                yield from clk()
                simulator.sim_assert(self.grants == (7-(i % 8)))

            for i in range(8):
                self.requestors <<= 1 << i
                for j in range(8):
                    yield from clk()
                    simulator.sim_assert(self.grants == i)

    test.simulation(top, inspect.currentframe().f_code.co_name, add_unnamed_scopes=True)

@pytest.mark.parametrize("grant_encoding", ArbiterGrantEncoding)
@pytest.mark.parametrize("arbiter, uses_advance", (
    (FixedPriorityArbiter, True), (FixedPriorityArbiter, False), (StickyFixedPriorityArbiter, False), (RoundRobinArbiter, True)
))
def test_grant_stays(arbiter, uses_advance, grant_encoding):
    """
    The grant stays with the selected requestor until 'advance' (or for as long as it's requesting, for the sticky one), even if a more
    important one shows up. A requestor that changes its mind must not block the others.
    """
    order = (2, 0, 3, 1)
    class top(Module):
        clk = ClkPort()
        rst = RstPort()
        requestors = Input(Unsigned(4))
        advance = Input(logic)
        grant = Output()

        def body(self):
            self.dut = arbiter(arbitration_order=order, grant_encoding=grant_encoding)
            self.dut.requestors <<= self.requestors
            if uses_advance:
                self.dut.advance <<= self.advance
            self.grant <<= self.dut.grant

        def simulate(self):
            rnd = Random(1)
            self.clk <<= 0
            self.rst <<= 1
            self.requestors <<= 0
            self.advance <<= 0
            yield 5
            self.clk <<= 1
            yield 5
            self.clk <<= 0
            self.rst <<= 0
            last_grant = None # Only if it has to stay
            held = 0
            requestors = 0
            for cycle in range(1000):
                for idx in range(4):
                    # An active requestor rarely changes its mind
                    if rnd.random() < (0.05 if requestors & (1 << idx) else 0.2):
                        requestors ^= 1 << idx
                advance = int(rnd.random() < 0.3)
                self.requestors <<= requestors
                self.advance <<= 0
                yield 1
                grant = self.grant.sim_value
                self.advance <<= advance
                yield 1
                assert self.grant.sim_value == grant, "The grant must not depend on 'advance' in the same cycle"
                if grant_encoding == ArbiterGrantEncoding.one_hot:
                    assert grant.bit_count() == 1 or requestors == 0
                    grant = grant.bit_length() - 1
                if requestors != 0:
                    assert requestors & (1 << grant), "The winner isn't requesting"
                    if last_grant is not None and requestors & (1 << last_grant):
                        assert grant == last_grant, f"cycle {cycle}: the grant changed"
                        held += 1
                    elif arbiter is not RoundRobinArbiter:
                        assert grant == next(idx for idx in order if requestors & (1 << idx))
                if arbiter is StickyFixedPriorityArbiter:
                    last_grant = grant if requestors != 0 else None
                elif uses_advance:
                    last_grant = grant if requestors != 0 and not advance else None
                if advance and uses_advance and requestors != 0 and rnd.random() < 0.7:
                    requestors &= ~(1 << grant)
                self.clk <<= 1
                yield 5
                self.clk <<= 0
            assert held > 100 or not uses_advance
    Build.simulation(top, False)

@pytest.mark.parametrize("grant_encoding, expected", ((ArbiterGrantEncoding.binary, 0), (ArbiterGrantEncoding.one_hot, 1)))
@pytest.mark.parametrize("arbiter", (FixedPriorityArbiter, StickyFixedPriorityArbiter, RoundRobinArbiter))
def test_single_requestor(arbiter, grant_encoding, expected):
    class top(Module):
        clk = ClkPort()
        rst = RstPort()
        requestors = Input(Unsigned(1))
        grant = Output()
        def body(self):
            self.grant <<= arbiter(arbitration_order=(0,), grant_encoding=grant_encoding)(self.requestors)
        def simulate(self):
            self.clk <<= 0
            self.rst <<= 1
            self.requestors <<= 1
            for _ in range(3):
                yield 5
                self.clk <<= 1
                yield 5
                self.clk <<= 0
                self.rst <<= 0
                assert self.grant.sim_value == expected
    Build.simulation(top, False)

def test_fixed_priority_arbiter_without_clock():
    class top(Module):
        requestors = Input(Unsigned(3))
        advance = Input(logic)
        grant = Output()
        def body(self):
            arbiter = FixedPriorityArbiter(arbitration_order=(0, 1, 2))
            arbiter.requestors <<= self.requestors
            if use_advance:
                arbiter.advance <<= self.advance
            self.grant <<= arbiter.grant
    use_advance = False
    with Netlist().elaborate() as netlist:
        top()
    rtl = StrStream()
    netlist.generate(SystemVerilog(rtl))
    assert "always_ff" not in str(rtl)
    use_advance = True
    with pytest.raises(SyntaxErrorException, match=r"needs\s+a\s+clock"):
        with Netlist().elaborate():
            top()

if __name__ == "__main__":
    #test_round_robin_arbiter()
    test_round_robin_arbiter_binary()