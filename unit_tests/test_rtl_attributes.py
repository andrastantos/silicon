#!/usr/bin/python3
import sys
from pathlib import Path

sys.path.append(str(Path(__file__).parent / ".."))
sys.path.append(str(Path(__file__).parent))

import inspect
import re
import pytest

from silicon import *
from silicon.back_end import StrStream
from test_utils import test

class _Pair(Struct):
    x = Unsigned(4)
    y = logic

class _AddOne(Module):
    data_in = Input(Unsigned(4))
    data_out = Output(Unsigned(4))
    def body(self):
        self.data_out <<= (self.data_in + 1)[3:0]

class _Top(Module):
    clk = ClkPort()
    a = Input(Unsigned(4))
    b = Input(Unsigned(4))
    y = Output(Unsigned(4))

def _elaborate(top_class):
    with Netlist().elaborate() as netlist:
        top_class()
    return netlist

def _generate(netlist) -> str:
    rtl = StrStream()
    netlist.generate(SystemVerilog(rtl))
    return str(rtl)

def _declarations(rtl: str, module: str = "top") -> dict:
    """
    Returns the attributes of everything that's declared in a module by name, or None for the ones without any
    """
    text = re.search(rf"^module {module} \(.*?^endmodule", rtl, re.DOTALL | re.MULTILINE).group(0)
    matches = re.findall(r"^\t(?:\(\* (.*) \*\) )?(?:input |output )?logic (?:\[\S+\] )?(\w+)[,;]?$", text, re.MULTILINE)
    return {name: attributes or None for attributes, name in matches}

def _expect_error(top_class, message: str, generate: bool = False) -> None:
    with pytest.raises(SyntaxErrorException) as exc_info:
        netlist = _elaborate(top_class)
        assert generate, "No error during elaboration"
        _generate(netlist)
    assert message in " ".join(str(exc_info.value).split())

def test_attributes():
    class top(Module):
        clk = ClkPort()
        select_b = Input(logic)
        a = Input(Unsigned(4))
        b = Input(Unsigned(4))
        pair_a = Input(_Pair)
        pair_b = Input(_Pair)
        registered = Output(Unsigned(4))
        expression = Output(Unsigned(4))
        xored = Output(Unsigned(4))
        pair_registered = Output(_Pair)
        pair_selected = Output(_Pair)
        from_instance = Output(Unsigned(4))

        def body(self):
            self.stage = Reg(self.a).set_rtl_attributes(ASYNC_REG="TRUE", keep=True)
            self.registered <<= self.stage
            self.expression <<= (self.a & self.b).set_rtl_attributes(keep=True) | self.b
            self.xored.set_rtl_attributes(note='a "quoted" \\ text', number=3)
            self.xored <<= self.a ^ self.b
            self.a.set_rtl_attributes(pin=5)
            self.pair = Wire(_Pair)
            self.pair.set_rtl_attributes(preserve=True)
            self.pair.x.set_rtl_attributes(only_x=True)
            self.pair <<= Reg(self.pair_a)
            self.pair_registered <<= self.pair
            self.pair_selected <<= Reg(Select(self.select_b, self.pair_a, self.pair_b).set_rtl_attributes(keep=0))
            self.add_one = _AddOne()
            self.add_one.data_in <<= self.b
            self.sum = self.add_one.data_out
            self.sum.set_rtl_attributes(keep=True)
            self.from_instance <<= self.sum

    test.rtl_generation(top, inspect.currentframe().f_code.co_name)

def test_expression_gets_a_declaration():
    """
    An expression that would be inlined is only a separate net if it has attributes
    """
    def create(attributes):
        class top(_Top):
            def body(self):
                self.y <<= (self.a & self.b).set_rtl_attributes(**attributes) | self.b
        return top

    rtl = _generate(_elaborate(create({})))
    assert _declarations(rtl) == {"clk": None, "a": None, "b": None, "y": None}
    assert "assign y = a & b | b;" in rtl

    rtl = _generate(_elaborate(create({"keep": True})))
    names = [name for name, attributes in _declarations(rtl).items() if attributes == "keep"]
    assert len(names) == 1
    assert f"assign {names[0]} = a & b;" in rtl
    assert f"assign y = {names[0]} | b;" in rtl

def test_name_with_driver():
    """
    If a net has several names, only the one with the driver gets the attributes, no matter which one they were set on
    """
    class top(_Top):
        z = Output(Unsigned(4))
        def body(self):
            self.stage = Reg(self.a)
            self.y <<= self.stage
            self.y.set_rtl_attributes(from_port=1)
            self.stage.set_rtl_attributes(from_wire=2)
            self.input_alias = Wire(Unsigned(4))
            self.input_alias <<= self.b
            self.input_alias.set_rtl_attributes(from_alias=3)
            self.z <<= self.input_alias

    rtl = _generate(_elaborate(top))
    declarations = _declarations(rtl)
    assert {name: value for name, value in declarations.items() if value is not None} == {
        "stage": "from_port = 1, from_wire = 2", "input_alias": "from_alias = 3"
    }
    assert "always_ff @(posedge clk) stage <= a;" in rtl
    assert "assign input_alias = b;" in rtl

def test_only_in_module_that_sets_them():
    class _Inner(Module):
        data_in = Input(Unsigned(4))
        data_out = Output(Unsigned(4))
        def body(self):
            self.data_out <<= self.data_in
            self.data_in.set_rtl_attributes(inner=True)

    class top(_Top):
        def body(self):
            self.stage = Reg(self.a).set_rtl_attributes(outer=True)
            self.inner = _Inner()
            self.inner.data_in <<= self.stage
            self.y <<= self.inner.data_out

    rtl = _generate(_elaborate(top))
    assert {name: value for name, value in _declarations(rtl).items() if value} == {"stage": "outer"}
    assert {name: value for name, value in _declarations(rtl, "_Inner").items() if value} == {"data_in": "inner"}

def test_scoped_port():
    class top(_Top):
        def body(self):
            self.y <<= self.a
            with self.b as scoped:
                assert scoped.set_rtl_attributes(keep=True) is scoped
            self.z = Reg(self.b)

    assert _declarations(_generate(_elaborate(top)))["b"] == "keep"

@pytest.mark.parametrize("first, second, module_count", (
    ({"keep": True}, {"keep": True}, 1),
    ({"one": 1, "two": 2}, {"two": 2, "one": 1}, 1),
    ({"keep": True}, {}, 2),
    ({"keep": "a"}, {"keep": "b"}, 2),
    ({"keep": 1}, {"keep": "1"}, 2),
))
def test_module_sharing(first, second, module_count):
    """
    Instances with different attributes can't share a module, even if everything else is the same
    """
    class _Inner(Module):
        clk = ClkPort()
        data_in = Input(Unsigned(4))
        data_out = Output(Unsigned(4))
        def construct(self):
            self.attributes = {}
        def body(self):
            self.stage = Reg(self.data_in)
            if len(self.attributes) > 0:
                self.stage.set_rtl_attributes(**self.attributes)
            self.data_out <<= self.stage

    class top(_Top):
        def body(self):
            self.first = _Inner()
            self.first.attributes = first
            self.second = _Inner()
            self.second.attributes = second
            self.first.data_in <<= self.a
            self.second.data_in <<= self.first.data_out
            self.y <<= self.second.data_out

    rtl = _generate(_elaborate(top))
    assert len(re.findall(r"^module _Inner", rtl, re.MULTILINE)) == module_count

def test_same_value_twice():
    class top(_Top):
        def body(self):
            self.stage = Reg(self.a).set_rtl_attributes(keep=True, style="x")
            self.stage.set_rtl_attributes(keep=True)
            self.y <<= self.stage
            self.y.set_rtl_attributes(style="x")

    assert _declarations(_generate(_elaborate(top)))["stage"] == 'keep, style = "x"'

def test_generate_twice():
    class top(_Top):
        def body(self):
            self.y <<= (self.a & self.b).set_rtl_attributes(keep=True) | self.b

    netlist = _elaborate(top)
    assert _generate(netlist) == _generate(netlist)

def test_unused_net():
    class top(_Top):
        def body(self):
            self.unused = Wire(logic)
            self.unused.set_rtl_attributes(keep=True)
            self.y <<= self.a

    assert "keep" not in _generate(_elaborate(top))

def test_conflict():
    class top(_Top):
        def body(self):
            self.stage = Reg(self.a).set_rtl_attributes(style="x")
            self.stage.set_rtl_attributes(style="y")
            self.y <<= self.stage

    _expect_error(top, "has different values: 'x' and 'y'")

def test_conflict_between_names():
    """
    That these are the same net is only known at the end
    """
    class top(_Top):
        def body(self):
            self.stage = Reg(self.a).set_rtl_attributes(style="x")
            self.y <<= self.stage
            self.y.set_rtl_attributes(style="y")

    _expect_error(top, "has different values: 'x' and 'y'", generate=True)

def test_slice():
    class top(_Top):
        def body(self):
            self.y <<= self.a
            self.a[1:0].set_rtl_attributes(keep=True)

    _expect_error(top, "Can't set RTL attributes on a part of a net")

@pytest.mark.parametrize("value", (None, 1.5, (1, 2)))
def test_bad_value(value):
    class top(_Top):
        def body(self):
            self.y <<= self.a
            self.a.set_rtl_attributes(keep=value)

    _expect_error(top, "must be a string, an integer or a bool")

@pytest.mark.parametrize("name", ("a b", "1a", "", "buf"))
def test_bad_name(name):
    class top(_Top):
        def body(self):
            self.y <<= self.a
            self.a.set_rtl_attributes(**{name: 1})

    _expect_error(top, f"'{name}' is not a valid attribute name in SystemVerilog", generate=True)

def test_net_of_other_module():
    class _Inner(Module):
        data_in = Input(Unsigned(4))
        data_out = Output(Unsigned(4))
        def body(self):
            self.data_out <<= (self.data_in + 1)[3:0]
            outer_nets[0].set_rtl_attributes(keep=True)

    class top(_Top):
        def body(self):
            outer_nets.append(self.b)
            self.inner = _Inner()
            self.inner.data_in <<= self.a
            self.y <<= self.inner.data_out

    outer_nets = []
    _expect_error(top, "it's not a net in this module", generate=True)

def test_outside_of_module():
    with pytest.raises(SyntaxErrorException) as exc_info:
        Input(logic).set_rtl_attributes(keep=True)
    assert "can only be set in 'body' or 'construct'" in " ".join(str(exc_info.value).split())
