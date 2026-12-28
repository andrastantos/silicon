#!/usr/bin/python3
"""
Tests for modules that are simulated by a function, generated from their 'get_sim_expressions' method. See silicon/sim_compiler.py
"""
import sys
from pathlib import Path
sys.path.append(str(Path(__file__).parent / ".."))

from typing import *

import pytest
from silicon import *
from silicon import gates
from silicon import sim_compiler
from silicon.exceptions import SimulationException, SyntaxErrorException

import itertools
import os
from enum import Enum

class Color(Enum):
    red = 0
    green = 2
    blue = 5

def simulate(top_class, compiled, vcd=os.devnull):
    with Netlist().elaborate() as netlist:
        top = top_class()
    netlist.simulate(vcd, compiled=compiled)
    return top

@pytest.fixture
def compiled_types(monkeypatch):
    """The types of all the modules that got compiled"""
    ret_val = []
    original = sim_compiler.compile_module
    def compile_module(module, *args, **kwargs):
        compiled = original(module, *args, **kwargs)
        if compiled is not None:
            ret_val.append(type(module))
        return compiled
    import silicon.simulator
    monkeypatch.setattr(silicon.simulator, "compile_module", compile_module)
    return ret_val

U1, U2, U3, S2, S3 = Unsigned(1), Unsigned(2), Unsigned(3), Signed(2), Signed(3)
R = Number(min_val=1, max_val=5) # Not the full range of its bits
SR = Number(min_val=-3, max_val=1)
F = Number(length=3, signed=True, precision=1)
E = EnumNet(Color)

n_input_gates = ("and_gate", "nand_gate", "or_gate", "nor_gate", "xor_gate", "sum_gate", "prod_gate")
unary_gates = ("not_gate", "neg_gate", "abs_gate", "bool_gate")
binary_gates = ("sub_gate", "lt_gate", "le_gate", "eq_gate", "ne_gate", "gt_gate", "ge_gate")
shift_gates = ("lshift_gate", "rshift_gate")

gate_inputs = [
    *((gate, types) for gate in n_input_gates for types in ((U2, U3), (U3, S2), (S2, S3), (R, SR), (F, F), (U1, U2, S3), (U2, 5), (S3, -2), (E, U3), (E, U1))),
    *((gate, (net_type, )) for gate in unary_gates for net_type in (U1, U3, S3, R, SR, F, E)),
    *((gate, types) for gate in binary_gates for types in ((U2, U3), (U3, S2), (S3, S2), (R, SR), (F, F), (F, U2), (U3, 2), (-1, S3), (E, U3), (E, E), (E, Color.green))),
    *((gate, types) for gate in shift_gates for types in ((U3, U2), (S3, U2), (R, R), (F, U2), (U3, 1), (1, U2))),
]

def all_values(net_type):
    """All the values an input can have, including X"""
    if net_type is E:
        return (None, *Color)
    return (None, *(Number.NetValue(v, net_type.precision) for v in range(net_type.min_sim_val, net_type.max_sim_val + 1)))

@pytest.mark.parametrize("gate_name,types", gate_inputs, ids=lambda x: x if isinstance(x, str) else ",".join(str(getattr(t, "__name__", t)) for t in x))
def test_gates(gate_name, types, compiled_types):
    """
    Compiled gates must give the same result as their 'simulate' method for every possible combination of inputs
    """
    gate_type = getattr(gates, gate_name)
    is_port = tuple(isinstance(t, type) for t in types)
    results = []

    class Top(Module):
        def body(self):
            self.ins = tuple(Wire(t) if p else t for t, p in zip(types, is_port))
            self.o = Wire()
            self.o <<= gate_type(*self.ins)

        def simulate(self):
            values = []
            results.append(values)
            for inputs in itertools.product(*(all_values(t) if p else (None, ) for t, p in zip(types, is_port))):
                # Start from X every time, so that all results have to change the output
                for new_values in ((None, ) * len(inputs), inputs):
                    for wire, value, p in zip(self.ins, new_values, is_port):
                        if p:
                            wire <<= value
                    yield 1
                value = self.o.sim_value
                values.append((inputs, value if value is None or type(value) is int else (value.value, value.precision)))

    simulate(Top, compiled=False)
    assert compiled_types == []
    simulate(Top, compiled=True)
    # Fractional numbers are always simulated by the 'simulate' method
    assert compiled_types == ([] if any(t is F for t in types) else [gate_type])
    for (inputs, expected), (_, value) in zip(*results):
        assert type(value) is type(expected) and value == expected, f"{inputs}"
    assert any(value is None for _, value in results[0])
    assert any(value is not None for _, value in results[0])

@pytest.mark.parametrize("compiled", (False, True))
def test_register_sees_old_value(compiled):
    """
    The outputs of compiled modules change right away, and not after everything in the same rank is done. A register must still sample
    the value from before the clock edge.
    """
    values = []
    class Top(Module):
        def body(self):
            self.clk = Wire(logic)
            self.rst = Wire(logic)
            self.cnt = Wire(Unsigned(4))
            self.next_cnt = Wire(Unsigned(4))
            self.next_cnt <<= (self.cnt + 1)[3:0]
            self.cnt <<= Reg(self.next_cnt, clock_port=self.clk, reset_port=self.rst, reset_value_port=3)
            self.inverted = Wire(Unsigned(4))
            self.inverted <<= ~self.cnt
            self.captured = Wire(Unsigned(4))
            self.captured <<= Reg(self.inverted, clock_port=self.clk)

        def simulate(self):
            self.clk <<= 0
            self.rst <<= 1
            yield 10
            for _ in range(5):
                self.clk <<= 1
                yield 5
                values.append((self.cnt.sim_value, self.next_cnt.sim_value, self.inverted.sim_value, self.captured.sim_value))
                self.rst <<= 0
                yield 5
                self.clk <<= 0
                yield 10

    simulate(Top, compiled)
    assert values == [(3, 4, 12, 0), (4, 5, 11, 12), (5, 6, 10, 11), (6, 7, 9, 10), (7, 8, 8, 9)]

def test_waveform(tmp_path):
    """
    Everything must be in the VCD file at the same time, with the same value
    """
    class Top(Module):
        def body(self):
            self.a = Wire(Unsigned(3))
            self.b = Wire(Unsigned(3))
            self.total = Wire(Unsigned(4))
            self.total <<= self.a + self.b
            self.less = Wire(logic)
            self.less <<= (self.a < self.b) & (self.total != 5)
            self.always_one = Wire(logic)
            self.always_one <<= (self.a & 0) == 0

        def simulate(self):
            yield 5
            for value in (3, 1, 7, None, 6, 0):
                self.a <<= value
                yield 3
                self.b <<= 4 if value is None else 7 - value
                yield 3

    files = []
    for compiled in (False, True):
        files.append(tmp_path / f"{compiled}.vcd")
        simulate(Top, compiled, files[-1])
    def get_changes(file):
        # Changes at the same time can come in any order
        changes = {}
        now = None
        for line in file.read_text().split("$enddefinitions $end")[1].splitlines():
            if line.startswith("#"):
                now = line
            changes.setdefault(now, []).append(line)
        return {time: sorted(lines) for time, lines in changes.items()}
    assert get_changes(files[0]) == get_changes(files[1])

class Majority(Module):
    """A user-defined module without a 'simulate' method"""
    a = Input(logic)
    b = Input(logic)
    c = Input(logic)
    o = Output(logic)
    def is_combinational(self):
        return True
    def get_sim_expressions(self, value_of):
        a, b, c = value_of(self.a), value_of(self.b), value_of(self.c)
        return {self.o: f"{a} + {b} + {c} >= 2"} # This is a bool, that needs to be converted
    def get_unknown_sim_value(self, output):
        values = tuple(port.sim_value for port in (self.a, self.b, self.c))
        return next((value for value in (0, 1) if values.count(value) >= 2), None)

@pytest.mark.parametrize("compiled", (False, True))
def test_user_module(compiled):
    results = {}
    class Top(Module):
        def body(self):
            self.ins = tuple(Wire(logic) for _ in range(3))
            self.o = Wire(logic)
            self.o <<= Majority(*self.ins)
        def simulate(self):
            for values in itertools.product((0, 1, None), repeat=3):
                for wire, value in zip(self.ins, values):
                    wire <<= value
                yield 1
                results[values] = self.o.sim_value

    simulate(Top, compiled)
    assert len(results) == 27
    for values, result in results.items():
        assert result == (1 if values.count(1) >= 2 else 0 if values.count(0) >= 2 else None), values
        assert result is None or type(result) is int

def test_overridden_methods(compiled_types):
    """
    If a sub-class changes how a module is simulated, the expression it inherits is not valid anymore
    """
    class OtherSimulate(gates.and_gate):
        def simulate(self):
            while True:
                yield tuple(self.get_inputs().values())
                self.output_port <<= 1
    class OtherOp(gates.xor_gate):
        def sim_op(self, next_value, partial_output):
            return 1
    class OtherFinalOp(gates.or_gate):
        def final_sim_op(self, output):
            return 1
    class OtherExpression(OtherOp):
        def get_sim_expressions(self, value_of):
            return {self.output_port: "1"}
    class Same(gates.nor_gate):
        pass

    results = []
    class Top(Module):
        def body(self):
            self.a = Wire(logic)
            self.outs = []
            for gate in (OtherSimulate, OtherOp, OtherFinalOp, OtherExpression, Same):
                wire = Wire(logic)
                wire <<= gate(self.a, self.a)
                self.outs.append(wire)
        def simulate(self):
            self.a <<= 0
            yield 1
            results.append([out.sim_value for out in self.outs])

    simulate(Top, True)
    assert set(compiled_types) == {OtherExpression, Same}
    assert len(compiled_types) == 2
    simulate(Top, False)
    assert results == [[1, 1, 1, 1, 1]] * 2

def make_top(expression, net_type=Unsigned(4), output_type=Unsigned(4), value=9, combinational=True):
    class BadModule(Module):
        input_port = Input(net_type)
        output_port = Output(output_type)
        def is_combinational(self):
            return combinational
        def get_sim_expressions(self, value_of):
            return {} if expression is None else {self.output_port: expression.format(value_of(self.input_port))}
    class Top(Module):
        def body(self):
            self.i = Wire(net_type)
            self.o = Wire(output_type)
            self.o <<= BadModule(self.i)
        def simulate(self):
            self.i <<= value
            yield 1
    return Top

@pytest.mark.parametrize("kwargs,exception,message", (
    (dict(expression="{} + 7"), SimulationException, "outside of the representable range"),
    (dict(expression="{} +"), SyntaxErrorException, "invalid expression for output 'output_port'"),
    (dict(expression=None), SimulationException, "returned no expressions"),
    (dict(expression="{}", net_type=Number(length=5, signed=False, precision=1)), SimulationException, "inputs must be integers"),
    (dict(expression="1", output_type=Number(length=5, signed=False, precision=1)), SimulationException, "outputs must be integers"),
    (dict(expression="{}", combinational=False), SimulationException, "must be combinational"),
))
@pytest.mark.parametrize("compiled", (False, True))
def test_errors(kwargs, exception, message, compiled):
    """
    There's no 'simulate' method to fall back to in these cases
    """
    with pytest.raises(exception) as ex:
        simulate(make_top(**kwargs), compiled)
    assert message in " ".join(str(ex.value).split())

class MultiOutput(Module):
    """Outputs that depend on different inputs, and one that doesn't depend on any"""
    a = Input(Unsigned(2))
    b = Input(Signed(2))
    c = Input(E)
    total = Output(Signed(4))
    is_a = Output(logic)
    both = Output(logic)
    fixed = Output(Unsigned(3))
    unused = Output(Unsigned(3))
    def is_combinational(self):
        return True
    def get_sim_expressions(self, value_of):
        a, b, c = value_of(self.a), value_of(self.b), value_of(self.c)
        return { # The order doesn't matter
            self.both: f"{b} != 0 and {c} != 0",
            self.total: f"{a} + {b}",
            self.fixed: "6",
            self.is_a: f"{a} != 0",
            self.unused: c,
        }
    def get_unknown_sim_value(self, output):
        if output is self.both and (self.b.sim_value == 0 or self.c.sim_value == 0):
            return 0
        return None

class InterpretedMultiOutput(MultiOutput):
    def simulate(self):
        while True:
            a, b, c = self.a.sim_value, self.b.sim_value, self.c.sim_value
            self.total <<= None if a is None or b is None else a + b
            self.is_a <<= None if a is None else int(a != 0)
            self.both <<= 0 if b == 0 or c == 0 else None if b is None or c is None else 1
            self.fixed <<= 6
            self.unused <<= None if c is None else c.value
            yield self.a, self.b, self.c

@pytest.mark.parametrize("compiled", (False, True))
def test_multiple_outputs(compiled, compiled_types):
    results = []
    class Top(Module):
        def body(self):
            self.wa, self.wb, self.wc = Wire(Unsigned(2)), Wire(Signed(2)), Wire(E)
            self.dut = MultiOutput()
            self.expected = InterpretedMultiOutput()
            self.dut.a <<= self.wa
            self.dut.b <<= self.wb
            self.dut.c <<= self.wc
            self.expected.a <<= self.wa
            self.expected.b <<= self.wb
            self.expected.c <<= self.wc
            # Something that uses more than one of the outputs
            self.combined = Wire()
            self.combined <<= self.dut.total + self.dut.is_a
        def simulate(self):
            for a, b, c in itertools.product((None, 0, 1, 2, 3), (None, -2, -1, 0, 1), (None, *Color)):
                self.wa <<= a
                self.wb <<= b
                self.wc <<= c
                yield 1
                values, expected = (
                    tuple(port.sim_value for port in (m.total, m.is_a, m.both, m.fixed, m.unused)) for m in (self.dut, self.expected)
                )
                assert values == expected, (a, b, c)
                assert self.combined.sim_value == (None if None in values[:2] else values[0] + values[1])
                results.append(values)

    simulate(Top, compiled)
    assert MultiOutput in compiled_types and InterpretedMultiOutput not in compiled_types
    assert len(results) == 100
    assert (None, 1, 0, 6, 0) in results # Only b is X: that doesn't make every output X

@pytest.mark.parametrize("expressions,message", (
    (lambda self, value_of: {self.x: value_of(self.i)}, "every output. Missing: y, z"),
    (lambda self, value_of: {self.x: "1", self.y: "1", self.z: "1", self.i: "1"}, "not an output of the module"),
    (lambda self, value_of: {self.x: "1", self.y: "1", "z": "1"}, "not an output of the module"),
    (lambda self, value_of: {self.x: "1", self.y: 1, self.z: "1"}, "must return a string for output 'y', not 1"),
    (lambda self, value_of: "1", "must return a dictionary"),
    (lambda self, value_of: None, "must return a dictionary"),
    (lambda self, value_of: {self.x: "1", self.y: value_of(self.x), self.z: "1"}, "can only use the value of inputs"),
    (lambda self, value_of: {self.x: "1", self.y: "1 +", self.z: "1"}, "invalid expression for output 'y': '1 +'"),
))
@pytest.mark.parametrize("has_simulate", (False, True))
def test_multiple_output_errors(expressions, message, has_simulate):
    """
    These are mistakes, even if there's a 'simulate' method to fall back to.
    """
    class Bad(Module):
        i = Input(logic)
        x = Output(logic)
        y = Output(logic)
        z = Output(logic)
        def is_combinational(self):
            return True
        if has_simulate:
            def simulate(self):
                yield self.i
        get_sim_expressions = expressions
    class Top(Module):
        def body(self):
            self.w = Wire(logic)
            self.dut = Bad()
            self.dut.i <<= self.w
        def simulate(self):
            self.w <<= 1
            yield 1
    with pytest.raises(SyntaxErrorException) as ex:
        simulate(Top, True)
    assert message in " ".join(str(ex.value).split())
    if has_simulate:
        simulate(Top, False) # The expressions aren't used

def test_no_outputs():
    class NoOutput(Module):
        i = Input(logic)
        def is_combinational(self):
            return True
        def simulate(self):
            while True:
                yield self.i
                seen.append(self.i.sim_value)
        def get_sim_expressions(self, value_of):
            return {}
    class Top(Module):
        def body(self):
            self.w = Wire(logic)
            self.dut = NoOutput()
            self.dut.i <<= self.w
        def simulate(self):
            self.w <<= 1
            yield 1
    seen = []
    simulate(Top, True)
    assert seen == [1]

def test_multiple_output_types():
    """
    Every output is checked against its own type
    """
    class Bad(Module):
        i = Input(logic)
        wide = Output(Unsigned(4))
        narrow = Output(logic)
        def is_combinational(self):
            return True
        def get_sim_expressions(self, value_of):
            return {self.wide: "9", self.narrow: f"{value_of(self.i)} + 1"}
    class Top(Module):
        def body(self):
            self.w = Wire(logic)
            self.dut = Bad()
            self.dut.i <<= self.w
        def simulate(self):
            self.w <<= 0
            yield 1
            values.append((self.dut.wide.sim_value, self.dut.narrow.sim_value))
            self.w <<= 1
            yield 1
    values = []
    with pytest.raises(SimulationException) as ex:
        simulate(Top, True)
    assert "outside of the representable range" in " ".join(str(ex.value).split())
    assert "narrow" in str(ex.value)
    assert values == [(9, 1)]
