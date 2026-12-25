#!/usr/bin/python3
"""
Local variables of module bodies give their names to wires and instances
"""
import functools
import re
import sys
from pathlib import Path
sys.path.append(str(Path(__file__).parent / ".."))

import pytest
from silicon import *
from silicon.tracer import Tracer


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
    """Methods and functions called from the body, directly or indirectly"""
    def method(self, value):
        method_wire = value & self.b
        method_leaf = _Leaf()
        method_leaf.a <<= method_wire
        self.attr_wire = method_leaf.y ^ self.a
        return _helper(self.attr_wire, value)
    def body(self):
        result = self.method(self.a)
        self.y <<= result ^ self.b
    rtl = _generate(body, method=method)
    assert "assign method_wire = a & b;" in rtl
    assert "_Leaf method_leaf (" in rtl
    assert "assign attr_wire = method_leaf_y ^ a;" in rtl
    # This one has a name in the body already
    assert "assign result = attr_wire & a;" in rtl
    assert "helper_wire" not in rtl
    # Arguments are only another name for something that the caller has
    assert "value" not in rtl

def test_local_names_of_repeated_helpers():
    """Every call has its own local variables"""
    def method(self, value):
        inverted = value ^ 1
        return inverted & self.b
    def body(self):
        self.y <<= self.method(self.a) ^ self.method(self.b) ^ self.method(self.a & self.b)
    rtl = _generate(body, method=method)
    assert "assign inverted = a ^ 1'h1;" in rtl
    assert "assign inverted_1 = b ^ 1'h1;" in rtl
    assert "assign inverted_2 = a & b ^ 1'h1;" in rtl

def test_local_names_of_replaced_arguments():
    def method(self, value):
        value = value ^ 1
        return value & self.b
    def body(self):
        self.y <<= self.method(self.a)
    rtl = _generate(body, method=method)
    assert "assign value = a ^ 1'h1;" in rtl

def test_local_names_of_generators():
    def method(self):
        for idx in range(2):
            in_generator = self.a ^ self.b
            yield in_generator & self.a
    def body(self):
        self.y <<= functools.reduce(lambda a, b: a | b, self.method())
    rtl = _generate(body, method=method)
    # There's only one call, so only the last value has a name
    assert rtl.count("assign in_generator = a ^ b;") == 1
    assert "in_generator_1" not in rtl

def test_local_names_modularized():
    @module(1)
    def decorated(a, b):
        decorated_wire = _helper(a, b)
        leaf = _Leaf()
        leaf.a <<= decorated_wire
        return leaf.y
    def body(self):
        outside = decorated(self.a, self.b)
        self.y <<= outside
    rtl = _generate(body)
    top, decorated_rtl = rtl.split("module DecoratorModule")
    assert "outside" in top and "decorated_wire" not in top
    assert "decorated_wire" in decorated_rtl and "_Leaf leaf (" in decorated_rtl

def test_local_names_construct():
    """'construct' can create ports. These are named by their attribute, not by local variables. Neither here, nor in the parent"""
    class Constructed(GenericModule):
        a = Input(logic)
        def construct(self):
            local_port = Output(logic)
            self.y = local_port
        def body(self):
            self.y <<= self.a ^ 1
    def body(self):
        inst = Constructed()
        inst.a <<= self.a
        self.y <<= inst.y
    rtl = _generate(body)
    assert "output logic y" in rtl.split("module Constructed")[1]
    assert "Constructed inst (" in rtl
    assert "local_port" not in rtl

def test_local_names_of_library():
    """The local variables of the internals of Silicon must not show up"""
    def body(self):
        my_wire = Wire(Unsigned(2))
        my_wire <<= concat(self.a, self.b)
        self.y <<= Reg(Select(my_wire[0], self.a, SelectOne(self.a, self.b, self.b, self.a)), clock_port=self.a) | my_wire[1]
    rtl = _generate(body)
    top = rtl.split("module Top")[1].split("endmodule")[0]
    names = set(re.findall(r"^\tlogic (?:\[.*\] )?(\w+);", top, re.MULTILINE))
    assert "my_wire" in names
    assert all(re.fullmatch(r"my_wire|u\d*_output_port", name) for name in names), names

def _names_method(self, value):
    method_wire = value & self.b
    method_leaf = _Leaf()
    method_leaf.a <<= method_wire
    self.attr_wire = method_leaf.y ^ self.a
    return self.attr_wire

@pytest.mark.parametrize("call_first", [True, False])
def test_no_recursive_names(call_first):
    """Applies to the whole body, no matter where it's called"""
    def body(self):
        if call_first:
            Tracer.no_recursive_names()
        body_wire = self.method(self.a) & self.b
        if not call_first:
            Tracer.no_recursive_names()
        body_leaf = _Leaf()
        body_leaf.a <<= body_wire
        self.y <<= body_leaf.y
    rtl = _generate(body, method=_names_method)
    assert "method_" not in rtl
    assert "assign body_wire = attr_wire & b;" in rtl
    assert " body_leaf (" in rtl
    # Names of attributes are not affected
    assert "logic attr_wire;" in rtl
    # Other modules are not affected
    assert "assign leaf_wire = " in rtl

def test_no_recursive_names_only_in_one_module():
    class Inner(Module):
        a = Input(logic)
        b = Input(logic)
        y = Output(logic)
        method = _names_method
        def body(self):
            inner_wire = self.method(self.a)
            self.y <<= inner_wire
    def body(self):
        Tracer.no_recursive_names()
        inner = Inner()
        inner.a <<= self.a
        inner.b <<= self.b
        self.y <<= self.method(inner.y)
    rtl = _generate(body, method=_names_method)
    top, inner_rtl = rtl.split("module Inner")
    assert "method_" not in top
    assert "assign method_wire = a & b;" in inner_rtl

def test_no_recursive_names_modularized():
    @module(1)
    def decorated(a, b):
        Tracer.no_recursive_names()
        decorated_wire = _helper(a, b) ^ _helper(b, a)
        return decorated_wire & a
    def body(self):
        self.y <<= decorated(self.a, self.b) ^ self.method(self.a)
    rtl = _generate(body, method=_names_method)
    top, decorated_rtl = rtl.split("module DecoratorModule")
    assert "assign method_wire = a & b;" in top
    assert "decorated_wire" in decorated_rtl and "helper_wire" not in decorated_rtl

def test_no_recursive_names_in_construct():
    """Must not have any effect on the parent, that's still being traced"""
    class Constructed(GenericModule):
        a = Input(logic)
        y = Output(logic)
        def construct(self):
            Tracer.no_recursive_names()
        def body(self):
            self.y <<= self.a ^ 1
    def body(self):
        inst = Constructed()
        inst.a <<= self.a
        self.y <<= self.method(inst.y)
    assert "assign method_wire = inst_y & b;" in _generate(body, method=_names_method)

def test_no_recursive_names_outside_of_body():
    with pytest.raises(SyntaxErrorException, match="can only be called from the body"):
        Tracer.no_recursive_names()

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

@pytest.mark.parametrize("recursive", [True, False])
def test_profile_hook_restored(recursive):
    """If someone else uses the profile hook, they should see matching calls and returns, and still be installed at the end"""
    def body(self):
        if not recursive:
            Tracer.no_recursive_names()
        my_wire = _helper(self.a, self.b)
        self.y <<= my_wire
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
        rtl = _generate(body)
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
