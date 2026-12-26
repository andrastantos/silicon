#!/usr/bin/python3
"""
Modules with several inputs, driven by the same net
"""
import os
import re
import shutil
import subprocess
import sys
from pathlib import Path
sys.path.append(str(Path(__file__).parent / ".."))

import pytest
from silicon import *


class _SharedPair(Struct):
    x = Unsigned(8)
    y = Unsigned(8)

class _SharedAdd(Module):
    a = Input(Unsigned(8))
    b = Input(Unsigned(8))
    s = Output(Unsigned(9))
    def body(self):
        self.s <<= self.a + self.b

def _shared_expressions(m):
    m.o1 <<= m.a & m.b
    m.o2 <<= Select(m.ca, m.b, m.a)
def _shared_slices(m):
    m.o1 <<= concat(m.b[3:0], m.a[7:4])
    m.o2 <<= m.b[7:4]
def _shared_outputs(m):
    m.o1 <<= m.a
    m.o2 <<= m.b
def _shared_wires(m):
    m.w = Wire(Unsigned(8))
    m.w <<= m.b
    m.o1 <<= m.w
    m.o2 <<= m.w ^ m.a
def _shared_clocks(m):
    m.o1 <<= Reg(m.a, clock_port=m.ca)
    m.o2 <<= Reg(m.b, clock_port=m.cb)
def _shared_sub_modules(m):
    m.add = _SharedAdd()
    m.add.a <<= m.b
    m.add.b <<= m.a
    m.o1 <<= m.add.s[7:0]
    m.o2 <<= _SharedAdd(m.a, m.b)[7:0]
def _shared_structs(m):
    m.o1 <<= m.p.x & m.q.x
    m.o2 <<= m.q.y
def _shared_whole_structs(m):
    m.w = Wire(_SharedPair)
    m.w <<= Select(m.ca, m.p, m.q)
    m.o1 <<= m.w.x
    m.o2 <<= m.w.y

@pytest.mark.parametrize("logic_fn", [
    _shared_expressions, _shared_slices, _shared_outputs, _shared_wires, _shared_clocks, _shared_sub_modules, _shared_structs, _shared_whole_structs
])
def test_shared_inputs(logic_fn):
    """
    The body of a module must not depend on whether some of its inputs are driven by the same net: it can be shared
    with other instances, where they are not.
    """
    class Inner(Module):
        a = Input(Unsigned(8))
        b = Input(Unsigned(8))
        p = Input(_SharedPair)
        q = Input(_SharedPair)
        ca = Input(logic)
        cb = Input(logic)
        o1 = Output(Unsigned(8))
        o2 = Output(Unsigned(8))
        def body(self):
            logic_fn(self)

    def generate(shared: bool) -> str:
        class Top(Module):
            a = Input(Unsigned(8))
            b = Input(Unsigned(8))
            p = Input(_SharedPair)
            q = Input(_SharedPair)
            ca = Input(logic)
            cb = Input(logic)
            o1 = Output(Unsigned(8))
            o2 = Output(Unsigned(8))
            def body(self):
                self.inner = Inner()
                self.inner.a <<= self.a
                self.inner.b <<= self.a if shared else self.b
                self.inner.p <<= self.p
                self.inner.q <<= self.p if shared else self.q
                self.inner.ca <<= self.ca
                self.inner.cb <<= self.ca if shared else self.cb
                self.o1 <<= self.inner.o1
                self.o2 <<= self.inner.o2
        rtl = StrStream()
        with Netlist().elaborate() as netlist:
            Top()
        netlist.generate(SystemVerilog(rtl))
        bodies = re.findall(r"^module (?!Top).*?^endmodule", str(rtl), re.MULTILINE | re.DOTALL)
        assert len(bodies) > 0
        return "\n\n".join(bodies)

    assert generate(shared=True) == generate(shared=False)

@pytest.mark.skipif(shutil.which("iverilog") is None, reason="needs Icarus Verilog")
@pytest.mark.parametrize("shared_first", [True, False])
def test_shared_inputs_reused_body(shared_first, tmp_path):
    """
    Two instances of the same module, only one of them with both inputs driven by the same net
    """
    class Top(Module):
        x = Input(Unsigned(8))
        z = Input(Unsigned(8))
        o1 = Output(Unsigned(9))
        o2 = Output(Unsigned(9))
        def body(self):
            self.add1 = _SharedAdd()
            self.add1.a <<= self.x
            self.add1.b <<= self.x if shared_first else self.z
            self.add2 = _SharedAdd()
            self.add2.a <<= self.x
            self.add2.b <<= self.z if shared_first else self.x
            self.o1 <<= self.add1.s
            self.o2 <<= self.add2.s

    rtl = StrStream()
    with Netlist().elaborate() as netlist:
        Top()
    netlist.generate(SystemVerilog(rtl))
    testbench = """
        module tb;
            reg [7:0] x = 3, z = 10;
            wire [8:0] o1, o2;
            Top top(.x(x), .z(z), .o1(o1), .o2(o2));
            initial #1 $display("%0d %0d", o1, o2);
        endmodule
    """
    (tmp_path / "test.sv").write_text(str(rtl) + testbench)
    subprocess.run(("iverilog", "-g2012", "-stb", "-o", tmp_path / "test.vvp", tmp_path / "test.sv"), check=True)
    result = subprocess.run(("vvp", tmp_path / "test.vvp"), check=True, capture_output=True, text=True)
    assert result.stdout.split() == (["6", "13"] if shared_first else ["13", "6"]), str(rtl)


class _ClockCrossing(GenericModule):
    """
    Registers that pass data back and forth between two clock inputs.

    Every level drives both clocks of the next one from its own second clock. So, if they all come from the same clock
    and something delays the second of two shared inputs, the delay grows with every level.
    """
    ca = Input(logic)
    cb = Input(logic)
    d = Input(Unsigned(8))
    q = Output(Unsigned(8))
    def construct(self, depth: int):
        self.depth = depth
    def body(self):
        x = Reg(self.d, clock_port=self.ca)
        y = Reg((x + 1)[7:0], clock_port=self.cb)
        z = Reg(y ^ x, clock_port=self.ca)
        if self.depth > 1:
            inner = _ClockCrossing(self.depth - 1)
            inner.ca <<= self.cb
            inner.cb <<= self.cb
            inner.d <<= z
            z = inner.q
        self.q <<= Reg(z ^ y, clock_port=self.ca)

def _single_clock_crossing(clk, d, depth):
    """The same registers as in _ClockCrossing, but without any module boundaries: there's only one clock here"""
    x = Reg(d, clock_port=clk)
    y = Reg((x + 1)[7:0], clock_port=clk)
    z = Reg(y ^ x, clock_port=clk)
    if depth > 1:
        z = _single_clock_crossing(clk, z, depth - 1)
    return Reg(z ^ y, clock_port=clk)

def _divided_clock(m):
    div = Wire(logic)
    div <<= Reg(Select(m.init, div ^ 1, 0), clock_port=m.clk)
    return div

_shared_clock_sources = {
    "direct": lambda m: m.clk,
    "inverted": lambda m: ~m.clk,
    "gated": lambda m: m.clk & NegReg(m.en, clock_port=m.clk),
    "muxed": lambda m: Select(NegReg(m.en, clock_port=m.clk), m.clk, m.clk & NegReg(_divided_clock(m), clock_port=m.clk)),
    "divided": _divided_clock,
}

def _shared_clock_top(source: str, stimulus: str = "normal"):
    depth = 2
    class Top(Module):
        clk = Input(logic)
        init = Input(logic) # Not called rst: only some of the registers would bind to that
        en = Input(logic)
        d = Input(Unsigned(8))
        q = Output(Unsigned(8))
        expected = Output(Unsigned(8))

        def body(self):
            self.c = Wire(logic)
            self.c <<= _shared_clock_sources[source](self)
            self.dut = _ClockCrossing(depth)
            self.dut.ca <<= self.c
            self.dut.cb <<= self.c
            self.dut.d <<= self.d
            self.q <<= self.dut.q
            self.expected <<= _single_clock_crossing(self.c, self.d, depth)

        def simulate(self):
            from random import Random
            random = Random(1)
            # (time, clk, init, en, d, q, expected) at the end of every clock phase
            self.trace = []
            def sample(now):
                self.trace.append((now,) + tuple(
                    None if port.sim_value is None else int(port.sim_value)
                    for port in (self.clk, self.init, self.en, self.d, self.q, self.expected)
                ))
            self.clk <<= 0
            self.en <<= 0
            self.init <<= 1
            self.d <<= 0
            now = 0
            for cycle in range(200):
                if stimulus == "scheduled":
                    # The clock changes on its own, before anything else gets to run at that time
                    edge = now + 5
                    self.clk._set_sim_val(1, when=edge)
                    now = yield 4
                    sample(now)
                    now = yield 1
                    assert now == edge
                else:
                    now = yield 5
                    sample(now)
                    self.clk <<= 1
                if stimulus == "data_with_clock" and cycle % 50 == 49:
                    self.d <<= random.randrange(256)
                if stimulus == "glitch" and cycle % 50 == 49:
                    yield 0
                    self.clk <<= 0
                    yield 0
                    self.clk <<= 1
                now = yield 5
                sample(now)
                self.clk <<= 0
                now = yield 1
                self.init <<= cycle < 3
                self.en <<= cycle > 5 and random.random() < 0.7
                self.d <<= random.randrange(256)
    return Top

def _simulate_shared_clock(source: str, stimulus: str = "normal"):
    with Netlist().elaborate() as netlist:
        top = _shared_clock_top(source, stimulus)()
    netlist.simulate(os.devnull)
    # Make sure that we've indeed tested something
    assert len(set(entry[-1] for entry in top.trace if entry[-1] is not None)) > 10
    return netlist, top.trace

@pytest.mark.parametrize("stimulus", ["normal", "data_with_clock", "glitch", "scheduled"])
@pytest.mark.parametrize("source", _shared_clock_sources.keys())
def test_shared_clock_race_sim(source, stimulus):
    """
    Two clock inputs driven by the same clock must see its edges at the same time in simulation
    """
    _, trace = _simulate_shared_clock(source, stimulus)
    for now, *_, q, expected in trace:
        assert q == expected, f"at {now}"

def test_net_break_buffers_are_not_simulated(monkeypatch, tmp_path):
    """
    The buffers that break up nets must not run, but the nets on both sides of them must be in the VCD file with the same values
    """
    from silicon.trivial_adaptor import TrivialAdaptor
    def simulate(self):
        raise AssertionError("buffer is simulated")
        yield
    monkeypatch.setattr(TrivialAdaptor, "simulate", simulate)

    class Inner(Module):
        a = Input(Unsigned(8))
        b = Input(Unsigned(8))
        y = Output(Unsigned(8))
        def body(self):
            self.y <<= self.a ^ self.b
    class Middle(Module):
        a = Input(Unsigned(8))
        b = Input(Unsigned(8))
        y = Output(Unsigned(8))
        def body(self):
            self.inner = Inner()
            self.inner.a <<= self.b # Already buffered on the level above, needs another one here
            self.inner.b <<= self.b
            self.y <<= self.inner.y | self.a
    class Top(Module):
        x = Input(Unsigned(8))
        y = Output(Unsigned(8))
        def body(self):
            self.middle = Middle()
            self.middle.a <<= self.x
            self.middle.b <<= self.x
            self.y <<= self.middle.y
        def simulate(self):
            for value in (3, 200, None, 7):
                self.x <<= value
                yield 5
                for port in (self.middle.a, self.middle.b, self.middle.inner.a, self.middle.inner.b):
                    assert port.sim_value == value if value is not None else port.sim_value is None
                assert self.y.sim_value == value if value is not None else self.y.sim_value is None
    with Netlist().elaborate() as netlist:
        Top()
    assert sum(type(module) is TrivialAdaptor for module in netlist.modules) == 2
    vcd = tmp_path / "buffers.vcd"
    netlist.simulate(vcd)

    ids = {}
    changes = {}
    scope = []
    for line in vcd.read_text().splitlines():
        fields = line.split()
        if line.startswith("$scope"):
            scope.append(fields[2])
        elif line.startswith("$upscope"):
            scope.pop()
        elif line.startswith("$var"):
            ids[".".join(scope + [fields[4]])] = fields[3]
        elif line.startswith("b"):
            changes.setdefault(fields[1], []).append(fields[0])
    for name in ("Top.middle.a", "Top.middle.b", "Top.middle.inner.a", "Top.middle.inner.b"):
        assert changes[ids[name]] == changes[ids["Top.x"]], name
    assert len(changes[ids["Top.x"]]) >= 4

@pytest.mark.skipif(shutil.which("iverilog") is None, reason="needs Icarus Verilog")
@pytest.mark.parametrize("source", _shared_clock_sources.keys())
def test_shared_clock_race_rtl(source, tmp_path):
    """
    The same in the generated RTL: replay the simulation in Icarus
    """
    netlist, trace = _simulate_shared_clock(source)
    rtl = StrStream()
    netlist.generate(SystemVerilog(rtl))
    steps = "\n".join(
        f'clk = {clk}; #1 init = {init}; en = {en}; d = {d}; #4 $display("%0d %0d", q, expected);' for _, clk, init, en, d, _, _ in trace
    )
    testbench = f"""
        module tb;
            reg clk, init, en;
            reg [7:0] d;
            wire [7:0] q, expected;
            Top top(.*);
            initial begin
                {steps}
            end
        endmodule
    """
    (tmp_path / "test.sv").write_text(str(rtl) + testbench)
    subprocess.run(("iverilog", "-g2012", "-stb", "-o", tmp_path / "test.vvp", tmp_path / "test.sv"), check=True)
    result = subprocess.run(("vvp", tmp_path / "test.vvp"), check=True, capture_output=True, text=True)
    lines = result.stdout.splitlines()
    assert len(lines) == len(trace)
    compared = 0
    for line, (now, *_, sim_q, _) in zip(lines, trace):
        q, expected = line.split()
        assert q == expected, f"at {now}"
        if sim_q is not None:
            assert q == str(sim_q), f"at {now}"
            compared += 1
    assert compared > 100


class _UntypedAdd(Module):
    a = Input()
    b = Input()
    s = Output()
    def body(self):
        self.s <<= self.a + self.b

def test_shared_untyped_inputs():
    """
    Inputs that take their type from the source, driven by the same net, which has no type yet when the parent
    elaborates (the output of a gate): the XNet break must wait for the type
    """
    class Top(Module):
        x = Input(Unsigned(8))
        y = Input(Unsigned(8))
        o = Output()
        def body(self):
            both = self.x & self.y
            self.add = _UntypedAdd()
            self.add.a <<= both
            self.add.b <<= both
            self.o <<= self.add.s

    rtl = StrStream()
    with Netlist().elaborate() as netlist:
        Top()
    netlist.generate(SystemVerilog(rtl))
    body = re.search(r"^module _UntypedAdd.*?^endmodule", str(rtl), re.MULTILINE | re.DOTALL).group(0)
    assert re.search(r"assign s = a \+ b;", body), body

def test_shared_fsm_condition():
    """
    An FSM with the same condition on two transitions: its inputs are untyped, and the condition (a gate output)
    has no type yet when the parent elaborates
    """
    from enum import Enum
    class States(Enum):
        a = 0
        b = 1
        c = 2
        d = 3

    class Top(Module):
        clk = ClkPort()
        rst = RstPort()
        x = Input(logic)
        y = Input(logic)
        state = Output()
        def body(self):
            fsm = FSM()
            fsm.default_state <<= States.a
            go = self.x & self.y
            fsm.add_transition(States.a, go, States.b)
            fsm.add_transition(States.b, self.x, States.c)
            fsm.add_transition(States.c, go, States.d)
            fsm.add_transition(States.d, self.y, States.a)
            self.state <<= fsm.state

    rtl = StrStream()
    with Netlist().elaborate() as netlist:
        Top()
    netlist.generate(SystemVerilog(rtl))
    # Each transition uses its own input, not the first one driven by the same net
    assert re.search(r"state_a_selector = .*input_a_to_b", str(rtl)), str(rtl)
    assert re.search(r"state_c_selector = .*input_c_to_d", str(rtl)), str(rtl)
