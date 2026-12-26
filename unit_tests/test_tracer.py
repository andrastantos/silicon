#!/usr/bin/python3
"""
Local variables of module bodies give their names to wires and instances
"""
import contextlib
import functools
import gc
import re
import sys
import weakref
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

def test_local_names_through_python_library():
    """Decorators and context managers of Python are transparent"""
    @functools.lru_cache
    def cached(self):
        cached_wire = self.a & self.b
        return cached_wire ^ self.b
    @contextlib.contextmanager
    def context(self):
        context_wire = self.a ^ self.b
        yield context_wire & self.b
    @functools.singledispatch
    def dispatched(self):
        dispatched_wire = self.a | self.b
        return dispatched_wire & self.a
    def body(self):
        with context(self) as value:
            self.y <<= value ^ cached(self) ^ dispatched(self)
    rtl = _generate(body)
    assert "assign cached_wire = a & b;" in rtl
    assert "assign context_wire = a ^ b;" in rtl
    assert "assign dispatched_wire = a | b;" in rtl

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

def _free_tool_ids():
    return tuple(tool_id for tool_id in range(6) if sys.monitoring.get_tool(tool_id) is None)

def test_exception_in_body():
    def body(self):
        my_wire = self.a & self.b
        raise ValueError("on purpose")
    free_tool_ids = _free_tool_ids()
    with pytest.raises(Exception, match="on purpose"):
        _generate(body)
    assert _free_tool_ids() == free_tool_ids
    # Must not have any effect on the next one
    assert "assign my_wire = a & b;" in _generate(_simple_body)
    assert _free_tool_ids() == free_tool_ids

def test_exception_in_helper():
    """Whatever got created before the exception is still there"""
    def method(self):
        method_wire = self.a & self.b
        self.y <<= method_wire
        raise ValueError("on purpose")
    def body(self):
        try:
            self.method()
        except ValueError:
            pass
    assert "assign method_wire = a & b;" in _generate(body, method=method)

def test_helpers_do_not_leak():
    """The local variables of helpers must not be kept alive after they return"""
    class Big(object):
        pass
    references = []
    def method(self):
        big = Big()
        references.append(weakref.ref(big))
        method_wire = self.a & self.b
        return method_wire ^ self.a
    def body(self):
        self.y <<= self.method()
        gc.collect()
        assert references[0]() is None
    assert "assign method_wire = a & b;" in _generate(body, method=method)

def test_other_hooks():
    """Must not interfere with debuggers and profilers"""
    events = []
    def profile_hook(frame, event, arg):
        if event in ("call", "return"):
            events.append((event, frame.f_code))
    def trace_hook(frame, event, arg):
        return None
    old_profile, old_trace = sys.getprofile(), sys.gettrace()
    sys.settrace(trace_hook)
    sys.setprofile(profile_hook)
    try:
        rtl = _generate(_simple_body)
        installed = (sys.getprofile(), sys.gettrace())
    finally:
        sys.setprofile(old_profile)
        sys.settrace(old_trace)
    assert installed == (profile_hook, trace_hook)
    assert "assign my_wire = a & b;" in rtl
    assert ("call", _simple_body.__code__) in events and ("return", _simple_body.__code__) in events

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

def test_monitoring_tool_id_in_use():
    """Someone else can use the same facility"""
    for tool_id in _free_tool_ids()[:-1]:
        sys.monitoring.use_tool_id(tool_id, "test")
    used = tuple(tool_id for tool_id in range(6) if sys.monitoring.get_tool(tool_id) == "test")
    try:
        rtl = _generate(_simple_body)
        assert all(sys.monitoring.get_tool(tool_id) == "test" for tool_id in used)
    finally:
        for tool_id in used:
            sys.monitoring.free_tool_id(tool_id)
    assert "assign my_wire = a & b;" in rtl
