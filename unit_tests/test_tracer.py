#!/usr/bin/python3
"""
Local variables of module bodies give their names to wires and instances
"""
import functools
import sys
from pathlib import Path
sys.path.append(str(Path(__file__).parent / ".."))

import pytest
from silicon import *


class _Leaf(Module):
    a = Input(logic)
    y = Output(logic)
    def body(self):
        leaf_wire = self.a ^ 1
        self.y <<= leaf_wire

def _generate(body, **attributes) -> str:
    Top = type("Top", (Module, ), dict(a=Input(logic), b=Input(logic), y=Output(logic), body=body, **attributes))
    rtl = StrStream()
    with Netlist().elaborate() as netlist:
        Top()
    netlist.generate(SystemVerilog(rtl))
    return str(rtl)

def _helper(a, b):
    helper_wire = a & b
    return helper_wire

def _simple_body(self):
    my_wire = self.a & self.b
    my_leaf = _Leaf()
    my_leaf.a <<= my_wire
    self.y <<= my_leaf.y

def test_local_names():
    rtl = _generate(_simple_body)
    assert "assign my_wire = a & b;" in rtl
    assert "_Leaf my_leaf (" in rtl
    assert "assign leaf_wire = " in rtl

def test_local_names_of_helpers():
    """Only the locals of the body itself count, not the ones of the functions it calls"""
    def body(self):
        result = _helper(self.a, self.b)
        self.y <<= result
    rtl = _generate(body)
    assert "assign result = a & b;" in rtl
    assert "helper_wire" not in rtl

def test_local_names_last_value():
    """Values at the end of the body are used, including the ones used in closures"""
    def body(self):
        first = self.a & self.b
        reused = first
        reused = first ^ self.a
        in_closure = reused | self.b
        gone = in_closure ^ self.b
        def get():
            return in_closure
        self.y <<= get() & gone
        del gone
    rtl = _generate(body)
    assert "assign first = a & b;" in rtl
    assert "assign reused = first ^ a;" in rtl
    assert "assign in_closure = reused | b;" in rtl
    assert "gone" not in rtl

def test_local_names_partial():
    """The body is not called directly from Python code"""
    def body(self, extra):
        my_wire = self.a & self.b
        self.y <<= my_wire
    rtl = _generate(functools.partialmethod(body, extra=1))
    assert "assign my_wire = a & b;" in rtl

def test_profile_hook_restored():
    """If someone else uses the profile hook, they should see matching calls and returns, and still be installed at the end"""
    calls = []
    unmatched = []
    def hook(frame, event, arg):
        if event == "call":
            calls.append(frame.f_code)
        elif event == "return":
            if len(calls) == 0 or calls.pop() is not frame.f_code:
                unmatched.append(frame.f_code.co_name)
    old_hook = sys.getprofile()
    sys.setprofile(hook)
    try:
        rtl = _generate(_simple_body)
        installed = sys.getprofile()
    finally:
        sys.setprofile(old_hook)
    assert installed is hook
    assert unmatched == []
    assert "assign my_wire = a & b;" in rtl

def test_profile_hook_removed_after_exception():
    def body(self):
        my_wire = self.a & self.b
        raise ValueError("on purpose")
    old_hook = sys.getprofile()
    with pytest.raises(Exception, match="on purpose"):
        _generate(body)
    assert sys.getprofile() is old_hook
    # Must not have any effect on the next one
    assert "assign my_wire = a & b;" in _generate(_simple_body)

def test_cprofile():
    """Names must also be right if elaboration gets profiled"""
    cProfile = pytest.importorskip("cProfile")
    profile = cProfile.Profile()
    profile.enable()
    try:
        rtl = _generate(_simple_body)
    finally:
        profile.disable()
    assert "assign my_wire = a & b;" in rtl
