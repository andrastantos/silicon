#!/usr/bin/python3
import sys
from pathlib import Path
sys.path.append(str(Path(__file__).parent / ".."))

from typing import *

import contextlib
from itertools import chain
import pytest
from silicon import *
import silicon
from test_utils import *

import inspect

def test_select():
    class top(Module):
        sout1 = Output(Signed(length=5))
        uin1 = Input(Unsigned(length=2))
        uin2 = Input(Unsigned(length=4))
        sin1 = Input(Signed(length=4))
        sin2 = Input(Signed(length=4))
        sel_in = Input(Unsigned(2))

        def body(self):
            #self.sout1 <<= Select(self.sel_in, self.uin1, self.uin2, self.sin1, default=self.sin2)
            self.sout1 <<= Select(self.sel_in, self.uin1, self.uin2, self.sin1, self.sin2)

    test.rtl_generation(top, inspect.currentframe().f_code.co_name)

def test_select_one_unknown_conflict():
    """
    Two active selectors are only fine if their values are the same. If one of the values is X, we don't know that, no matter which one it is
    """
    results = []
    class Top(Module):
        a = Input(Unsigned(4))
        b = Input(Unsigned(4))
        o = Output(Unsigned(4))

        def body(self):
            self.sel = Wire(Unsigned(2))
            self.o <<= SelectOne(self.sel[0], self.a, self.sel[1], self.b)

        def simulate(self):
            self.sel <<= 3
            for a, b in ((5, 5), (None, 5), (5, 5), (5, None), (5, 5), (5, 6), (None, None)):
                self.a <<= a
                self.b <<= b
                yield 10
                results.append(self.o.sim_value)

    test.simulation(Top, inspect.currentframe().f_code.co_name)
    assert results == [5, None, 5, None, 5, None, None]

def test_select_with_none():
    class top(Module):
        sout1 = Output(Signed(length=5))
        uin1 = Input(Unsigned(length=2))
        uin2 = Input(Unsigned(length=4))
        sin1 = Input(Signed(length=4))
        sin2 = Input(Signed(length=4))
        sel_in = Input(Unsigned(2))

        def body(self):
            #self.sout1 <<= Select(self.sel_in, self.uin1, self.uin2, self.sin1, default=self.sin2)
            self.sout1 <<= Select(self.sel_in, self.uin1, self.uin2, self.sin1, self.sin2, None)

    test.rtl_generation(top, inspect.currentframe().f_code.co_name)

def test_mux():
    class top(Module):
        in1 = Input(Unsigned(length=4))
        in2 = Input(Unsigned(length=4))
        sel = Input(logic)
        out1 = Output(Unsigned(length=4))

        def body(self):
            self.out1 <<= Select(self.sel, self.in1, self.in2)

    test.rtl_generation(top, inspect.currentframe().f_code.co_name)

def test_enum_mux():
    class branch_ops(Enum):
        unknown   = 0

        cb_eq     = 1
        cb_ne     = 2
        cb_unk    = 14

    class top(Module):
        in1 = Input(EnumNet(branch_ops))
        in2 = Input(EnumNet(branch_ops))
        sel1 = Input(logic)
        sel2 = Input(logic)
        sel3 = Input(logic)
        sel_none = Input(logic)
        out1 = Output(EnumNet(branch_ops))

        def body(self):
            self.out1 <<= SelectOne(
                self.sel_none, None,
                self.sel1, self.in1,
                self.sel2, self.in2,
                self.sel3, branch_ops.cb_eq,
                default_port=branch_ops.cb_unk
            )

    test.rtl_generation(top, inspect.currentframe().f_code.co_name)


def test_select_one_first():
    class top(Module):
        sout1 = Output(Signed(length=11))
        sout2 = Output(Signed(length=11))
        sout3 = Output(Signed(length=11))
        sout4 = Output(Signed(length=11))
        sout5 = Output(Signed(length=11))
        val_in1 = Input(Unsigned(length=2))
        val_in2 = Input(Unsigned(length=4))
        val_in3 = Input(Signed(length=4))
        val_in4 = Input(Signed(length=4))
        default_port = Input(Unsigned(length=8))
        sel_in1 = Input(Unsigned(length=2))
        sel_in2 = Input(Unsigned(length=1))
        sel_in3 = Input(Signed(length=2))
        sel_in4 = Input(Signed(length=1))

        def body(self):
            self.sout1 <<= SelectOne(self.sel_in1, self.val_in1, self.sel_in2, self.val_in2, self.sel_in3, self.val_in3, self.sel_in4, self.val_in4, default_port=self.default_port)
            self.sout2 <<= SelectFirst(self.sel_in1, self.val_in1, self.sel_in2, self.val_in2, self.sel_in3, self.val_in3, self.sel_in4, self.val_in4, default_port=self.default_port)
            self.sout3 <<= SelectFirst(self.sel_in1, self.val_in1, self.sel_in2, self.val_in2, self.sel_in3, self.val_in3, selector_3=self.sel_in4, value_3=self.val_in4, default_port=self.default_port)
            self.sout4 <<= SelectFirst(self.sel_in1, self.val_in1, self.sel_in2, self.val_in2, self.sel_in3, self.val_in3, value_3=self.val_in4, selector_3=self.sel_in4, default_port=self.default_port)
            self.sout5 <<= SelectFirst(
                selector_2=self.sel_in3, value_2=self.val_in3,
                selector_1=self.sel_in2, value_1=self.val_in2,
                selector_3=self.sel_in4, value_3=self.val_in4,
                selector_0=self.sel_in1, value_0=self.val_in1,
                default_port=self.default_port
            )

    test.rtl_generation(top, inspect.currentframe().f_code.co_name)

def test_select_first_sim():
    class top(Module):
        selectors = Input(Unsigned(4))
        in1 = Input(Unsigned(8))
        in2 = Input(Unsigned(8))
        in3 = Input(Unsigned(8))
        in4 = Input(Unsigned(8))
        o = Output(Unsigned(8))

        def body(self):
            self.o <<= SelectFirst(
                self.selectors[0], self.in1,
                self.selectors[1], self.in2,
                self.selectors[2], self.in3,
                self.selectors[3], self.in4,
            )

        def simulate(self, simulator):
            self.in1 <<= 1
            self.in2 <<= 2
            self.in3 <<= 3
            self.in4 <<= 4
            self.selectors <<= 0b0001
            yield 0 # FIXME: Not sure exactly why we need a double-delta wait here.
            yield 0
            simulator.sim_assert(self.o == self.in1)
            self.selectors <<= 0b0010
            yield 0
            simulator.sim_assert(self.o == self.in2)
            self.selectors <<= 0b0100
            yield 0
            simulator.sim_assert(self.o == self.in3)
            self.selectors <<= 0b1000
            yield 0
            simulator.sim_assert(self.o == self.in4)

    test.simulation(top, inspect.currentframe().f_code.co_name, add_unnamed_scopes=True)


class Sel(Interface):
    sel1 = logic
    sel2 = logic
    sel3 = logic
    sel4 = logic

def test_select_first_sim2():
    class top(Module):
        selectors = Input(Sel)
        in1 = Input(Unsigned(8))
        in2 = Input(Unsigned(8))
        in3 = Input(Unsigned(8))
        in4 = Input(Unsigned(8))
        o = Output(Unsigned(8))

        def body(self):
            self.o <<= SelectFirst(
                self.selectors.sel1, self.in1,
                self.selectors.sel2, self.in2,
                self.selectors.sel3, self.in3,
                self.selectors.sel4, self.in4,
            )

        def simulate(self, simulator):
            self.in1 <<= 1
            self.in2 <<= 2
            self.in3 <<= 3
            self.in4 <<= 4
            self.selectors.sel1 <<= 1
            self.selectors.sel2 <<= 0
            self.selectors.sel3 <<= 0
            self.selectors.sel4 <<= 0
            yield 0 # FIXME: Not sure exactly why we need a double-delta wait here.
            yield 0
            simulator.sim_assert(self.o == self.in1)
            self.selectors.sel1 <<= 0
            self.selectors.sel2 <<= 1
            self.selectors.sel3 <<= 0
            self.selectors.sel4 <<= 0
            yield 0
            simulator.sim_assert(self.o == self.in2)
            self.selectors.sel1 <<= 0
            self.selectors.sel2 <<= 0
            self.selectors.sel3 <<= 1
            self.selectors.sel4 <<= 0
            yield 0
            simulator.sim_assert(self.o == self.in3)
            self.selectors.sel1 <<= 0
            self.selectors.sel2 <<= 0
            self.selectors.sel3 <<= 0
            self.selectors.sel4 <<= 1
            yield 0
            simulator.sim_assert(self.o == self.in4)

    test.simulation(top, inspect.currentframe().f_code.co_name, add_unnamed_scopes=True)

def test_reg():
    class top(Module):
        sout1 = Output(Signed(length=5))
        uout1 = Output(Signed(length=5))
        uout2 = Output(Signed(length=5))
        uout3 = Output(Signed(length=5))
        uout4 = Output(Signed(length=5))
        uin1 = Input(Unsigned(length=2))
        uin2 = Input(Unsigned(length=4))
        clk1 = Input(logic)
        clk2 = Input(logic)

        def body(self):
            clk = self.clk1
            self.sout1 <<= Reg(self.uin1, clock_port=self.clk1)
            registered = Reg(self.uin2)
            self.uout1 <<= registered
            reset_reg = Reg(self.uin1, reset_value_port=3, reset_port=self.uin2[1])
            reset = self.uin2[0]
            reset_reg2 = Reg(self.uin1, reset_value_port=2)
            with self.clk2 as clk:
                self.uout2 <<= Reg(self.uin2)
            #self.uout3 = Reg(self.uin1)
            clk = self.clk1
            self.uout3 <<= Reg(self.uin1)

    test.rtl_generation(top, inspect.currentframe().f_code.co_name)

def test_reg_with_adaptor():
    class top(Module):
        uout1 = Output(Signed(length=5))
        uin2 = Input(Unsigned(length=4))
        clk = ClkPort()

        def body(self):
            registered = Reg(self.uin2)
            self.uout1 <<= registered

    test.rtl_generation(top, inspect.currentframe().f_code.co_name)

def test_reg3():
    class top(Module):
        sout1 = Output(Signed(length=5))
        uout1 = Output(Signed(length=5))
        uout2 = Output(Signed(length=5))
        uout3 = Output(Signed(length=5))
        uout4 = Output(Signed(length=5))
        uin1 = Input(Unsigned(length=2))
        uin2 = Input(Unsigned(length=4))
        clk = ClkPort()
        clk2 = ClkPort(auto_port_names = ("clk2", "clk2_port", "clock2", "clock2_port"))

        def body(self):
            clk = self.clk
            self.sout1 <<= Reg(self.uin1, clock_port=self.clk)
            registered = Reg(self.uin2)
            self.uout1 <<= registered
            reset_reg = Reg(self.uin1, reset_value_port=3, reset_port=self.uin2[1])
            reset = Wire()
            reset <<= self.uin2[0]
            reset_reg2 = Reg(self.uin1, reset_value_port=2)
            with self.clk2 as clk:
                self.uout2 <<= Reg(self.uin2)
            self.uout3 <<= Reg(self.uin1)

    test.rtl_generation(top, inspect.currentframe().f_code.co_name)

def test_reg3b():
    class top(Module):
        uout3 = Output(Signed(length=5))
        uin1 = Input(Unsigned(length=2))
        clk = ClkPort()

        def body(self):
            # The code below will - unintuitively create two slice instances and some ugliness in the RTL.
            # The reason for it is that the local variable, `reset`, is a reference to a UniSlice instance.
            # So the binding of it to the reset port of `Reg` ends up calling convert_to_junction. Then,
            # when the tracer gets its turn, it'll do it again for `reset`. This means however that at this
            # point `reset` is not actually the input to the reset port of Reg. In fact, it doesn't even have
            # anything to do with the fact that it's an autoport. It happens with even and `&` gate.
            # It's just more visible here because of the ugly intermediate wire name that gets generated.
            # If the commented code is used, where we force `reset` to be a Junction, instead of a UniSlice,
            # we 'fix' the problem, however that's not really pythonic...
            """
            reset = Wire()
            reset <<= self.uin1[0]
            """
            reset = self.uin1[0]
            self.uout3 <<= Reg(self.uin1)

    set_verbosity_level(VerbosityLevels.instantiation)
    test.rtl_generation(top, inspect.currentframe().f_code.co_name)

def test_reg4():
    class top(Module):
        sout1 = Output(Signed(length=5))
        uin1 = Input(Unsigned(length=2))
        clk1 = Input(logic)

        def body(self):
            self.sout1 <<= Reg(self.uin1, clock_port=(self.clk1 & self.uin1[0]))

    test.rtl_generation(top, inspect.currentframe().f_code.co_name)

def test_reg5():
    class top(Module):
        sout1 = Output(Unsigned(length=2))
        uin1 = Input(Unsigned(length=2))
        clk = Input(logic)

        def body(self):
            self.sout1 <<= Reg(self.uin1)

    test.rtl_generation(top, inspect.currentframe().f_code.co_name)

def test_partial_assign():
    class top(Module):
        out1 = Output(Unsigned(length=5))
        in1 = Input(Unsigned(length=2))

        def body(self):
            self.out1[2:0] <<= self.in1
            self.out1[4:3] <<= self.in1

    test.rtl_generation(top, inspect.currentframe().f_code.co_name)

@skip_iverilog
def test_unassigned_net_repro():
    class top(Module):
        clk = ClkPort()
        rst = RstPort()

        fetch = Input(Unsigned(32))
        push_data = Output(Unsigned(32))

        def body(self):
            btm_inst_reg = Wire(Unsigned(32))
            btm_inst_reg[31:16] <<= Reg(self.fetch[31:16])
            btm_inst_reg[15:0] <<= Reg(self.fetch[15:0])
            #btm_inst_reg <<= concat(
            #    Reg(self.fetch[31:16]),
            #    Reg(self.fetch[15:0])
            #)
            self.push_data[31:16] <<= Reg(self.fetch[31:16])
            self.push_data[15:0] <<= Reg(self.fetch[15:0])
            s1 = Wire(logic)
            s1 <<= 1
            sfd = Wire(Unsigned(32))
            sfd <<= self.fetch
            inst_btm_top = Select(
                s1,
                btm_inst_reg,
                sfd
            )
    test.rtl_generation(top, inspect.currentframe().f_code.co_name)


def test_const_cast():
    class top(Module):
        #fetch = Input(Unsigned(32))
        push_data = Output(Unsigned(32))

        def body(self):
            self.push_data <<= cast(3, Unsigned(32))
    test.rtl_generation(top, inspect.currentframe().f_code.co_name)

def test_large_select():
    class top(Module):
        i = Input(Unsigned(32))
        s = Input(Unsigned(5))
        o = Output(logic)

        def body(self):
            self.o <<= Select(self.s, *self.i)

    test.rtl_generation(top, inspect.currentframe().f_code.co_name)

def test_large_select_one():
    class top(Module):
        i = Input(Unsigned(5))
        s = Input(Unsigned(5))
        o = Output(logic)

        def body(self):
            list = []
            for s, i in zip(self.s, self.i):
                list += (s, i)
            self.o <<= SelectOne(*list)

    test.rtl_generation(top, inspect.currentframe().f_code.co_name)

def test_default_select():
    class top(Module):
        i = Input(Unsigned(3))
        s = Input(Unsigned(2))
        d = Input(logic)
        o = Output(logic)

        def body(self):
            self.o <<= Select(self.s, *self.i, default_port=self.d)

    test.rtl_generation(top, inspect.currentframe().f_code.co_name)


def test_latchreg(mode: str = "sim"):
    class top(Module):
        in1 = Input(Unsigned(8))
        out1 = Output(Unsigned(8))
        clk = ClkPort()
        rst = RstPort()
        enable = Input(logic)

        def body(self):
            dut = LatchReg()
            self.out1 <<= dut(self.in1)
            dut.enable <<= self.enable

    class sim_top(Module):
        clk = ClkPort()
        rst = RstPort()

        def body(self):
            self.data = Wire(Unsigned(8))
            self.check = Wire(Unsigned(8))
            self.enable = Wire(logic)
            dut = top()
            dut.rst <<= self.rst
            dut.clk <<= self.clk
            self.check <<= dut(self.data)
            dut.enable <<= self.enable

        def simulate(self) -> TSimEvent:
            def clk():
                yield 10
                self.clk <<= ~self.clk & self.clk
                yield 10
                self.clk <<= ~self.clk
                yield 0

            print("Simulation started")

            self.rst <<= 1
            self.clk <<= 1
            self.enable <<= 0
            yield 10
            for i in range(5):
                yield from clk()
            self.rst <<= 0

            yield from clk()
            self.data <<= 1
            self.enable <<= 1
            yield 0
            assert self.check == 1
            yield from clk()
            assert self.check == 1
            self.enable <<= 0
            self.data <<= 2
            yield 0
            assert self.check == 1
            yield from clk()
            assert self.check == 1
            self.enable <<= 1
            yield 0
            assert self.check == 2
            yield from clk()
            assert self.check == 2
            now = yield 10
            print(f"Done at {now}")

    if mode == "rtl":
        test.rtl_generation(top, inspect.currentframe().f_code.co_name)
    else:
        test.simulation(sim_top, inspect.currentframe().f_code.co_name, add_unnamed_scopes=True)

def test_latchreg_sim(): test_latchreg("sim")
def test_latchreg_rtl(): test_latchreg("rtl")

def test_latch(mode: str = "sim"):
    class top(Module):
        in1 = Input(Unsigned(8))
        out1 = Output(Unsigned(8))
        latch = Input(logic)
        rst = RstPort()

        def body(self):
            dut = LowLatch()
            self.out1 <<= dut(self.in1)
            dut.latch_port <<= self.latch

    class sim_top(Module):
        clk = Input(logic)
        rst = RstPort()

        def body(self):
            self.data = Wire(Unsigned(8))
            self.check = Wire(Unsigned(8))
            dut = top()
            dut.rst <<= self.rst
            dut.latch <<= self.clk
            self.check <<= dut(self.data)

        def simulate(self) -> TSimEvent:
            def clk():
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
            self.data <<= 1

            yield from clk()
            self.data <<= 1
            yield 0
            assert self.check == 1
            yield from clk()
            assert self.check == 1
            self.data <<= 2
            yield 0
            assert self.check == 1
            yield from clk()
            assert self.check == 2
            yield from clk()
            assert self.check == 2
            yield 5
            self.data <<= 3
            yield 5
            self.clk <<= ~self.clk
            # latches are difficult: they have state so they don't reduce the update
            # tree and as such we don't actually know how many 0-waits we'll need.
            # This is an experimental value that seems to work for now.
            yield 0
            yield 0
            assert self.check == 3
            yield 5
            self.data <<= 4
            yield 0
            yield 0
            assert self.check == 4
            yield 5
            self.clk <<= ~self.clk
            yield from clk()
            now = yield 10
            print(f"Done at {now}")

    if mode == "rtl":
        test.rtl_generation(top, inspect.currentframe().f_code.co_name)
    else:
        test.simulation(sim_top, inspect.currentframe().f_code.co_name, add_unnamed_scopes=True)

def test_latch_sim(): test_latch("sim")
def test_latch_rtl(): test_latch("rtl")


def _reset_value_rtl(kind: str) -> str:
    """
    SystemVerilog of a module with one register (kind 'reg') or latch (kind 'latch') that has a reset value
    connected: Silicon gives such state elements their reset value at power-up as well.
    """
    class Top(Module):
        clk = ClkPort()
        rst = RstPort()
        d = Input(Unsigned(4))
        en = Input(logic)
        q = Output(Unsigned(4))

        def body(self):
            if kind == "reg":
                self.q <<= Reg(self.d, reset_value_port=5)
            else:
                dut = HighLatch()
                dut.latch_port <<= self.en
                dut.reset_value_port <<= 5
                self.q <<= dut(self.d)

    rtl = StrStream()
    with Netlist().elaborate() as netlist:
        Top()
    netlist.generate(SystemVerilog(rtl))
    return str(rtl)


def _assert_no_initial_beside_always_ff(rtl: str):
    """
    A variable written by always_ff or always_latch can't be written by any other process (IEEE 1800-2017
    9.2.2.4); an 'initial' assignment to it is one. slang rejects it, Verilator warns (MULTIDRIVEN). Runs
    slang on the code as well when it's on the PATH.
    """
    import re
    import shutil
    import subprocess
    import tempfile
    restricted = set(re.findall(r"^\s*always_(?:ff|latch)\b[^;]*?(\w+)\s*<?=", rtl, re.MULTILINE))
    initialized = set(re.findall(r"^\s*initial\s+(\w+)\s*<?=", rtl, re.MULTILINE))
    assert not (restricted & initialized), f"'initial' assignment to a variable of always_ff/always_latch: {sorted(restricted & initialized)}\n{rtl}"
    if shutil.which("slang") is not None:
        with tempfile.NamedTemporaryFile("w", suffix=".sv", delete=False) as f:
            f.write(rtl)
        r = subprocess.run(["slang", "--quiet", f.name], capture_output=True, text=True)
        assert r.returncode == 0, f"slang rejects the generated code:\n{r.stdout}{r.stderr}\n{rtl}"


def test_reg_reset_value_legal_sv():
    _assert_no_initial_beside_always_ff(_reset_value_rtl("reg"))


def test_latch_reset_value_legal_sv():
    _assert_no_initial_beside_always_ff(_reset_value_rtl("latch"))


_digit = Number(min_val=0, max_val=9)

@pytest.mark.parametrize("net_type, reset_value, fits", (
    (Unsigned(4), 15, True), (Unsigned(4), 16, False), (Unsigned(4), -1, False),
    (Signed(4), -8, True), (Signed(4), 8, False), (Signed(4), -9, False),
    (_digit, 9, True), (_digit, 10, False), (logic, 2, False),
), ids=str)
@pytest.mark.parametrize("kind", ("reg", "latch_reg", "latch"))
def test_reset_value_must_fit(kind: str, net_type, reset_value: int, fits: bool):
    """
    Verilog would drop the upper bits of the reset value, if it doesn't fit
    """
    class Top(Module):
        clk = ClkPort()
        rst = RstPort()
        d = Input(net_type)
        en = Input(logic)
        q = Output()
        def body(self):
            if kind == "reg":
                self.q <<= Reg(self.d, reset_value_port=reset_value)
            elif kind == "latch_reg":
                self.q <<= LatchReg(self.d, enable=self.en, reset_value_port=reset_value)
            else:
                self.q <<= HighLatch(self.d, latch_port=self.en, reset_value_port=reset_value)
    with contextlib.nullcontext() if fits else pytest.raises(SyntaxErrorException, match="The reset value doesn't fit"):
        with Netlist().elaborate():
            Top()

def test_reset_value_port_must_fit():
    class Top(Module):
        clk = ClkPort()
        rst = RstPort()
        d = Input(Unsigned(4))
        value = Input(Unsigned(8))
        q = Output()
        def body(self):
            self.q <<= Reg(self.d, reset_value_port=self.value)
    with pytest.raises(SyntaxErrorException, match="The reset value doesn't fit"):
        with Netlist().elaborate():
            Top()

@pytest.mark.parametrize("kind", ("reg", "latch_reg", "latch", "fsm"))
def test_reset_value_without_reset(kind: str):
    """
    A reset value without a reset is an error. Only wanting an initial value has to be explicit: with a constant 0 reset
    """
    class Top(Module):
        clk = ClkPort()
        d = Input(Unsigned(4))
        en = Input(logic)
        q = Output()

        def body(self):
            if kind == "reg":
                self.q <<= Reg(self.d, reset_value_port=5)
            elif kind == "latch_reg":
                self.q <<= LatchReg(self.d, enable=self.en, reset_value_port=5)
            elif kind == "latch":
                self.q <<= HighLatch(self.d, latch_port=self.en, reset_value_port=5)
            else:
                self.fsm = FSM()
                self.fsm.reset_value <<= 0
                self.fsm.default_state <<= 0
                self.fsm.add_transition(0, self.en, 1)
                self.q <<= self.fsm.state

    with pytest.raises(SyntaxErrorException) as exception:
        with Netlist().elaborate():
            Top()
    # Long messages are wrapped
    assert "the reset port is not. If you only need an initial value" in " ".join(str(exception.value).split())

@pytest.mark.parametrize("module_class", (silicon.primitives.GenericReg, silicon.primitives.GenericLatchReg))
@pytest.mark.parametrize("clk_edge", (EdgeType.Undefined, EdgeType.NoEdge, "posedge", None))
def test_unsupported_clock_edge(module_class, clk_edge):
    class Top(Module):
        clk = ClkPort()
        i = Input(logic)
        o = Output(logic)
        def body(self):
            reg = module_class(clk_edge)
            reg.input_port <<= self.i
            self.o <<= reg.output_port
            if module_class is silicon.primitives.GenericLatchReg:
                reg.enable <<= 1
    with pytest.raises(SyntaxErrorException) as error:
        with Netlist().elaborate():
            Top()
    assert f"Unsupported clock edge: {clk_edge}" in " ".join(str(error.value).split())

def _elaborate_with_none(expression):
    class Top(Module):
        clk = ClkPort()
        a = Input(Unsigned(4))
        o = Output(Unsigned(8))
        def body(self):
            self.o <<= expression(self)
    with Netlist().elaborate() as netlist:
        Top()
    return netlist

@pytest.mark.parametrize("expression, input_name", (
    (lambda s: and_gate(None, s.a), "input_port_0"),
    (lambda s: or_gate(s.a, None), "input_port_1"),
    (lambda s: xor_gate(s.a, s.a, None), "input_port_2"),
    (lambda s: nand_gate(None, None), "input_port_0"),
    (lambda s: s.a & None, "input_port_1"),
    (lambda s: s.a + None, "input_port_1"),
    (lambda s: s.a - None, "input_port_1"),
    (lambda s: s.a << None, "input_port_1"),
    (lambda s: s.a == None, "input_port_1"),
    (lambda s: s.a < None, "input_port_1"),
    (lambda s: not_gate(None), "input_port_0"),
    (lambda s: silicon.gates.bool_gate(None), "input_port_0"),
    (lambda s: Reg(None), "input_port"),
    (lambda s: LatchReg(None, enable=s.a[0]), "input_port"),
    (lambda s: HighLatch(None, latch_port=s.a[0]), "input_port"),
))
def test_none_without_type(expression, input_name: str):
    """
    None doesn't have a type, so there's no way to generate code for these
    """
    with pytest.raises(SyntaxErrorException) as error:
        _elaborate_with_none(expression)
    assert f"Input '{input_name}' is None, which has no type" in " ".join(str(error.value).split())

def test_none_with_type():
    """
    What the error message suggests has to work. Select can use None as it is.
    """
    def expression(s):
        unknown = Wire(Unsigned(4))
        unknown <<= None
        return Select(s.a[0], None, Reg(and_gate(unknown, s.a)))
    rtl = StrStream()
    _elaborate_with_none(expression).generate(SystemVerilog(rtl))
    assert "assign unknown = 4'hx;" in str(rtl)
    assert "unknown & a" in str(rtl)

@pytest.mark.parametrize("value_count", (2, 3, 8))
@pytest.mark.parametrize("selector", (Select, SelectOne, SelectFirst))
def test_select_custom_type(selector, value_count):
    """
    Selectors have to work with types that are not derived from Number
    """
    class Opaque(silicon.NetType):
        @classmethod
        def get_num_bits(cls):
            return 3
        @classmethod
        def result_type(cls, net_types, operation):
            return cls
        @classmethod
        def generate_type_ref(cls, back_end):
            return "logic [2:0]"
        @classmethod
        def generate_net_type_ref(cls, for_junction, back_end):
            return f"{for_junction.generate_junction_ref(back_end)} {cls.generate_type_ref(back_end)}"
        @classmethod
        def get_lhs_name(cls, for_junction, back_end, target_namespace, allow_implicit=True):
            return target_namespace._impl.netlist.get_xnet_for_junction(for_junction).get_lhs_name(target_namespace, back_end, allow_implicit=allow_implicit)
        @classmethod
        def get_rhs_expression(cls, for_junction, back_end, target_namespace, outer_precedence=None, allow_expression=True):
            xnet = target_namespace._impl.netlist.get_xnet_for_junction(for_junction)
            return back_end.wrap_expression(*xnet.get_rhs_expression(target_namespace, back_end, allow_expression), outer_precedence)

    class Top(Module):
        selectors = Input(Unsigned(value_count))
        a = Input(Opaque)
        b = Input(Opaque)
        y = Output()
        def body(self):
            values = tuple(self.a if idx % 2 == 0 else self.b for idx in range(value_count))
            if selector is Select:
                self.y <<= Select(self.selectors, *values)
            else:
                self.y <<= selector(*chain.from_iterable((self.selectors[idx], value) for idx, value in enumerate(values)))

    with Netlist().elaborate() as netlist:
        Top()
    rtl = StrStream()
    netlist.generate(SystemVerilog(rtl))
    assert "output logic [2:0] y" in str(rtl)
    assert "y = " in str(rtl)

if __name__ == "__main__":
    #test_select()
    #test_select_one_first()
    #test_reg()
    #test_reg3()
    #test_reg3b()
    #test_reg4()
    #test_reg5()
    #test_mux()
    #test_select_with_none()
    #test_reg4()
    #test_reg_with_adaptor()
    #test_partial_assign()
    #test_unassigned_net_repro()
    #test_const_cast()
    #test_large_select()
    #test_default_select()
    #test_large_select_one()
    #test_select_first_sim()
    #test_select_first_sim2()
    #test_latch("sim")
    #test_enum_mux()
    test_latch_sim()