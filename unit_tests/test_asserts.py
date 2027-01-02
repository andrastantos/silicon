#!/usr/bin/python3
"""
Assertions in the generated code: they have to fail for the same inputs, and at the same time as in simulation
"""
import sys
from pathlib import Path
import re
import shutil
import subprocess
import itertools
from concurrent.futures import ThreadPoolExecutor

import pytest

sys.path.append(str(Path(__file__).parent / ".."))

from silicon import *

X = None

requires_iverilog = pytest.mark.skipif(shutil.which("iverilog") is None or shutil.which("vvp") is None, reason="needs Icarus Verilog")

def _generate(top_class, back_end_type=SystemVerilog, **switches):
    back_end = back_end_type(StrStream())
    for name, value in switches.items():
        setattr(back_end, name, value)
    with Netlist().elaborate() as netlist:
        top_class()
    netlist.generate(back_end)
    return str(back_end.stream_class)

def _create_top(assert_type, net_type, has_reset, operation, steps, log):
    class top(Module):
        clk = ClkPort()
        a = Input(net_type)
        b = Input(net_type)
        y = Output()
        if has_reset:
            rst = RstPort()

        def body(self):
            self.y <<= self.a
            assert_type(operation(self), "It failed")

        def simulate(self):
            for clk, rst, a, b in steps:
                self.clk <<= clk
                if has_reset:
                    self.rst <<= rst
                self.a <<= a
                self.b <<= b
                yield 5
            log.append("done")
    return top

def _run_silicon(top):
    try:
        Build.simulation(top, False)
    except SimulationException as error:
        return int(re.search(r"It failed at (\d+)", " ".join(str(error).split()))[1])
    return None

def _compile_verilog(rtl, tmp_path, net_type, has_reset):
    """
    The test-bench reads the steps from a file, so there's no need to compile it for each of them
    """
    bits = net_type.get_num_bits()
    (tmp_path / "test.sv").write_text(rtl + f"""
        `timescale 1ns/1ns
        module tb;
            logic clk, rst;
            logic {"signed" if net_type.signed else ""} [{bits - 1}:0] a, b;
            logic [{2 * bits + 1}:0] steps[0:99];
            integer count;
            reg [8 * 20:1] file;
            top dut(.clk(clk), .a(a), .b(b){", .rst(rst)" if has_reset else ""});
            initial begin
                if (!$value$plusargs("count=%d", count) || !$value$plusargs("file=%s", file)) $finish;
                $readmemb(file, steps, 0, count - 1);
                for (integer idx = 0; idx < count; idx = idx + 1) begin
                    // The data comes before the clock, so there's no race
                    {{rst, a, b}} = steps[idx][{2 * bits}:0];
                    clk = steps[idx][{2 * bits + 1}];
                    #5;
                end
                $display("DONE");
                $finish;
            end
        endmodule
    """)
    subprocess.run(("iverilog", "-g2012", "-stb", "-o", "test.vvp", "test.sv"), check=True, cwd=tmp_path)

def _run_verilog(tmp_path, file_name, net_type, steps):
    def literal(value, bits):
        return "x" * bits if value is None else f"{value % (1 << bits):0{bits}b}"
    bits = net_type.get_num_bits()
    (tmp_path / file_name).write_text("".join(f"{literal(clk, 1)}{literal(rst, 1)}{literal(a, bits)}{literal(b, bits)}\n" for clk, rst, a, b in steps))
    output = subprocess.run(("vvp", "-n", "test.vvp", f"+count={len(steps)}", f"+file={file_name}"), capture_output=True, text=True, cwd=tmp_path).stdout
    if "DONE" in output:
        assert "It failed" not in output
        return None
    assert "It failed" in output
    return int(re.search(r"Time: (\d+)", output)[1])

def _compare(tmp_path, assert_type, net_type, has_reset, operation, all_steps):
    """
    Returns the times of the failures for each of the stimuli in 'all_steps', after checking that they are the same in both simulators
    """
    log = []
    steps = [] # Changes for every simulation, the module stays the same
    top = _create_top(assert_type, net_type, has_reset, operation, steps, log)
    _compile_verilog(_generate(top), tmp_path, net_type, has_reset)
    failures = []
    for steps[:] in all_steps:
        log.clear()
        failure = _run_silicon(top)
        assert (failure is None) == (log == ["done"])
        failures.append(failure)
    with ThreadPoolExecutor(4) as pool:
        verilog_failures = list(pool.map(lambda item: _run_verilog(tmp_path, f"steps_{item[0]}.txt", net_type, item[1]), enumerate(all_steps)))
    assert verilog_failures == failures
    return failures

@requires_iverilog
@pytest.mark.parametrize("assert_type", (AssertOnPosClk, AssertOnNegClk))
@pytest.mark.parametrize("rst", (None, (1, 0, 0), (1, 1, 0), (1, 1, 1), (0, 0, 0), (X, X, 0), (X, 0, 0), (0, X, 1), (1, 0, 1)))
def test_assert_matches_simulation(tmp_path, assert_type, rst):
    """
    Goes through all combinations of 0, 1 and X in three clock cycles
    """
    first, second = (0, 1) if assert_type is AssertOnPosClk else (1, 0)
    all_steps = []
    for values in itertools.product((0, 1, X), repeat=3):
        steps = []
        for cycle, value in enumerate(values):
            reset = 0 if rst is None else rst[cycle]
            # The value is the opposite at the other edge, where it shouldn't matter
            steps += [(first, reset, value, 0), (second, reset, value, 0), (second, reset, 0 if value == 1 else 1, 0)]
        all_steps.append(steps)
    failures = _compare(tmp_path, assert_type, logic, rst is not None, lambda s: s.a, all_steps)
    assert None in failures
    assert rst == (1, 1, 1) or len(set(failures)) > 1

@requires_iverilog
@pytest.mark.parametrize("net_type, operation", (
    (Unsigned(2), lambda s: s.a),
    (Signed(2), lambda s: s.a),
    (Unsigned(2), lambda s: s.a == s.b),
    (Unsigned(2), lambda s: s.a | s.b),
    (Unsigned(2), lambda s: (s.a > s.b) | (s.a == 0)),
    # These need an extra bit: 2 + 2 is not 0
    (Unsigned(2), lambda s: s.a + s.b),
    (Signed(2), lambda s: s.a + s.b),
    (Signed(2), lambda s: s.a - s.b),
    (Unsigned(2), lambda s: s.a << 1),
    (Unsigned(2), lambda s: s.a[1]),
    (Unsigned(2), lambda s: Select(s.a[0], s.b, s.a)),
))
@pytest.mark.parametrize("assert_type", (AssertOnClk, AssertAlways))
def test_assert_conditions(tmp_path, net_type, operation, assert_type):
    """
    The condition is true if it isn't 0, even if it has more than one bit
    """
    values = range(net_type.min_val, net_type.max_val + 1)
    all_steps = [((0, 0, a, b), (1, 0, a, b)) for a, b in itertools.product(values, values)]
    assert set(_compare(tmp_path, assert_type, net_type, False, operation, all_steps)) == {None, 5 if assert_type is AssertOnClk else 0}

@requires_iverilog
@pytest.mark.parametrize("has_reset", (False, True))
def test_assert_always_matches_simulation(tmp_path, has_reset):
    """
    Goes through all combinations of 0, 1 and X for the condition and the reset
    """
    resets = tuple(itertools.product((0, 1, X), repeat=3)) if has_reset else ((0, 0, 0), )
    all_steps = [
        tuple((0, rst, value, 0) for rst, value in zip(rsts, values))
        for rsts in resets for values in itertools.product((0, 1, X), repeat=3)
    ]
    failures = _compare(tmp_path, AssertAlways, logic, has_reset, lambda s: s.a, all_steps)
    assert set(failures) == {None, 0, 5, 10}

@requires_iverilog
@pytest.mark.parametrize("operation", (
    # Always true, but the two sides don't change at the same time
    lambda s: s.a | (((s.a + 1)[0] ^ 1) ^ 1),
    lambda s: Select(s.rst, s.a, 1) | (((Select(s.rst, s.a, 1) + 1)[0] ^ 1) ^ 1),
    lambda s: (s.a ^ s.b) == (s.b ^ s.a),
))
def test_assert_always_glitches(tmp_path, operation):
    """
    Only the final value counts
    """
    def named_operation(s):
        # Every named net is an assignment of its own, so the changes take a few steps
        inverted = s.a ^ 1
        twice = inverted ^ 1
        condition = operation(s)
        return condition & ((twice == s.a) | 0)
    all_steps = [
        tuple((0, rst, value, other) for rst, value, other in zip((1, 0, 0), values, values[1:] + values[:1]))
        for values in itertools.product((0, 1), repeat=3)
    ]
    assert set(_compare(tmp_path, AssertAlways, logic, True, named_operation, all_steps)) == {None}

def test_assert_always_rtl():
    class top(Module):
        rst = RstPort()
        failed = Input(logic)
        other = Input(logic)
        y = Output(logic)
        def body(self):
            self.y <<= self.failed
            AssertAlways(self.failed, "first")
            AssertAlways(self.failed | self.other, "second")
            AssertAlways(self.other)
    rtl = _generate(top)
    assert "Generic" not in rtl
    assert """
`ifndef SYNTHESIS
`ifndef ALTERA_RESERVED_QIS
`ifdef FORMAL
always @(*) if (rst === 1'b0) assert (failed);
`else
generate if (1) begin : u
logic failed_;
/* verilator lint_off COMBDLY */
always_comb failed_ <= rst === 1'b0 && (failed) !== 1'b1;
/* verilator lint_on COMBDLY */
always @(failed_) assert (!failed_) else $fatal(1, "first");
end endgenerate
`endif
`endif
`endif
""" in rtl.replace("\t", "")
    assert re.search(r'"AssertAlways failed at test_asserts.py:\d+"', rtl)
    block_names = re.findall(r"begin : (\w+)", rtl)
    assert len(block_names) == 3 and len(set(block_names)) == 3

def test_assert_rtl():
    class top(Module):
        clk = ClkPort()
        rst = RstPort()
        a = Input(Unsigned(4))
        y = Output(Unsigned(4))
        def body(self):
            level = Reg(self.a)
            self.y <<= level
            AssertOnClk(level <= 10, "The level is too high")
            AssertOnNegClk(self.a != 3, 'A "strange" \\ 100% wrong\nmessage')
    rtl = _generate(top)
    assert "Generic" not in rtl
    assert """
`ifndef SYNTHESIS
`ifndef ALTERA_RESERVED_QIS
always @(posedge clk) if (rst === 1'b0) assert (level <= 4'ha)
`ifndef FORMAL
else $fatal(1, "The level is too high")
`endif
;
`endif
`endif
""" in rtl.replace("\t", "")
    assert "always @(negedge clk) if (rst === 1'b0) assert (a != 2'h3)" in rtl
    assert r'else $fatal(1, "A \"strange\" \\ 100%% wrong\nmessage")' in rtl

def test_assert_rtl_switch():
    """
    Without 'support_asserts', nothing is left of them
    """
    def create(has_assert):
        class top(Module):
            clk = ClkPort()
            a = Input(Unsigned(4))
            y = Output(Unsigned(4))
            def body(self):
                self.y <<= Reg(self.a)
                if has_assert:
                    AssertOnClk(self.a <= 10)
                    AssertAlways(self.a <= 10)
        return top
    assert _generate(create(True), support_asserts=False) == _generate(create(False))

@pytest.mark.parametrize("back_end_type, has_asserts", (
    (SystemVerilog, True),
    (YosysSystemVerilog, True),
    (VivadoSystemVerilog, True),
    (QuartusSystemVerilog, False),
    (GowinSystemVerilog, False),
))
def test_assert_rtl_back_ends(back_end_type, has_asserts):
    """
    Some of the synthesis tools don't do anything with assertions, but it's still possible to turn them on
    """
    class top(Module):
        clk = ClkPort()
        a = Input(Unsigned(4))
        y = Output(Unsigned(4))
        def body(self):
            self.y <<= Reg(self.a)
            AssertOnClk(self.a <= 10)
            AssertAlways(self.a <= 10)
    def generate(**switches):
        return _generate(top, back_end_type, **switches).count("assert (")
    assert generate() == (3 if has_asserts else 0) # 'AssertAlways' has two versions
    assert generate(support_asserts=True) == 3

def test_assert_rtl_only():
    """
    Modules that have nothing but asserts are fine, and so are expressions for the clock and the reset
    """
    class Checker(Module):
        clk = ClkPort()
        rst = RstPort()
        a = Input(logic)
        def body(self):
            AssertOnClk(self.a, "a")
            check = AssertOnClk(self.a, "b")
    class top(Module):
        clk = ClkPort()
        rst = RstPort()
        a = Input(logic)
        gate = Input(logic)
        y = Output(logic)
        def body(self):
            self.y <<= self.a
            self.checker = Checker(self.a)
            check = AssertOnClk.__globals__["GenericAssertOnClk"](EdgeType.Positive, "gated")(self.a, clk=self.clk & self.gate, rst=self.rst | self.gate)
    rtl = _generate(top)
    assert rtl.count("assert (a)") == 3
    assert "always @(posedge (clk & gate)) if ((rst | gate) === 1'b0) assert (a)" in rtl

def test_assert_default_message():
    """
    The generated code doesn't depend on where the source is
    """
    class top(Module):
        clk = ClkPort()
        a = Input(logic)
        y = Output(logic)
        def body(self):
            self.y <<= self.a
            AssertOnPosClk(self.a)
            AssertOnNegClk(self.a)
    rtl = _generate(top)
    assert re.search(r'"AssertOnPosClk failed at test_asserts.py:\d+"', rtl)
    assert re.search(r'"AssertOnNegClk failed at test_asserts.py:\d+"', rtl)
    assert str(Path(__file__).parent) not in rtl

@pytest.mark.parametrize("used_names, expected", (
    (("a", "b"), "failed"),
    (("_failed", "failed_2"), "failed"), # These are different names
    (("failed", "b"), "failed_"),
    (("failed_", "b"), "failed"),
    (("failed", "_failed"), "failed_"),
    (("failed", "failed_"), "failed__"),
))
@pytest.mark.parametrize("use_reset", (False, True))
def test_assert_always_net_name(used_names, expected, use_reset):
    """
    The extra net can't have the same name as any of the nets in the condition or the reset, otherwise it'd be used instead of those
    """
    def body(self):
        first, second = (getattr(self, name) for name in used_names)
        self.y <<= first
        if use_reset:
            GenericAssertAlways("It failed")(first, rst=second)
        else:
            AssertAlways(first | second)
    from silicon.sim_asserts import GenericAssertAlways
    top = type("top", (Module, ), {**{name: Input(logic) for name in used_names}, "y": Output(logic), "body": body})
    rtl = _generate(top)
    assert re.findall(r"logic (\w+);", rtl) == [expected]
    for name in used_names:
        assert re.search(rf"<= .*\b{name}\b", rtl)

def test_assert_always_block_names():
    """
    The names of the blocks are different from everything else in the module, even if that has names like the generated ones
    """
    class Inverter(Module):
        a = Input(logic)
        y = Output(logic)
        def body(self):
            self.y <<= ~self.a
    class top(Module):
        u = Input(logic)
        u1 = Input(logic)
        y = Output()
        def body(self):
            for _ in range(5):
                AssertAlways(self.u | self.u1)
            u2 = self.u ^ self.u1
            u3 = Inverter(a=u2)
            u5 = Reg(u2, clock_port=self.u1)
            self.y <<= u3 & u5
            AssertAlways(u5)
    rtl = _generate(top)
    block_names = re.findall(r"begin : (\w+)", rtl)
    assert len(block_names) == 6
    used_names = block_names + ["u", "u1", "u2", "u3", "u5"]
    assert len(set(used_names)) == len(used_names)
    for name in ("u2", "u3", "u5"):
        assert re.search(rf"\blogic {name};|Inverter {name} \(", rtl)
