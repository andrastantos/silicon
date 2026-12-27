#!/usr/bin/python3
import os
import sys
from pathlib import Path

sys.path.append(str(Path(__file__).parent))
sys.path.append(str(Path(__file__).parent / ".."))

from silicon import *
from silicon.port import Junction
import pytest

"""
Elaboration has to deal with modules with a lot of sub-modules in reasonable time
"""

class _Stage(Module):
    a = Input()
    b = Input()
    y = Output()
    def body(self):
        self.y <<= self.a ^ self.b

def _chain(length: int, backwards: bool):
    class Chain(Module):
        a = Input(Unsigned(8))
        b = Input(Unsigned(8))
        y = Output(Unsigned(8))
        def body(self):
            stages = [_Stage() for _ in range(length)]
            order = range(length)
            for idx in reversed(order) if backwards else order:
                stages[idx].a <<= self.a if idx == 0 else stages[idx - 1].y
                stages[idx].b <<= self.b
            self.y <<= stages[-1].y
    return Chain

def _elaborate(top_class):
    with Netlist().elaborate() as netlist:
        top = top_class()
    return netlist, top

@pytest.mark.parametrize("backwards", [False, True])
def test_long_chain(backwards, monkeypatch):
    """
    The type of each stage is only known once the previous one is elaborated. The work has to be proportional to the length of
    the chain, not to its square. Counts function calls instead of measuring time to be reliable.
    """
    calls = 0
    original = Junction.get_local_sinks
    def counted(self, *args, **kwargs):
        nonlocal calls
        calls += 1
        return original(self, *args, **kwargs)
    monkeypatch.setattr(Junction, "get_local_sinks", counted)

    counts = []
    for length in (20, 40):
        calls = 0
        _, top = _elaborate(_chain(length, backwards))
        assert top.y.get_net_type() is Unsigned(8)
        counts.append(calls)
    assert counts[0] > 0
    assert counts[1] < counts[0] * 2.5

def test_chain_with_feedback():
    """Types must also get through wires and registers used before they are driven, and to members of structs"""
    class Pair(Struct):
        x = Unsigned(8)
        w = Unsigned(8)
    class Swap(Module):
        p = Input()
        q = Output()
        def body(self):
            swapped = Wire(self.p.get_net_type())
            swapped.x <<= self.p.w
            swapped.w <<= self.p.x
            self.q <<= swapped
    results = []
    class Top(Module):
        clk = ClkPort()
        p = Input(Pair)
        q = Output(Pair)
        def body(self):
            feedback = Wire(Unsigned(8))
            untyped = Wire()
            swap1 = Swap()
            swap1.p <<= self.p
            swap2 = Swap()
            untyped <<= swap1.q
            swap2.p <<= untyped
            stage = _Stage()
            stage.a <<= feedback
            stage.b <<= feedback # Shared source: always gives 0
            feedback <<= Reg(swap2.q.x if swap2.q.is_specialized() else self.p.x)
            result = Wire(Pair)
            result.x <<= feedback
            result.w <<= stage.y
            self.q <<= result
            self.r = Wire(Pair)
            self.r <<= swap2.q
        def simulate(self):
            for i in range(5):
                self.clk <<= 0
                self.p.x <<= i + 1
                self.p.w <<= 100 + i
                yield 5
                self.clk <<= 1
                yield 5
                results.append(tuple(int(value.sim_value) for value in (self.q.x, self.q.w, self.r.x, self.r.w)))
    netlist, _ = _elaborate(Top)
    netlist.simulate("/dev/null")
    assert results == [(i + 1, 0, i + 1, 100 + i) for i in range(5)]

def test_untyped_wire_loop():
    """There's no way to tell the type here, but that needs to be reported"""
    class Top(Module):
        b = Input(Unsigned(8))
        y = Output(Unsigned(8))
        def body(self):
            wire1 = Wire()
            wire2 = Wire()
            wire1 <<= wire2
            wire2 <<= wire1
            stage = _Stage()
            stage.a <<= wire1
            stage.b <<= self.b
            self.y <<= stage.y
    with pytest.raises(SyntaxErrorException, match="Can't determine net types"):
        _elaborate(Top)

class _DefaultInput(Module):
    a = Input(Unsigned(4))
    b = Input(default_value=3)
    y = Output()
    def body(self):
        self.y <<= self.a + self.b

class _OnlyDefaultInput(Module):
    b = Input(default_value=3)
    y = Output()
    def body(self):
        self.y <<= self.b

@pytest.mark.parametrize("sub_class, expected", ((_DefaultInput, 8), (_OnlyDefaultInput, 3)))
def test_untyped_default_value(sub_class, expected: int):
    """
    An untyped, unconnected input gets its type from its default value, even if nothing else is left to elaborate
    """
    results = []
    class Top(Module):
        a = Input(Unsigned(4))
        y = Output(Unsigned(8))
        def body(self):
            self.sub = sub_class()
            if sub_class is _DefaultInput:
                self.sub.a <<= self.a
            self.y <<= self.sub.y
        def simulate(self):
            self.a <<= 5
            yield 10
            results.append(self.y.sim_value)

    netlist, _ = _elaborate(Top)
    rtl = StrStream()
    netlist.generate(SystemVerilog(rtl))
    assert "2'h3" in str(rtl)
    netlist.simulate(os.devnull)
    assert results == [expected]

def test_untyped_input_error():
    """An input without a type, a source or a default value is an error, which names the input"""
    class Top(Module):
        y = Output(Unsigned(8))
        def body(self):
            self.stage = _Stage()
            self.y <<= self.stage.y

    with pytest.raises(SyntaxErrorException) as error:
        _elaborate(Top)
    message = " ".join(str(error.value).split())
    assert "Can't determine net types for" in message and "Top.stage.a" in message and "Top.stage.b" in message


if __name__ == "__main__":
    pytest.main([__file__])
