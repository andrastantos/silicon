#!/usr/bin/python3
import os
import sys
from pathlib import Path
sys.path.append(str(Path(__file__).parent / ".."))

from typing import *

from silicon import *
from silicon.gates import eq_gate
from test_utils import *

import copy
import inspect
import operator
import re
import pytest
from contextlib import nullcontext

class Pixel(Struct):
    r = Unsigned(8)
    g = Unsigned(8)
    b = Unsigned(8)

def test_select_struct():
    class top(Module):
        out_port = Output(Pixel)
        in1 = Input(Pixel)
        in2 = Input(Pixel)
        in3 = Input(Pixel)
        in4 = Input(Pixel)
        sel_in = Input(Unsigned(2))

        def body(self):
            self.out_port <<= Select(self.sel_in, self.in1, self.in2, self.in3, self.in4)

    test.rtl_generation(top, inspect.currentframe().f_code.co_name)

def test_select_one_struct():
    class top(Module):
        out_port = Output(Pixel)
        in1 = Input(Pixel)
        in2 = Input(Pixel)
        in3 = Input(Pixel)
        in4 = Input(Pixel)
        sel_in = Input(Unsigned(4))

        def body(self):
            self.out_port <<= SelectOne(self.sel_in[0], self.in1, self.sel_in[1], self.in2, self.sel_in[2], self.in3, self.sel_in[3], self.in4)

    test.rtl_generation(top, inspect.currentframe().f_code.co_name)

def test_select_one_struct_default():
    class top(Module):
        out_port = Output(Pixel)
        in1 = Input(Pixel)
        in2 = Input(Pixel)
        in3 = Input(Pixel)
        in4 = Input(Pixel)
        sel_in = Input(Unsigned(4))

        def body(self):
            self.out_port <<= SelectOne(self.sel_in[0], self.in1, self.sel_in[1], self.in2, self.sel_in[2], self.in3, self.sel_in[3], self.in4, default_port=self.in2)

    test.rtl_generation(top, inspect.currentframe().f_code.co_name)

def test_select_first_struct(mode: str = "rtl"):
    class top(Module):
        out_port = Output(Pixel)
        in1 = Input(Pixel)
        in2 = Input(Pixel)
        in3 = Input(Pixel)
        in4 = Input(Pixel)
        sel_in = Input(Unsigned(4))

        def body(self):
            self.out_port <<= SelectFirst(self.sel_in[0], self.in1, self.sel_in[1], self.in2, self.sel_in[2], self.in3, self.sel_in[3], self.in4)
        def simulate(self):
            self.in1.r <<= 11
            self.in1.g <<= 12
            self.in1.b <<= 13
            self.in2.r <<= 21
            self.in2.g <<= 22
            self.in2.b <<= 23
            self.in3.r <<= 31
            self.in3.g <<= 32
            self.in3.b <<= 33
            self.in4.r <<= 41
            self.in4.g <<= 42
            self.in4.b <<= 43
            yield 10
            for self.sel_in in range(16):
                yield 10
            print("Done")

    if mode == "rtl":
        test.rtl_generation(top, inspect.currentframe().f_code.co_name)
    else:
        test.simulation(top, "test_select_first_struct")

@pytest.mark.skip(reason="This is a test for something that only the new Composite infrastructure can handle well")
def test_type_propagation():
    class top(Module):
        in1 = Input(Pixel)
        out1 = Output(Unsigned(8))

        def body(self):
            w = Wire()
            w <<= self.in1
            self.out1 <<= w.r

    test.rtl_generation(top, inspect.currentframe().f_code.co_name)

@pytest.mark.skip(reason="This is a test for something that only the new Composite infrastructure can handle well")
def test_type_propagation_through_reg():
    class top(Module):
        clk = ClkPort
        rst = RstPort

        in1 = Input(Pixel)
        out1 = Output(Unsigned(8))

        def body(self):
            w = Wire()
            w <<= Reg(self.in1)
            self.out1 <<= w.r

    test.rtl_generation(top, inspect.currentframe().f_code.co_name)

def test_reg_struct():
    class top(Module):
        sout1 = Output(Pixel)
        uout1 = Output(Pixel)
        uout2 = Output(Pixel)
        uout3 = Output(Pixel)
        uout4 = Output(Pixel)
        uin1 = Input(Pixel)
        uin2 = Input(Pixel)
        clk1 = Input(logic)
        clk2 = Input(logic)

        def body(self):
            clk = self.clk1
            self.sout1 <<= Reg(self.uin1, clock_port=self.clk1)
            registered = Reg(self.uin2)
            self.uout1 <<= registered
            reset_reg = Reg(self.uin1, reset_value_port=self.uin2, reset_port=self.uin2.r[4])
            reset = self.uin2.r[0]
            reset_reg2 = Reg(self.uin1, reset_value_port=self.uin2)
            with self.clk2 as clk:
                self.uout2 <<= Reg(self.uin2)
            #self.uout3 = Reg(self.uin1)
            clk = self.clk1
            self.uout3 <<= Reg(self.uin1)

    test.rtl_generation(top, inspect.currentframe().f_code.co_name)

def test_struct_of_struct():
    class ValidPixel(Struct):
        pixel = Pixel
        valid = logic

    class AlphaBender(Module):
        in1 = Input(ValidPixel)
        in2 = Input(ValidPixel)
        alpha = Input(Unsigned(8))
        outp = Output(ValidPixel)
        error = Output(logic)

        def body(self):

            def blend_mono(in1, in2):
                pix1 = in1 * self.alpha
                pix2 = in2 * (255-self.alpha)
                return (pix1 + pix2 + 127)[15:8]
            self.outp.pixel.r <<= blend_mono(self.in1.pixel.r, self.in2.pixel.r)
            self.outp.pixel.g <<= blend_mono(self.in1.pixel.g, self.in2.pixel.g)
            self.outp.pixel.b <<= blend_mono(self.in1.pixel.b, self.in2.pixel.b)
            self.outp.valid <<= self.in1.valid & self.in2.valid
            self.error <<= self.in1.valid ^ self.in2.valid

    test.rtl_generation(AlphaBender, inspect.currentframe().f_code.co_name)



class GPixel(NetTypeFactory, net_type = Struct):
    @classmethod
    def construct(cls, net_type: Optional[Struct], length: int) -> Optional[Tuple[str, int]]:
        if net_type is not None:
            net_type.length = length # We'll need this later in AlphaBlender
            net_type.add_member("r", Unsigned(length))
            net_type.add_member("g", Unsigned(length))
            net_type.add_member("b", Unsigned(length))
        return (f"Pixel_{length}", length)


def test_generic_struct():

    class AlphaBender(Module):
        in1 = Input(GPixel(8))
        in2 = Input(GPixel(8))
        alpha = Input(Unsigned(8))
        outp = Output(GPixel(8))

        def body(self):
            pixel_width = 8

            def blend_mono(in1, in2):
                pix1 = in1 * self.alpha
                pix2 = in2 * ((2**pixel_width)-1-self.alpha)
                return (pix1 + pix2 + (2**(pixel_width)-1)-1)[15:8]
            self.outp.r <<= blend_mono(self.in1.r, self.in2.r)
            self.outp.g <<= blend_mono(self.in1.g, self.in2.g)
            self.outp.b <<= blend_mono(self.in1.b, self.in2.b)

    test.rtl_generation(AlphaBender, inspect.currentframe().f_code.co_name)

class _ComparedStates(Enum):
    idle = 0
    busy = 1
    done = 2

class _ComparedPoint(Struct):
    x = Signed(3)
    y = Unsigned(2)

class _ComparedItem(Struct):
    value = _ComparedPoint
    state = EnumNet(_ComparedStates)
    ratio = Number(length=3, signed=True, precision=1)
    items = Array(_ComparedPoint, 2)

class _ComparedBus(Interface):
    data = Unsigned(8)
    ready = Reverse(logic)

@pytest.mark.parametrize("first, second, compare, message", (
    (Pixel, Pixel, operator.lt, "can only be compared with '==' and '!='"),
    (Array(logic, 2), Array(logic, 2), operator.ge, "can only be compared with '==' and '!='"),
    (Pixel, Unsigned(24), operator.eq, "These are Pixel and "),
    (Unsigned(24), Pixel, operator.ne, "can only be compared to ones of the same type"),
    (Pixel, _ComparedPoint, operator.eq, "These are Pixel and _ComparedPoint"),
    (Array(logic, 2), Array(logic, 3), operator.ne, "can only be compared to ones of the same type"),
    (_ComparedBus, _ComparedBus, operator.eq, "_ComparedBus can't be compared: it has reversed members"),
))
def test_invalid_composite_compare(first, second, compare, message):
    class top(Module):
        in_a = Input(first)
        in_b = Input(second)
        out_port = Output(logic)
        def body(self):
            self.out_port <<= compare(self.in_a, self.in_b)
    with pytest.raises(SyntaxErrorException) as error:
        with Netlist().elaborate():
            top()
    assert message in " ".join(str(error.value).split())

def test_composite_compare_rtl():
    class top(Module):
        in_a = Input(Pixel)
        in_b = Input(Pixel)
        in_c = Input(Array(logic, 1))
        is_equal = Output(logic)
        is_different = Output(logic)
        is_blue = Output(logic)
        is_set = Output(logic)
        def body(self):
            self.is_equal <<= self.in_a == self.in_b
            self.is_different <<= (self.in_a != self.in_b) & self.in_c[0]
            self.is_blue <<= self.in_a == Pixel(0, 0, 255)
            self.is_set <<= self.in_c == explicit_adapt(self.in_a.r[0], Array(logic, 1))
    rtl = StrStream()
    with Netlist().elaborate() as netlist:
        top()
    netlist.generate(SystemVerilog(rtl))
    assigns = {line.split()[1]: line.split(" = ")[1] for line in str(rtl).splitlines() if line.strip().startswith("assign ")}
    assert assigns["is_equal"] == "in_a_r == in_b_r && in_a_g == in_b_g && in_a_b == in_b_b;"
    assert assigns["is_different"] == "(in_a_r != in_b_r || in_a_g != in_b_g || in_a_b != in_b_b) & in_c_element_0;"

@pytest.mark.parametrize("compiled", (False, True))
def test_composite_compare_sim(compiled):
    """The result is known if any two members are different, even if others are X. The comparison in the test bench gives the same result"""
    base = ((-3, 2), _ComparedStates.busy, 1.5, ((1, 2), (3, 0)))
    others = {
        base: 1,
        ((-3, 1), *base[1:]): 0,
        ((None, 2), *base[1:]): None,
        ((None, 1), *base[1:]): 0,
        (base[0], _ComparedStates.idle, *base[2:]): 0,
        (base[0], None, *base[2:]): None,
        (*base[:2], -1.5, base[3]): 0,
        (*base[:2], None, base[3]): None,
        (*base[:3], ((1, 2), (3, 1))): 0,
        (*base[:3], ((1, None), (3, 1))): 0,
        (*base[:3], ((1, None), (3, 0))): None,
        (*base[:3], None): None,
    }
    class top(Module):
        a = Input(_ComparedItem)
        b = Input(_ComparedItem)
        # Fractional numbers are not compiled, so have some without them as well
        array_equal = Output(logic)
        array_different = Output(logic)
        equal = Output(logic)
        different = Output(logic)
        def body(self):
            self.equal <<= self.a == self.b
            self.different <<= self.a != self.b
            self.array_equal <<= self.a.items == self.b.items
            self.array_different <<= self.a.items != self.b.items
        def simulate(self):
            def invert(value):
                return None if value is None else 1 - value
            self.a <<= base
            for other, expected in others.items():
                self.b <<= other
                yield 10
                assert self.equal.sim_value == expected, other
                assert self.different.sim_value == invert(expected), other
                assert (self.a == self.b) == expected
                assert (self.a != self.b) == invert(expected)
                assert (self.a == other) == expected
                array_expected = (self.a.items == other[3])
                assert self.array_equal.sim_value == array_expected
                assert self.array_different.sim_value == invert(array_expected)
            assert self.a.value == (-3, 2) and self.a.value == {"y": 2, "x": -3} and (-3, 2) == self.a.value
            assert self.a.value != (-3, 3) and self.a.value.sim_value == (-3, 2)
            for wrong in ((1, 2, 3), {"x": -3}, {"x": -3, "z": 2}, 5):
                with pytest.raises(SimulationException, match="can't be compared to"):
                    self.a.value == wrong
    with Netlist().elaborate() as netlist:
        top()
    netlist.simulate(False, compiled=compiled)

def test_struct_iterate():
    class top(Module):
        in_a = Input(Pixel)
        out_port = Output(logic)
        def body(self):
            self.out_port <<= or_gate(*self.in_a)
    with pytest.raises(SyntaxErrorException) as error:
        with Netlist().elaborate():
            top()
    assert "Can't iterate through a net of type Pixel" in " ".join(str(error.value).split())

@pytest.mark.parametrize("args, kwargs, message", (
    (2, ("b", ), None),
    (0, ("b", "g", "r"), None),
    (2, (), "There's no value for member b of Pixel. Use None if it doesn't matter"),
    (0, ("g", ), "There's no value for members r, b of Pixel"),
    (1, ("b", ), "There's no value for member g of Pixel"),
    (2, ("b", "x"), "Pixel has no member called 'x'. It has r, g, b"),
    (2, ("g", "b"), "Struct member g is already assigned"),
    (4, (), "Too many positional arguments"),
))
def test_struct_compose(args, kwargs, message):
    """All members need a value, and there can't be any others"""
    class top(Module):
        in_a = Input(Unsigned(8))
        out_a = Output(Pixel)
        def body(self):
            self.out_a <<= Pixel(*((self.in_a, ) * args), **{name: self.in_a for name in kwargs})
    with (nullcontext() if message is None else pytest.raises(SyntaxErrorException)) as error:
        with Netlist().elaborate():
            top()
    if message is not None:
        assert message in " ".join(str(error.value).split())

def test_struct_compose_unknown_member():
    class top(Module):
        in_a = Input(Unsigned(8))
        out_a = Output(Pixel)
        def body(self):
            self.out_a <<= Pixel(r=self.in_a, g=None, b=3)
        def simulate(self):
            self.in_a <<= 42
            yield 10
            assert (self.out_a.r.sim_value, self.out_a.g.sim_value, self.out_a.b.sim_value) == (42, None, 3)
    test.simulation(top, inspect.currentframe().f_code.co_name)
    rtl = StrStream()
    with Netlist().elaborate() as netlist:
        top()
    netlist.generate(SystemVerilog(rtl))
    assert re.search(r"assign out_a_g = 8'h[xX]+;", str(rtl))

@pytest.mark.parametrize("by_index", (False, True))
def test_local_composite_names(by_index, capsys):
    """Local wires keep their names if only their members are connected, and there's no warning about them"""
    net_type = Array(Unsigned(8), 3) if by_index else Pixel
    names = ("element_0", "element_1", "element_2") if by_index else ("r", "g", "b")
    class top(Module):
        clk = ClkPort()
        in_a = Input(Unsigned(8))
        out_a = Output(Unsigned(8))
        def body(self):
            stages = Wire(net_type)
            unused = Wire(net_type)
            # The last one is unused
            if by_index:
                stages[0] <<= Reg(self.in_a)
                stages[1] <<= Reg(stages[0])
                self.out_a <<= stages[1]
            else:
                stages.r <<= Reg(self.in_a)
                stages.g <<= Reg(stages.r)
                self.out_a <<= stages.g
    rtl = StrStream()
    with Netlist().elaborate() as netlist:
        top()
    netlist.generate(SystemVerilog(rtl))
    assert f"always_ff @(posedge clk) stages_{names[0]} <= in_a;" in str(rtl)
    assert f"stages_{names[1]}" in str(rtl)
    assert "unnamed_wire" not in str(rtl)
    warnings = [line for line in capsys.readouterr().out.splitlines() if "WARNING" in line]
    assert len(warnings) == 1 and "deleting unused local wire: top.unused" in warnings[0]

class _OperatorVector(Struct):
    x = Unsigned(4)
    y = Unsigned(4)
    def __add__(self, other):
        return type(self)._create(self.x + other.x, self.y + other.y)
    def __mul__(self, scale):
        return type(self)._create(self.x * scale, self.y * scale)
    __rmul__ = __mul__
    def __neg__(self):
        return type(self)._create(self.y, self.x)
    def __and__(self, other):
        # Can be anything, even a number
        return self.x * other.x + self.y * other.y
    def __eq__(self, other):
        return self.x == other.x
    def __lt__(self, other):
        return self.x < other.x
    @staticmethod
    def _create(x, y):
        return _OperatorVector(x[3:0], y[3:0])

class _DerivedOperatorVector(_OperatorVector):
    z = logic

@pytest.mark.parametrize("compiled", (False, True))
def test_struct_operators(compiled):
    """The operators of a type replace the ones of the ports. The ones that it doesn't have don't change"""
    class top(Module):
        a = Input(_OperatorVector)
        b = Input(_OperatorVector)
        vectors = Input(Array(_OperatorVector, 2))
        scale = Input(Unsigned(4))
        derived = Input(_DerivedOperatorVector)
        total = Output(_OperatorVector)
        array_total = Output(_OperatorVector)
        scaled = Output(_OperatorVector)
        scaled_left = Output(_OperatorVector)
        tripled = Output(_OperatorVector)
        swapped = Output(_OperatorVector)
        dot_product = Output()
        equal = Output(logic)
        different = Output(logic)
        less = Output(logic)
        greater = Output(logic)
        derived_equal = Output(logic)
        number = Output()
        def body(self):
            wire = Wire(_OperatorVector)
            wire <<= self.b
            self.total <<= self.a + wire
            self.array_total <<= self.vectors[0] + self.vectors[1] + self.a
            self.scaled <<= self.a * self.scale
            self.scaled_left <<= self.scale * self.a
            self.tripled <<= 3 * self.a
            self.swapped <<= -self.a
            self.dot_product <<= self.a & self.b
            self.equal <<= self.a == self.b
            self.different <<= self.a != self.b
            self.less <<= self.a < self.b
            self.greater <<= self.a > self.b
            self.derived_equal <<= self.derived == self.a
            self.number <<= self.scale + self.scale
        def simulate(self):
            self.vectors <<= ((1, 2), (3, 4))
            self.scale <<= 2
            for a, b in (((1, 2), (3, 4)), ((3, 5), (3, 4)), ((7, 0), (3, 15)), ((None, 1), (3, 1))):
                self.a <<= a
                self.b <<= b
                self.derived <<= (3, 9, 1)
                yield 10
                x = a[0]
                def value(expression):
                    return None if x is None else int(expression())
                assert self.number.sim_value == 4
                assert (self.total.x.sim_value, self.total.y.sim_value) == (value(lambda: x + b[0]), (a[1] + b[1]) & 15)
                assert (self.array_total.x.sim_value, self.array_total.y.sim_value) == (value(lambda: x + 4), a[1] + 6)
                assert (self.scaled.x.sim_value, self.scaled.y.sim_value) == (value(lambda: x * 2), a[1] * 2)
                assert (self.scaled_left.x.sim_value, self.scaled_left.y.sim_value) == (value(lambda: x * 2), a[1] * 2)
                assert (self.tripled.x.sim_value, self.tripled.y.sim_value) == (value(lambda: (x * 3) & 15), a[1] * 3)
                assert (self.swapped.x.sim_value, self.swapped.y.sim_value) == (a[1], x)
                assert self.dot_product.sim_value == value(lambda: x * b[0] + a[1] * b[1])
                assert self.equal.sim_value == value(lambda: x == b[0])
                assert self.different.sim_value == value(lambda: x != b[0])
                assert self.less.sim_value == value(lambda: x < b[0])
                assert self.greater.sim_value == value(lambda: x > b[0])
                assert self.derived_equal.sim_value == value(lambda: x == 3)
                # These are the same operators in a test bench
                assert (self.a == self.b) == value(lambda: x == b[0])
                assert (self.a != self.b) == value(lambda: x != b[0])
                if x is not None:
                    assert (self.a & self.b) == x * b[0] + a[1] * b[1]
    with Netlist().elaborate() as netlist:
        top()
    netlist.simulate(False, compiled=compiled)

def test_struct_operators_of_ports():
    """Everything else about the ports stays the same"""
    port = Input(_OperatorVector)
    other = Input(_OperatorVector)
    assert hash(port) != hash(other) and {port: 1, other: 2}[port] == 1
    assert type(port) is type(other)
    # Only types with their own operators are different
    assert not hasattr(Input(logic), "_type_operators") and not hasattr(Input(Pixel), "_type_operators")
    class top(Module):
        in_a = Input(_OperatorVector)
        out_a = Output(_OperatorVector)
        def body(self):
            self.out_a <<= self.in_a - self.in_a
    with pytest.raises(SyntaxErrorException, match="No result type can be found"):
        with Netlist().elaborate():
            top()

def test_struct_values_sim():
    """Values in a test bench are tuples or dictionaries. The type can't be used for that, because it would create nets"""
    class top(Module):
        in_a = Input(Pixel)
        out_a = Output(Pixel)
        def body(self):
            self.out_a <<= self.in_a
        def simulate(self):
            def check(*expected):
                assert (self.out_a.r.sim_value, self.out_a.g.sim_value, self.out_a.b.sim_value) == expected
            self.in_a <<= (1, 2, 3)
            yield 10
            check(1, 2, 3)
            self.in_a <<= {"b": 4, "g": 5, "r": 6}
            yield 10
            check(6, 5, 4)
            for args, kwargs in (((1, 2, 3), {}), ((), {"r": 1, "g": 2, "b": 3})):
                with pytest.raises(SyntaxErrorException, match="Pixel can't be composed of its members during simulation"):
                    self.in_a <<= Pixel(*args, **kwargs)
            yield 10
            check(6, 5, 4)
    test.simulation(top, inspect.currentframe().f_code.co_name)

def test_struct_with_method():
    pixel_width = 12

    class Pixel(Struct):
        r = Unsigned(pixel_width)
        g = Unsigned(pixel_width)
        b = Unsigned(pixel_width)

        def blend(self, other, alpha):

            def blend_mono(in1, in2):
                pix1 = in1 * alpha
                pix2 = in2 * (255-alpha)
                top = self.r.get_net_type().length + 8 - 1
                return (pix1 + pix2 + 127)[top:8]
            result = Wire(Pixel)
            result.r <<= blend_mono(self.r, other.r)
            result.g <<= blend_mono(self.g, other.g)
            result.b <<= blend_mono(self.b, other.b)
            return result

    class AlphaBender(Module):
        in1 = Input(Pixel)
        in2 = Input(Pixel)
        alpha = Input(Unsigned(8))
        outp = Output(Pixel)

        def body(self):
            self.outp <<= self.in1.blend(self.in2, self.alpha)

    test.rtl_generation(AlphaBender, inspect.currentframe().f_code.co_name)


def test_struct_to_number(mode: str = "rtl"):
    pixel_width = 8

    class Top(Module):
        in1 = Input(GPixel(pixel_width))
        outp = Output()

        def body(self):
            self.outp <<= explicit_adapt(self.in1, Unsigned(length=self.in1.get_num_bits()))

        def simulate(self):
            def test(r,g,b):
                self.in1.r <<= r
                self.in1.g <<= g
                self.in1.b <<= b
                yield 0
                expected = b << pixel_width * 2 | g << pixel_width | r
                actual = self.outp.sim_value
                assert actual == expected, f"Expected {expected:x}, got {actual:x} for rgb: {r:x},{g:x},{b:x}"

            yield 10
            for x in range(16):
                yield from test(x, 2*x, 3*x)
            print("Done")


    if mode == "rtl":
        test.rtl_generation(Top, inspect.currentframe().f_code.co_name)
    else:
        test.simulation(Top, "test_struct_to_number")

def test_number_to_struct(mode: str = "rtl"):
    pixel_width = 8

    class Top(Module):
        in1 = Input(Unsigned(pixel_width * 3))
        outp = Output(GPixel(pixel_width))

        def body(self):
            self.outp <<= explicit_adapt(self.in1, self.outp.get_net_type())

        def simulate(self):
            def test(r,g,b):
                self.in1 <<= b << pixel_width * 2 | g << pixel_width | r
                yield 0
                assert self.outp.r == r, f"Expected R {r:x}, got {self.outp.r.sim_value:x} for rgb: {r:x},{g:x},{b:x}"
                assert self.outp.g == g, f"Expected G {g:x}, got {self.outp.g.sim_value:x} for rgb: {r:x},{g:x},{b:x}"
                assert self.outp.b == b, f"Expected B {b:x}, got {self.outp.b.sim_value:x} for rgb: {r:x},{g:x},{b:x}"

            yield 10
            for x in range(16):
                yield from test(x, 2*x, 3*x)
            print("Done")


    if mode == "rtl":
        test.rtl_generation(Top, inspect.currentframe().f_code.co_name)
    else:
        test.simulation(Top, "test_struct_to_number")

def test_number_to_struct_sim():
    test_number_to_struct("sim")


def test_struct_number_conversion_sim():
    """
    Conversions work on the bit-pattern of the members, which is different from their value for signed and fractional numbers.
    """
    class Sample(Struct):
        s = Signed(4)
        f = Number(length=6, signed=True, precision=3)
        u = Number(length=5, signed=False, precision=2)

    class top(Module):
        num_in = Input(Unsigned(15))
        s_out = Output(Signed(4))
        f_out = Output(Number(length=6, signed=True, precision=3))
        u_out = Output(Number(length=5, signed=False, precision=2))
        num_out = Output(Unsigned(15))

        def body(self):
            self.sample = Wire(Sample)
            self.sample <<= explicit_adapt(self.num_in, Sample)
            self.s_out <<= self.sample.s
            self.f_out <<= self.sample.f
            self.u_out <<= self.sample.u
            self.num_out <<= explicit_adapt(self.sample, Unsigned(15))

        def simulate(self) -> TSimEvent:
            for s, f, u in ((0, 0, 0), (7, 31, 31), (8, 32, 16), (15, 63, 1), (9, 5, 22), (3, 42, 7)):
                bits = u << 10 | f << 4 | s # The first member has the lowest bits
                self.num_in <<= bits
                yield 10
                assert self.s_out.sim_value == (s if s < 8 else s - 16)
                assert float(self.f_out.sim_value) == (f if f < 32 else f - 64) / 8
                assert float(self.u_out.sim_value) == u / 4
                assert self.num_out.sim_value == bits
            self.num_in <<= None
            yield 10
            assert self.s_out.sim_value is None
            assert self.num_out.sim_value is None

    test.simulation(top, "test_struct_number_conversion_sim")

@pytest.mark.parametrize("stage", ("reg", "forward_buf", "fifo", "arbiter"))
def test_nested_struct_storage_sim(stage: str):
    """
    Structs within structs have to go through registers, buffers, memories and arbiters unchanged
    """
    class Inner(Struct):
        s = Signed(4)
        u = Unsigned(4)
    class Payload(Struct):
        i1 = Inner
        i2 = Inner
        n = Unsigned(8)
    class Stream(ReadyValid):
        data = Payload

    class top(Module):
        clk = ClkPort()
        rst = RstPort()
        s_in = Input(Stream)
        s_out = Output(Stream)

        def body(self):
            if stage == "reg":
                self.s_out.data <<= Reg(self.s_in.data)
                self.s_out.valid <<= Reg(self.s_in.valid)
                self.s_in.ready <<= 1
            elif stage == "forward_buf":
                self.s_out <<= ForwardBuf(self.s_in)
            elif stage == "fifo":
                self.s_out <<= Fifo(depth=4)(self.s_in)
            else:
                self.idle_req = Wire(Stream)
                self.idle_req.valid <<= 0
                self.idle_req.data <<= self.s_in.data
                self.rsp = Wire(Stream)
                self.rsp.valid <<= 0
                self.rsp.data <<= self.s_in.data
                self.arbiter = GenericRVArbiter(request_if=Stream, response_if=Stream, max_outstanding_responses=100, arbitration_algorithm=FixedPriorityArbiter)
                self.arbiter.get_client("a", 0).request <<= self.s_in
                self.arbiter.get_client("b", 1).request <<= self.idle_req
                self.rsp_a = Wire(Stream)
                self.rsp_b = Wire(Stream)
                self.rsp_a <<= self.arbiter.get_client("a", None).response
                self.rsp_b <<= self.arbiter.get_client("b", None).response
                self.rsp_a.ready <<= 1
                self.rsp_b.ready <<= 1
                self.arbiter.output_response <<= self.rsp
                self.s_out <<= self.arbiter.output_request

        def simulate(self) -> TSimEvent:
            def members(data):
                return (data.i1.s, data.i1.u, data.i2.s, data.i2.u, data.n)

            expected = []
            received = []
            self.clk <<= 0
            self.rst <<= 1
            self.s_in.valid <<= 0
            self.s_in.data <<= None
            self.s_out.ready <<= 1
            for cycle in range(40):
                if cycle == 4:
                    self.rst <<= 0
                accepted = False
                if cycle >= 6 and cycle < 26:
                    values = (cycle % 16 - 8, 15 - cycle % 16, 7 - cycle % 16, cycle % 13, cycle * 9)
                    self.s_in.valid <<= 1
                    for member, value in zip(members(self.s_in.data), values):
                        member <<= value
                    accepted = True
                else:
                    self.s_in.valid <<= 0
                yield 5
                if accepted and self.s_in.ready == 1:
                    expected.append(values)
                if cycle >= 6 and self.s_out.valid == 1:
                    received.append(tuple(int(member.sim_value) for member in members(self.s_out.data)))
                self.clk <<= 1
                yield 5
                self.clk <<= 0
            assert len(expected) >= 10
            assert received == expected

    test.simulation(top, f"test_nested_struct_storage_{stage}")

def test_multi_assign(mode: str = "rtl"):
    pixel_width = 8

    class Top(Module):
        outp = Output(GPixel(pixel_width))
        outp2 = Output(GPixel(pixel_width))
        outp3 = Output(GPixel(pixel_width))

        def body(self):
            self.outp <<= GPixel(pixel_width)(0,1,2)
            self.outp2 <<= GPixel(pixel_width)(0x10,0x11,b=0x12)
            #self.outp3 <<= GPixel(pixel_width)(0x20,b=0x22)

        def simulate(self):
            yield 10
            print("Done")

    if mode == "rtl":
        test.rtl_generation(Top, inspect.currentframe().f_code.co_name)
    else:
        test.simulation(Top, "test_multi_assign")

# This should fail, but it doesn't: we shouldn't allow multiple drivers, even if they are through reversed members of interfaces
@pytest.mark.skip(reason="This test is failing at the moment: we shouldn't allow multiple drivers, even if they are through reversed members of interfaces")
def test_illegal_branch(mode: str = "rtl"):
    class If(Interface):
        fwd = logic
        rev = Reverse(logic)

    class Producer(Module):
        o = Output(If)

        def body(self):
            self.o.fwd <<= 1

    class Consumer(Module):
        i = Input(If)

        def body(self):
            self.i.rev <<= 0

    class Top(Module):
        def body(self):
            p = Producer()
            c1 = Consumer()
            c2 = Consumer()

            c1.i <<= p.o

        def simulate(self):
            yield 10
            print("Done")

    if mode == "rtl":
        with ExpectError(SyntaxErrorException):
            test.rtl_generation(Top, inspect.currentframe().f_code.co_name)
    else:
        test.simulation(Top, "test_illegal_branch")


def test_struct_sub_module(mode: str = "rtl"):
    pixel_width = 8

    class Sub(Module):
        in1 = Input(GPixel(pixel_width))
        in2 = Input(GPixel(pixel_width))
        outp = Output(GPixel(pixel_width))

        def body(self):
            self.outp <<= Select(1, self.in1, self.in2)

    class Top(Module):
        in1 = Input(GPixel(pixel_width))
        outp = Output()

        def body(self):
            self.outp <<= Sub(self.in1, self.in1)

    if mode == "rtl":
        test.rtl_generation(Top, inspect.currentframe().f_code.co_name)
    else:
        assert False

class Data(Interface):
    ready = Reverse(logic)
    valid = logic
    data = Unsigned(16)
    data2 = Signed(13)

def test_interface_wire(mode: str = "rtl"):
    class top(Module):
        in2 = Input(Data)
        out2 = Output(Data)

        def body(self):
            x1 = Wire(Data)
            #x2 = Wire(Data)

            x1 <<= self.in2
            #x2 <<= x1
            #self.out2 <<= x2
            self.out2 <<= x1

    test.rtl_generation(top, inspect.currentframe().f_code.co_name)

def test_interface_wire2(mode: str = "rtl"):
    class top(Module):
        in2 = Input(Data)
        out2 = Output(Data)

        def body(self):
            x1 = Wire(Data)
            x2 = Wire(Data)

            x1 <<= self.in2
            x2 <<= x1
            self.out2 <<= x2

    test.rtl_generation(top, inspect.currentframe().f_code.co_name)

def test_interface_wire3(mode: str = "rtl"):
    class top(Module):
        in2 = Input(Data)
        out2 = Output(Data)

        def body(self):
            x0 = self.in2
            x1 = Wire(Data)
            x2 = Wire(Data)
            x3 = self.out2

            x1 <<= self.in2
            x2 <<= x1
            self.out2 <<= x2

    test.rtl_generation(top, inspect.currentframe().f_code.co_name)


class BiDir(Interface):
    fwd = Unsigned(2)
    bwd = Reverse(logic)

def test_bidir_interface(mode: str = "rtl"):

    class mod(Module):
        mod_out = Output(BiDir)

        def body(self):
            pass
            self.mod_out.fwd <<= 2

    class top(Module):
        top_in = Input(BiDir)

        def body(self):
            top_w = Wire(BiDir)

            #m = mod()
            #top_w <<= m()
            top_w <<= self.top_in

            top_w.bwd <<= 1
            top_w.bwd.BBB = True
            print(f"source: {hex(id(top_w.bwd._partial_sources[0][1].far_end))}, top_w.bwd: {hex(id(top_w.bwd))}, sink: {hex(id(first(top_w.bwd._sinks.keys())))}")
            pass

    test.rtl_generation(top, inspect.currentframe().f_code.co_name)


class RevOnly(Interface):
    bwd = Reverse(logic)


def test_bidir_interface2(mode: str= "rtl"):

    class mod(Module):
        mod_out = Output(RevOnly)

        def body(self):
            pass
            #self.mod_out.fwd <<= 2

    class top(Module):
        top_out = Output(RevOnly)

        def body(self):
            top_w = Wire(RevOnly)

            m = mod()
            top_w <<= m.mod_out
            self.top_out <<= top_w

    test.rtl_generation(top, inspect.currentframe().f_code.co_name)

# This test doesn't add anything that we haven't tested already
#class Request(ReadyValid):
#    data = Unsigned(16)
#
#def test_bidir_interface3(mode: str= "rtl"):
#
#    class mod(Module):
#        mod_out = Output(Request)
#
#        def body(self):
#            pass
#            #self.mod_out.fwd <<= 2
#
#    class top(Module):
#        top_out = Output(Request)
#
#        def body(self):
#            top_w = Wire(Request)
#
#            m = mod()
#            top_w <<= m.mod_out
#            self.top_out <<= top_w
#
#    test.rtl_generation(top, inspect.currentframe().f_code.co_name)


class GenIf(Interface):
    fwd = GenericMember

def test_generic_interface(mode: str = "rtl"):

    class mod(Module):
        mod_out = Output(GenIf)

        def body(self):
            x = Wire(Unsigned(8))
            x <<= 42
            self.mod_out.fwd <<= x

    class top(Module):
        o = Output()

        def body(self):
            top_if = Wire(GenIf)

            mmm = mod()
            top_if <<= mmm.mod_out

            self.o <<= top_if.fwd


    test.rtl_generation(top, inspect.currentframe().f_code.co_name)



class GenIfR(Interface):
    rev = Reverse(GenericMember)

def test_generic_interface_rev(mode: str = "rtl"):

    class mod(Module):
        mod_out = Output(GenIfR)
        x = Output()
        def body(self):
            self.x <<= 42 & self.mod_out.rev

    class top(Module):
        i = Input(Unsigned(4))
        o = Output()
        def body(self):
            top_if = Wire(GenIfR)

            mmm = mod()
            top_if <<= mmm.mod_out
            top_if.rev <<= self.i
            self.o <<= mmm.x



    test.rtl_generation(top, inspect.currentframe().f_code.co_name)


class GenIf2(Interface):
    fwd = GenericMember


def test_generic_interface2():
    class Consumer(Module):
        clk = ClkPort()
        rst = RstPort()
        inp = Input(GenIf2)

        def body(self):
            self.x = Reg(self.inp.fwd)


    class Producer(Module):
        clk = ClkPort()
        rst = RstPort()
        outp = Output(GenIf2)

        def body(self):
            x = Wire(Unsigned(8))
            x <<= Reg(Unsigned(8)(x+1))
            self.outp.fwd <<= x

    class top(Module):
        clk = ClkPort()
        rst = RstPort()

        def body(self):
            c = Consumer()
            p = Producer()
            c.inp <<= p.outp

    test.rtl_generation(top, inspect.currentframe().f_code.co_name)

def test_member_type_propagation(mode: str = "rtl"):
    class Top(Module):
        inp = Input(ApbIf(Unsigned(32), Unsigned(32)))
        outp = Output(ApbIf(Unsigned(32)))

        class Inner(Module):
            i_inp = Input(ApbIf(Unsigned(32)))
            i_outp = Output(ApbIf(Unsigned(32)))

            def body(self):
                self.i_outp <<= self.i_inp

        def body(self):
            self.outp <<= Top.Inner(self.inp)

    if mode == "rtl":
        test.rtl_generation(Top, inspect.currentframe().f_code.co_name)
    else:
        test.simulation(Top, "test_multi_assign")


def _composite_assignment(base, source_members: dict, sink_members: dict):
    """
    Assigns a wire of one type to a wire of another one, and returns the members of the result in simulation
    """
    Source = type("Source", (base, ), dict(source_members))
    Sink = type("Sink", (base, ), dict(sink_members))
    results = []
    class Top(Module):
        a = Input(Unsigned(3))
        b = Input(Unsigned(4))
        out_a = Output(Unsigned(3))
        out_b = Output(Unsigned(4))
        def body(self):
            source = Wire(Source)
            source.a <<= self.a
            source.b <<= self.b
            if "c" in source_members:
                source.c <<= 1
            sink = Wire(Sink)
            sink <<= source
            self.out_a <<= sink.a
            self.out_b <<= sink.b
        def simulate(self):
            for a, b in ((5, 2), (0, 15)):
                self.a <<= a
                self.b <<= b
                yield 10
                results.append((int(self.out_a.sim_value), int(self.out_b.sim_value)))

    with Netlist().elaborate() as netlist:
        Top()
    netlist.generate(SystemVerilog(StrStream()))
    netlist.simulate(os.devnull)
    return results

_FIXED = {"a": Unsigned(3), "b": Unsigned(4)}
_GENERIC = {"a": GenericMember, "b": Unsigned(4)}
_GENERIC_INSTANCE = {"a": GenericMember(), "b": Unsigned(4)}
_EXTRA = {**_FIXED, "c": logic}
_OTHER = {"a": Unsigned(2), "b": Unsigned(4)}

@pytest.mark.parametrize("base", (Struct, Interface))
@pytest.mark.parametrize("source, sink", (
    (_FIXED, _FIXED), (_GENERIC, _FIXED), (_FIXED, _GENERIC), (_GENERIC, _GENERIC), (_GENERIC_INSTANCE, _GENERIC_INSTANCE)
))
def test_assign_different_composites(base, source, sink):
    """Different types can be assigned if they have the same members, or generic ones"""
    assert _composite_assignment(base, source, sink) == [(5, 2), (0, 15)]

@pytest.mark.parametrize("base", (Struct, Interface))
@pytest.mark.parametrize("source, sink", ((_FIXED, _EXTRA), (_EXTRA, _FIXED), (_FIXED, _OTHER), (_GENERIC, _EXTRA)))
def test_assign_incompatible_composites(base, source, sink):
    """Neither missing nor additional members are allowed, and structs don't get converted implicitly"""
    with pytest.raises(SyntaxErrorException) as error:
        _composite_assignment(base, source, sink)
    assert "Can't generate adaptor from Source to Sink" in " ".join(str(error.value).split())

def test_generic_member_unknown_size():
    Generic = type("Generic", (Struct, ), dict(_GENERIC))
    class Top(Module):
        a = Input(Unsigned(3))
        o = Output(Unsigned(7))
        def body(self):
            w = Wire(Generic)
            w.a <<= self.a
            w.b <<= 1
            self.o <<= explicit_adapt(w, Unsigned(7))
    with pytest.raises(SyntaxErrorException) as error:
        with Netlist().elaborate():
            Top()
    assert "The size of Generic is not known, because the type of its member 'a' is generic" in " ".join(str(error.value).split())

@pytest.mark.parametrize("base", (Struct, Interface))
def test_generic_member_on_top_level(base):
    Generic = type("Generic", (base, ), dict(_GENERIC))
    class Top(Module):
        i = Input(Generic)
        o = Output(Unsigned(4))
        def body(self):
            self.o <<= self.i.b
    with pytest.raises(SyntaxErrorException) as error:
        with Netlist().elaborate():
            Top()
    assert "These have no type: Top.i_a" in " ".join(str(error.value).split())


def test_find_in_member_junctions():
    """
    Looking for a junction in the list of members looks for that very junction: it doesn't create gates during elaboration and
    doesn't compare values during simulation
    """
    def check(pixel, other):
        for members in (pixel.get_all_member_junctions(add_self=False), pixel.get_leaf_member_junctions()):
            assert pixel.r in members and pixel.g in members and pixel.b in members
            assert other not in members
            assert pixel not in members
            assert 0 not in members
            assert [members.index(member) for member in (pixel.r, pixel.g, pixel.b)] == [0, 1, 2]
            assert members.index(pixel.b, 1) == 2
            assert members.index(pixel.b, -1) == 2
            with pytest.raises(ValueError):
                members.index(pixel.b, 0, 2)
            with pytest.raises(ValueError):
                members.index(other)
            assert members.count(pixel.b) == 1
            assert members.count(other) == 0
            with pytest.raises(ValueError):
                members.remove(other)
            members.remove(pixel.g)
            assert len(members) == 2 and members[0] is pixel.r and members[1] is pixel.b
        assert pixel in pixel.get_all_member_junctions(add_self=True)

        # Things made of these lists work the same way
        members = pixel.get_leaf_member_junctions()
        assert members[2] is pixel.b and members[-1] is pixel.b
        extended = pixel.get_leaf_member_junctions()
        extended += [other]
        for new_members, has_other in (
            (members[:], False), (members[1:], False), (members[::-1], False), (members.copy(), False), (copy.copy(members), False),
            (members + [other], True), ([other] + members, True), (members + members, False), (extended, True)
        ):
            assert pixel.g in new_members and pixel.b in new_members
            assert (other in new_members) == has_other
        assert [id(member) for member in [other] + members] == [id(member) for member in (other, pixel.r, pixel.g, pixel.b)]
        assert [id(member) for member in members + [other]] == [id(member) for member in (pixel.r, pixel.g, pixel.b, other)]
        for bad in ((other, ), None):
            with pytest.raises(TypeError):
                members + bad
            with pytest.raises(TypeError):
                bad + members

        assert members == members.copy() and members == [pixel.r, pixel.g, pixel.b] and [pixel.r, pixel.g, pixel.b] == members
        assert not (members != members.copy())
        assert members != [pixel.r, pixel.g, other] and members != members[1:]
        assert not (members == [pixel.r, pixel.g, other])
        assert members != (pixel.r, pixel.g, pixel.b) # Same as for a normal list

    checks = []

    class top(Module):
        pixel = Input(Pixel)
        other = Input(Unsigned(8))
        out_port = Output(Pixel)
        out_other = Output(Unsigned(8))

        def body(self):
            self.out_port <<= self.pixel
            self.out_other <<= self.other
            check(self.pixel, self.other)
            checks.append("body")

        def simulate(self):
            # All of these have the same value
            for port in (self.pixel.r, self.pixel.g, self.pixel.b, self.other):
                port <<= 0
            yield 1
            check(self.pixel, self.other)
            checks.append("simulate")

    with Netlist().elaborate() as netlist:
        inst = top()
    # Connecting inputs directly to outputs creates adaptors, but there should be no gates
    assert {type(sub_module).__name__ for sub_module in inst.get_sub_modules()} == {"TrivialAdaptor"}
    netlist.simulate(False)
    assert checks == ["body", "simulate"]

class _Pixel(Struct):
    r = Unsigned(4)
    g = Unsigned(4)
class _Pair(Struct):
    first = _Pixel
    second = _Pixel
class _PixelStream(ReadyValid):
    data = Unsigned(4)

def _assign_member(s, w):
    w.r <<= s.a
def _assign_bits(s, w):
    w.r[1:0] <<= s.a[1:0]
def _assign_whole(s, w):
    w <<= s.b
def _assign_nested_member(s, w):
    w.first.r <<= s.a
def _assign_nested_struct(s, w):
    w.first <<= s.b.first
def _assign_untyped(s, w):
    untyped = Wire()
    w.first <<= untyped
    untyped <<= s.b.first
def _assign_element(s, w):
    w.element_0 <<= s.b.element_1
def _assign_element_member(s, w):
    w.element_0.r <<= s.a
def _assign_index(s, w):
    w[0] <<= s.b.element_1

@pytest.mark.parametrize("whole_first", (True, False))
@pytest.mark.parametrize("net_type, assign_part, assign_whole", (
    (_Pixel, _assign_member, _assign_whole),
    (_Pixel, _assign_bits, _assign_whole),
    (_Pair, _assign_nested_member, _assign_whole),
    (_Pair, _assign_nested_struct, _assign_whole),
    (_Pair, _assign_untyped, _assign_whole),
    (_Pair, _assign_nested_member, _assign_nested_struct),
    (Array(_Pixel, 2), _assign_element, _assign_whole),
    (Array(_Pixel, 2), _assign_index, _assign_whole),
    (Array(_Pixel, 2), _assign_element_member, _assign_element),
    (Array(_Pixel, 2), _assign_element_member, _assign_index),
))
def test_member_and_whole_assignment(net_type, assign_part, assign_whole, whole_first):
    """
    Assigning a composite as a whole as well as some of its members is an error, no matter which one comes first
    """
    class top(Module):
        a = Input(Unsigned(4))
        b = Input(net_type)
        y = Output(net_type)
        def body(self):
            w = Wire(net_type)
            for assign in (assign_whole, assign_part) if whole_first else (assign_part, assign_whole):
                assign(self, w)
            self.y <<= w

    with pytest.raises(SyntaxErrorException) as error:
        with Netlist().elaborate():
            top()
    message = " ".join(str(error.value).split())
    assert "is already bound to" in message or "You can't have both partial and full assignment" in message

def test_reverse_member_and_whole_assignment():
    """
    The whole assignment doesn't drive the reverse members of the sink, so these can have a source already
    """
    class top(Module):
        i = Input(_PixelStream)
        o = Output(_PixelStream)
        def body(self):
            w = Wire(_PixelStream)
            w.ready <<= self.o.ready
            w <<= self.i
            self.o.data <<= w.data
            self.o.valid <<= w.valid
        def simulate(self) -> TSimEvent:
            for value in (0, 1, 0):
                self.o.ready <<= value
                self.i.valid <<= 1 - value
                self.i.data <<= value + 5
                yield 10
                assert self.i.ready.sim_value == value
                assert self.o.valid.sim_value == 1 - value
                assert self.o.data.sim_value == value + 5

    test.simulation(top, "test_reverse_member_and_whole_assignment")

class _TwoWay(Interface):
    request = Unsigned(4)
    response = Reverse(_PixelStream)

def _two_sinks(self):
    self.o <<= self.i
    self.p <<= self.i
def _two_sinks_through_wire(self):
    w = Wire(_PixelStream)
    w <<= self.i
    self.o <<= w
    self.p <<= w
def _two_sinks_untyped(self):
    w = Wire()
    self.o <<= w
    self.p <<= w
    w <<= self.i
def _member_then_sink(self):
    self.i.ready <<= self.x
    self.o <<= self.i
def _sink_then_member(self):
    self.o <<= self.i
    self.i.ready <<= self.x
def _nested_member_then_sink(self):
    self.t.response.data <<= 3
    self.u <<= self.t
def _nested_two_sinks(self):
    w = Wire(_TwoWay)
    self.u <<= self.t
    w <<= self.t

def _make_reverse_top(connect):
    class top(Module):
        x = Input(logic)
        i = Input(_PixelStream)
        o = Output(_PixelStream)
        p = Output(_PixelStream)
        t = Input(_TwoWay)
        u = Output(_TwoWay)
        def body(self):
            connect(self)
    return top

@pytest.mark.parametrize("connect", (
    _two_sinks, _two_sinks_through_wire, _two_sinks_untyped, _member_then_sink, _sink_then_member, _nested_member_then_sink, _nested_two_sinks
))
def test_reverse_member_with_two_drivers(connect):
    """
    The sink drives the reverse members of its source, so a source with any of those can only have a single driver for them
    """
    with pytest.raises(SyntaxErrorException) as error:
        with Netlist().elaborate():
            _make_reverse_top(connect)()
    assert "is already bound to" in " ".join(str(error.value).split())

def test_stream_fork_and_monitor():
    """
    The way to have several sinks for a stream is to combine their 'ready' explicitly. All members can be read any number of times.
    """
    class top(Module):
        i = Input(_PixelStream)
        o = Output(_PixelStream)
        p = Output(_PixelStream)
        transfer = Output(logic)
        def body(self):
            self.o.data <<= self.i.data
            self.p.data <<= self.i.data
            self.o.valid <<= self.i.valid & self.p.ready
            self.p.valid <<= self.i.valid & self.o.ready
            self.i.ready <<= self.o.ready & self.p.ready
            self.transfer <<= self.i.valid & self.i.ready
        def simulate(self) -> TSimEvent:
            for valid, o_ready, p_ready in ((0, 1, 1), (1, 0, 1), (1, 1, 0), (1, 1, 1)):
                self.i.data <<= 7
                self.i.valid <<= valid
                self.o.ready <<= o_ready
                self.p.ready <<= p_ready
                yield 10
                assert self.i.ready.sim_value == o_ready & p_ready
                assert self.transfer.sim_value == valid & o_ready & p_ready
                assert (self.o.valid.sim_value, self.p.valid.sim_value) == (valid & p_ready, valid & o_ready)

    test.simulation(top, "test_stream_fork_and_monitor")

def _simulate_assignment(net_type, *values):
    """
    Assigns the values in simulation, one after the other. Returns the values of all the leaf members after that.
    """
    result = {}
    class top(Module):
        i = Input(net_type)
        o = Output(net_type)
        def body(self):
            self.o <<= self.i
        def simulate(self) -> TSimEvent:
            for value in values:
                self.i <<= value
                yield 10
            for name, (member, reverse) in self.o.get_all_member_junctions_with_names(add_self=False).items():
                if not reverse:
                    result["_".join(name)] = member.sim_value
    with Netlist().elaborate() as netlist:
        top()
    netlist.simulate(False)
    return result

@pytest.mark.parametrize("net_type, value, expected", (
    (_Pixel, {"r": 1, "g": 2}, {"r": 1, "g": 2}),
    (_Pixel, {"g": 2, "r": 1}, {"r": 1, "g": 2}),
    (_Pixel, {"r": None, "g": 2}, {"r": None, "g": 2}),
    (_Pair, {"first": {"r": 1, "g": 2}, "second": {"r": 3, "g": 4}}, {"first_r": 1, "first_g": 2, "second_r": 3, "second_g": 4}),
    (_Pair, {"first": None, "second": {"r": 3, "g": 4}}, {"first_r": None, "first_g": None, "second_r": 3, "second_g": 4}),
    (Array(_Pixel, 2), {"element_1": {"r": 1, "g": 2}, "element_0": {"r": 3, "g": 4}}, {"element_0_r": 3, "element_0_g": 4, "element_1_r": 1, "element_1_g": 2}),
    (Array(_Pixel, 2), ({"r": 3, "g": 4}, {"r": 1, "g": 2}), {"element_0_r": 3, "element_0_g": 4, "element_1_r": 1, "element_1_g": 2}),
    # The reverse members are driven from the other side
    (_PixelStream, {"valid": 1, "data": 5}, {"valid": 1, "data": 5}),
))
def test_assign_dict_in_simulation(net_type, value, expected):
    assert _simulate_assignment(net_type, value) == expected

@pytest.mark.parametrize("value, message", (
    ({"r": 1, "g": 2, "x": 3}, "Attempt to assign to nonexistent member x"),
    ({"r": 1, "x": 3}, "Attempt to assign to nonexistent member x"),
    ({"r": 1}, "There's no value for member g"),
    ({}, "There's no value for members r, g"),
    ((1, ), "Assignment to composite type should contain 2 elements. It has 1 elements"),
))
def test_assign_invalid_value_in_simulation(value, message):
    with pytest.raises(SimulationException) as error:
        _simulate_assignment(_Pixel, value)
    assert message in " ".join(str(error.value).split())

def test_member_order():
    """
    Members are in the order of their declaration, the ones of the base classes first
    """
    class Base(Struct):
        z = Unsigned(4)
        m = Unsigned(4)
    class Derived(Base):
        y = Unsigned(4)
        z = Unsigned(8) # Stays where it was in the base
        a = Unsigned(4)
    class Leaf(Derived):
        b = Unsigned(4)
    class Added(Struct):
        z = Unsigned(4)
    Added.add_member("y", Unsigned(4))
    Added.add_member("x", Unsigned(4))
    class AddedLater(Added):
        a = Unsigned(4)
    class Stream(ReadyValid):
        z = Unsigned(4)
        a = Unsigned(4)
    assert tuple(Base.get_members()) == ("z", "m")
    assert tuple(Derived.get_members()) == ("z", "m", "y", "a")
    assert Derived.get_members()["z"][0] is Unsigned(8)
    assert tuple(Leaf.get_members()) == ("z", "m", "y", "a", "b")
    assert tuple(Added.get_members()) == ("z", "y", "x")
    assert tuple(AddedLater.get_members()) == ("z", "y", "x", "a")
    assert tuple(Stream.get_members()) == ("ready", "valid", "z", "a")
    assert tuple(Array(Unsigned(4), 12).get_members()) == tuple(f"element_{idx}" for idx in range(12))

def test_positional_values_in_declaration_order():
    """
    Values without names go to the members in the order of their declaration, and the first member has the lowest bits
    """
    class Color(Struct):
        r = Unsigned(4)
        g = Unsigned(4)
        b = Unsigned(4)
    results = []
    class top(Module):
        i = Input(Color)
        sim_bits = Output(Unsigned(12))
        body_bits = Output(Unsigned(12))
        r = Output(Unsigned(4))
        def body(self):
            self.sim_bits <<= explicit_adapt(self.i, Unsigned(12))
            self.body_bits <<= explicit_adapt(Color(1, 2, 3), Unsigned(12))
            self.r <<= explicit_adapt(Unsigned(12)(0x456), Color).r
        def simulate(self) -> TSimEvent:
            self.i <<= (7, 8, 9)
            yield 10
            results.extend((self.i.r.sim_value, self.sim_bits.sim_value, self.body_bits.sim_value, self.r.sim_value))
    with Netlist().elaborate() as netlist:
        top()
    netlist.simulate(False)
    assert results == [7, 0x987, 0x321, 6]

@pytest.mark.parametrize("old_type, new_type, member_names", (
    (_Pixel, Unsigned(8), ("", )),
    (Unsigned(8), _Pixel, ("_r", "_g")),
    (_Pixel, _Pixel, ("_r", "_g")),
    (_Pixel, _Pair, ("_first_r", "_first_g", "_second_r", "_second_g")),
    (_Pair, _Pixel, ("_r", "_g")),
    (Array(_Pixel, 2), _Pixel, ("_r", "_g")),
    (_PixelStream, _PixelStream, ("_ready", "_valid", "_data")),
))
def test_replace_composite_port_in_construct(old_type, new_type, member_names):
    """
    construct() can replace ports. If the old one had members, their names have to go away as well.
    """
    class Inner(GenericModule):
        i = Input(old_type)
        o = Output(old_type)
        def construct(self, net_type):
            self.i = Input(net_type)
            self.o = Output(net_type)
        def body(self):
            self.o <<= self.i
    class top(Module):
        i = Input(new_type)
        o = Output(new_type)
        def body(self):
            self.inner = Inner(new_type)
            self.inner.i <<= self.i
            self.o <<= self.inner.o
    rtl = StrStream()
    with Netlist().elaborate() as netlist:
        top()
    netlist.generate(SystemVerilog(rtl))
    header = re.search(r"module Inner \((.*?)\);", str(rtl), re.DOTALL).group(1)
    port_names = re.findall(r"(\w+)\s*(?:,|$)", header.strip())
    assert sorted(port_names) == sorted(port + member for port in ("i", "o") for member in member_names), str(rtl)

def test_struct_lhs_name():
    """
    Primitives with a struct as their output can use its name on the left side of an assignment
    """
    class Unpack(Module):
        i = Input(Unsigned(8))
        o = Output(_Pixel)
        def get_inline_block(self, back_end, target_namespace):
            value, _ = self.i.get_rhs_expression(back_end, target_namespace)
            yield InlineStatement((self.o, ), f"assign {self.o.get_lhs_name(back_end, target_namespace)} = {value};\n")
        def is_combinational(self):
            return True
    class top(Module):
        i = Input(Unsigned(8))
        o = Output(_Pixel)
        def body(self):
            self.unpacked = Unpack(self.i)
            self.o <<= self.unpacked
    rtl = StrStream()
    with Netlist().elaborate() as netlist:
        top()
    netlist.generate(SystemVerilog(rtl))
    assert re.search(r"assign \{\w*_r, \w*_g\} = i;", str(rtl)) is not None, str(rtl)

def test_cast_interface_to_same_type():
    """The type of 'data_out' isn't known when the cast is made. Reversed members still have to go in the other direction."""
    class Stream(ReadyValid):
        data = Unsigned(8)
    class PassThrough(Module):
        data_in = Input()
        data_out = Output()
        def body(self):
            self.data_out <<= self.data_in
    class top(Module):
        data_in = Input(Stream)
        data_out = Output(Stream)
        def body(self):
            self.data_out <<= Stream(PassThrough(self.data_in))
        def simulate(self):
            for value in range(8):
                self.data_in.data <<= value * 3
                self.data_in.valid <<= value & 1
                self.data_out.ready <<= (value >> 1) & 1
                yield 10
                assert (self.data_out.data.sim_value, self.data_out.valid.sim_value) == (value * 3, value & 1)
                assert self.data_in.ready.sim_value == (value >> 1) & 1
    with Netlist().elaborate() as netlist:
        top()
    rtl = StrStream()
    netlist.generate(SystemVerilog(rtl))
    top_rtl = str(rtl).split("endmodule")[0]
    for assignment in ("data_out_valid = u_data_out_valid", "data_out_data = u_data_out_data", "u_data_out_ready = data_out_ready"):
        assert f"assign {assignment};" in top_rtl
    Build.simulation(top, False)

class _UnknownTypePair(Struct):
    first = Unsigned(8)
    second = Unsigned(8)
    _enable = logic

def _elaborate_unknown_type(expression):
    class top(Module):
        clk = ClkPort()
        pair = Input(_UnknownTypePair)
        pairs = Input(Array(_UnknownTypePair, 2))
        number = Input(Unsigned(8))
        y = Output()
        def body(self):
            expression(self)
            self.y <<= self.number
    with Netlist().elaborate():
        top()

def _member_in_with_block(self):
    with self.y as net:
        net.first

@pytest.mark.parametrize("expression, action", (
    (lambda s: Reg(s.pair).first, "access 'first'"),
    (lambda s: Reg(s.pair)._enable, "access '_enable'"),
    (lambda s: Wire().first, "access 'first'"),
    (lambda s: s.y.first.second, "access 'first'"),
    (lambda s: Reg(s.pairs)[0].first, "access 'first'"),
    (lambda s: Reg(s.pairs)[0][1].first, "access 'first'"),
    (_member_in_with_block, "access 'first'"),
    (lambda s: list(Reg(s.pairs)), "iterate through the elements"),
    (lambda s: len(Reg(s.pairs)), "get the length"),
    (lambda s: (s.number + 1).get_num_bits(), "get the number of bits"),
))
def test_unknown_type_message(expression, action):
    with pytest.raises((AttributeError, SyntaxErrorException)) as exception:
        _elaborate_unknown_type(expression)
    assert f"Can't {action}: the type of this net isn't known yet." in " ".join(str(exception.value).split())

@pytest.mark.parametrize("expression", (lambda s: s.pair.third, lambda s: s.number.first, lambda s: s.number[3:0].first))
def test_known_type_message(expression):
    with pytest.raises(AttributeError, match="has no attribute"):
        _elaborate_unknown_type(expression)

def test_unknown_type_hasattr():
    """'hasattr' and the default value of 'getattr' work on nets without a type"""
    def check(self):
        assert not hasattr(Reg(self.pair), "first")
        assert getattr(Reg(self.pair), "first", None) is None
        assert not hasattr(Reg(self.pairs)[0], "first")
        with pytest.raises(AttributeError, match="has no attribute"):
            Reg(self.pair).__some_name__
    _elaborate_unknown_type(check)

class Packet(Struct):
    """
    A type with its own operators: packets are the same if their id is
    """
    id = Unsigned(4)
    age = Unsigned(4)
    def __eq__(self, other):
        return self.id == other.id
    def __radd__(self, other):
        return self.id + other
    def __invert__(self):
        return ~self.id
    def __lt__(self, other):
        return self.id < other.id

def _generate_packet_operation(operation):
    class Top(Module):
        clk = ClkPort()
        a = Input(Packet)
        b = Input(Packet)
        number = Input(Unsigned(4))
        packets = Input(Array(Packet, 2))
        y = Output()
        def body(self):
            self.y <<= operation(self)
    with Netlist().elaborate() as netlist:
        Top()
    rtl = StrStream()
    netlist.generate(SystemVerilog(rtl))
    return str(rtl)

@pytest.mark.parametrize("operation, expected", (
    (lambda s, a, b: a == b, "first_id == second_id;"),
    (lambda s, a, b: a != b, "~ (first_id == second_id);"),
    (lambda s, a, b: a < b, "first_id < second_id;"),
    (lambda s, a, b: a > b, "second_id < first_id;"), # Python calls the '<' of the other operand, if it has no '>'
    (lambda s, a, b: s.number + a, "first_id + number;"),
    (lambda s, a, b: 3 + a, "first_id + 2'h3;"),
    (lambda s, a, b: ~a, "~ first_id;"),
    (lambda s, a, b: Reg(s.packets)[0] == Reg(s.packets)[1], "_output_port_element_0_id == "),
    (lambda s, a, b: ~(a == b), "~ (first_id == second_id);"),
    (lambda s, a, b: (a == b) & (b == a), "first_id == second_id & second_id == first_id;"),
    (lambda s, a, b: Select(a == b, a, b) == b, "== second_id;"),
))
def test_type_operator_without_type(operation, expected):
    """
    The type of a register isn't known in 'body', so the operators of the type are called later
    """
    def operation_on_registers(s):
        first = Reg(s.a)
        second = Reg(s.b)
        return operation(s, first, second)
    rtl = _generate_packet_operation(operation_on_registers)
    assert expected in rtl
    # That's what the normal gates would compare as well
    assert "age ==" not in rtl

@pytest.mark.parametrize("operation, expected", (
    (lambda s: s.a == s.b, "a_id == b_id;"),
    (lambda s: s.number + s.a, "a_id + number;"),
    (lambda s: s.packets[0] == s.packets[1], "packets_element_0_id == packets_element_1_id;"),
    # Calling the gate directly is not the same as using the operator
    (lambda s: eq_gate(s.a, s.b), "a_id == b_id && a_age == b_age;"),
    (lambda s: eq_gate(Reg(s.a), Reg(s.b)), "_id && u_output_port_age == u1_output_port_age;"),
    # Types without operators of their own
    (lambda s: Reg(s.number) == Reg(s.number), "u_output_port == u1_output_port;"),
    (lambda s: Reg(s.a.id) == Reg(s.b.id), "u_output_port == u1_output_port;"),
))
def test_type_operator_with_type(operation, expected):
    assert expected in _generate_packet_operation(operation)

@pytest.mark.parametrize("operation", (
    lambda a, number: (a * number).x,
    lambda a, number: (a * Reg(number)).x,
    lambda a, number: (a * (number + 1)).x,
    lambda a, number: (Reg(number) * a).x,
))
def test_type_operator_with_one_type(operation):
    """
    If the type of one operand is known, its operator is called right away, so the result can have a type in 'body' too
    """
    class Scalable(Struct):
        x = Unsigned(4)
        y = Unsigned(4)
        def __mul__(self, number):
            return Scalable((self.x * number)[3:0], (self.y * number)[3:0])
        def __rmul__(self, number):
            return self * number
    class Top(Module):
        clk = ClkPort()
        a = Input(Scalable)
        number = Input(Unsigned(4))
        y = Output()
        def body(self):
            self.y <<= operation(self.a, self.number)
    with Netlist().elaborate() as netlist:
        Top()
    rtl = StrStream()
    netlist.generate(SystemVerilog(rtl))
    assert "a_x * " in str(rtl)

@pytest.mark.parametrize("operation", (
    lambda s: s.a == Reg(s.b),
    lambda s: Reg(s.a) == s.b,
))
def test_type_operator_with_one_type_members(operation):
    """
    It's up to the operator if it can work with an operand that has no type yet
    """
    with pytest.raises(Exception) as error:
        _generate_packet_operation(operation)
    assert "Can't access 'id': the type of this net isn't known yet" in " ".join(str(error.value).split())

def test_type_operator_wire():
    """
    What the error message suggests has to work
    """
    def operation(s):
        a = Wire(Packet)
        b = Wire(Packet)
        a <<= Reg(s.a)
        b <<= Reg(s.b)
        return a == b
    assert "assign y = a_1_id == b_1_id;" in _generate_packet_operation(operation)

@pytest.mark.parametrize("operation, expected", (
    (lambda s, a, b, number: a == b, "a_id == b_id;"),
    (lambda s, a, b, number: a == s.b, "a_id == b_id;"),
    (lambda s, a, b, number: s.a == b, "a_id == b_id;"),
    (lambda s, a, b, number: a != b, "~ (a_id == b_id);"),
    (lambda s, a, b, number: a < b, "a_id < b_id;"),
    (lambda s, a, b, number: a > b, "b_id < a_id;"),
    (lambda s, a, b, number: 3 + a, "a_id + 2'h3;"),
    (lambda s, a, b, number: s.number + a, "a_id + number;"),
    (lambda s, a, b, number: number + a, "a_id + number;"),
    (lambda s, a, b, number: number + s.a, "a_id + number;"),
    (lambda s, a, b, number: ~a, "~ a_id;"),
    # Numbers don't have operators of their own
    (lambda s, a, b, number: number + 3, "number + 2'h3;"),
    (lambda s, a, b, number: number == number, "number == number;"),
))
def test_type_operator_in_with(operation, expected):
    """
    The nets of a 'with' block have the operators of their type as well
    """
    def operation_in_with(s):
        with s.a as a:
            with s.b as b:
                with s.number as number:
                    return operation(s, a, b, number)
    assert expected in _generate_packet_operation(operation_in_with)

def test_type_operator_in_with_without_type():
    def operation(s):
        with Reg(s.a) as a:
            with Reg(s.b) as b:
                return a == b
    assert "_id == " in _generate_packet_operation(operation)

class Vector(Struct):
    """
    A type with operators that are more than a single gate
    """
    x = Unsigned(4)
    y = Unsigned(4)
    def __add__(self, other):
        result = Wire(Vector)
        result.x <<= (self.x + other.x)[3:0]
        result.y <<= (self.y + other.y)[3:0]
        return result
    def __mul__(self, other):
        product = self.x * other.x + self.y * other.y
        return Reg(product)
    def __xor__(self, other):
        swapped = Wire(Unsigned(4))
        swapped[1:0] <<= self.x[3:2]
        swapped[3:2] <<= other.x[1:0]
        return swapped
    def __and__(self, other):
        return self
    def __or__(self, other):
        return 1
    def __lt__(self, other):
        return self.x + self.y < other.x + other.y
    def __gt__(self, other):
        return self.x + other.x # That's not a single bit
    def __rsub__(self, other):
        assert type(other) is int
        return (self.x + other)[3:0]
    def __rshift__(self, other):
        return Reg(self) >> Reg(other)
    def __lshift__(self, other):
        return (1, 2)

def _simulate_vector_operation(operation, has_type):
    class Top(Module):
        clk = ClkPort()
        rst = RstPort()
        a = Input(Vector)
        b = Input(Vector)
        y = Output()
        def body(self):
            if has_type:
                a = Wire(Vector)
                b = Wire(Vector)
                a <<= Reg(self.a)
                b <<= Reg(self.b)
            else:
                a = Reg(self.a)
                b = Reg(self.b)
            self.y <<= operation(a, b)
        def simulate(self):
            self.rst <<= 1
            self.clk <<= 0
            for idx in range(20):
                self.a <<= (idx * 3 % 16, idx * 7 % 16)
                self.b <<= (idx * 5 % 16, idx * 11 % 16)
                yield 5
                self.clk <<= 1
                yield 5
                results.append(repr(self.y.sim_value))
                self.clk <<= 0
                self.rst <<= 0
    results = []
    with Netlist().elaborate() as netlist:
        Top()
    netlist.generate(SystemVerilog(StrStream()))
    netlist.simulate(False)
    return results

@pytest.mark.parametrize("operation", (
    lambda a, b: a + b,
    lambda a, b: a + b + a,
    lambda a, b: a * b, # The register has to find the clock and the reset
    lambda a, b: (a + b) * (b + a),
    lambda a, b: a ^ b,
    lambda a, b: a & b,
    lambda a, b: a | b,
    lambda a, b: a < b,
    lambda a, b: 3 - a,
    lambda a, b: Select(a < b, a + b, b),
    lambda a, b: Reg(a + b) + b,
    lambda a, b: (a ^ b)[3:1],
))
def test_type_operator_without_type_simulation(operation):
    """
    It makes no difference if the operator is called early or late
    """
    results = _simulate_vector_operation(operation, has_type=False)
    assert results == _simulate_vector_operation(operation, has_type=True)
    assert results[-1] != "None"

@pytest.mark.parametrize("operation, message", (
    (lambda a, b: a >> b, "uses itself on nets without a type"),
    (lambda a, b: a << b, "Don't know how to create Constant from value (1, 2)"),
    # The result of a comparison is always a single bit
    (lambda a, b: a > b, "Can't generate adaptor from Number(0...30) to logic"),
))
def test_type_operator_without_type_errors(operation, message):
    with pytest.raises(SyntaxErrorException) as error:
        _simulate_vector_operation(operation, has_type=False)
    assert message in " ".join(str(error.value).split())

class PlusPacket(Struct):
    """
    A type with its own unary plus
    """
    id = Unsigned(4)
    age = Unsigned(4)
    def __pos__(self):
        return self.id + self.age

def _generate_plus(net_type, operation):
    class Top(Module):
        clk = ClkPort()
        a = Input(net_type)
        y = Output()
        def body(self):
            self.y <<= operation(self.a)
    with Netlist().elaborate() as netlist:
        Top()
    rtl = StrStream()
    netlist.generate(SystemVerilog(rtl))
    return str(rtl).replace("unnamed_wire", "u_output_port") # Only the generated names can be different

def _plus_in_with(a):
    with Reg(a) as register:
        return +register

@pytest.mark.parametrize("operation, expected", (
    (lambda a: +a, "assign y = a_id + a_age;"),
    (lambda a: +Reg(a), "assign y = u_output_port_id + u_output_port_age;"),
    (lambda a: ++Reg(a), "assign y = u_output_port_id + u_output_port_age;"), # The second one is for a number
    (_plus_in_with, "assign y = u_output_port_id + u_output_port_age;"),
))
def test_type_operator_unary_plus(operation, expected):
    assert expected in _generate_plus(PlusPacket, operation)

@pytest.mark.parametrize("net_type", (Unsigned(4), Signed(4), Packet, Array(Unsigned(4), 2)))
@pytest.mark.parametrize("operation, same", (
    (lambda a: +a, lambda a: a),
    (lambda a: +Reg(a), lambda a: Reg(a)),
    (lambda a: Reg(+Reg(a)), lambda a: Reg(Reg(a))),
))
def test_unary_plus_without_operator(net_type, operation, same):
    """
    For all other types, it does nothing
    """
    assert _generate_plus(net_type, operation) == _generate_plus(net_type, same)

@pytest.mark.parametrize("operation, same", (
    (lambda a: +a[2:1], lambda a: a[2:1]),
    (lambda a: +Reg(a)[2:1], lambda a: Reg(a)[2:1]),
    (lambda a: +(a + 1) + 1, lambda a: (a + 1) + 1),
    (lambda a: -+Reg(a), lambda a: -Reg(a)),
))
def test_unary_plus_expressions(operation, same):
    assert _generate_plus(Unsigned(4), operation) == _generate_plus(Unsigned(4), same)

def test_type_operator_without_type_names():
    """
    The result can have names, attributes and several sinks, like any other net
    """
    class Top(Module):
        clk = ClkPort()
        a = Input(Packet)
        b = Input(Packet)
        y = Output()
        z = Output()
        def body(self):
            first = Reg(self.a)
            second = Reg(self.b)
            same = first == second
            same.set_rtl_attributes(keep=True)
            self.is_less = first < second
            unused = first == first
            self.y <<= same
            self.z <<= Reg(same) & self.is_less
        def simulate(self):
            self.a <<= (1, 2)
            self.b <<= (3, 4)
            self.clk <<= 0
            yield 5
            self.clk <<= 1
            yield 5
            results.append((self.is_less.sim_value, self.y.sim_value))
    results = []
    with Netlist().elaborate() as netlist:
        Top()
    rtl = StrStream()
    netlist.generate(SystemVerilog(rtl))
    assert "(* keep *) logic same;" in str(rtl)
    assert "assign same = first_id == second_id;" in str(rtl)
    assert "assign is_less = first_id < second_id;" in str(rtl)
    assert "gate" not in str(rtl)
    netlist.simulate(False)
    assert results == [(1, 0)]

def test_type_operator_without_type_generic():
    """
    The same module can be used with a type that has its own operators, and with one that doesn't
    """
    class Compare(Module):
        clk = ClkPort()
        a = Input()
        b = Input()
        same = Output()
        def body(self):
            self.same <<= Reg(self.a) == Reg(self.b)
    class Top(Module):
        clk = ClkPort()
        a = Input(Packet)
        b = Input(Packet)
        c = Input(Unsigned(4))
        d = Input(Unsigned(4))
        packets = Output()
        numbers = Output()
        def body(self):
            self.packets <<= Compare(self.a, self.b)
            self.numbers <<= Compare(self.c, self.d)
    with Netlist().elaborate() as netlist:
        Top()
    rtl = StrStream()
    netlist.generate(SystemVerilog(rtl))
    assert "assign same = u_output_port_id == u1_output_port_id;" in str(rtl)
    assert "assign same = u_output_port == u1_output_port;" in str(rtl)

def test_type_operator_without_type_loop():
    """
    An accumulator: the register in the operator breaks the loop
    """
    class Top(Module):
        clk = ClkPort()
        rst = RstPort()
        a = Input(Vector)
        total = Output(Vector)
        def body(self):
            self.total <<= Reg(Reg(self.a) + self.total)
        def simulate(self):
            self.rst <<= 1
            self.clk <<= 0
            self.a <<= (1, 2)
            for _ in range(6):
                yield 5
                self.clk <<= 1
                yield 5
                self.clk <<= 0
                self.rst <<= 0
            results.append((self.total.x.sim_value, self.total.y.sim_value))
    results = []
    with Netlist().elaborate() as netlist:
        Top()
    netlist.simulate(False)
    assert results == [(4, 8)]

if __name__ == "__main__":
    #test_select_struct()
    #test_select_one_struct()
    #test_select_first_struct("rtl")
    #test_select_first_struct("sim")
    #test_reg_struct()
    #test_struct_of_struct()
    #test_generic_struct()
    #test_struct_with_method()
    #test_struct_to_number("rtl")
    #test_struct_to_number("sim")
    #test_struct_sub_module("rtl")
    #test_number_to_struct("rtl")
    #test_number_to_struct("sim")
    #test_interface_wire("rtl")
    #test_interface_wire2("rtl")
    #test_interface_wire3("rtl")
    #test_number_to_struct_sim()
    #test_multi_assign("sim")
    #test_select_one_struct_default()
    #test_type_propagation()
    #test_type_propagation_through_reg()
    #test_bidir_interface()
    #test_illegal_branch()
    #test_generic_interface()
    #test_generic_interface_rev()
    #test_generic_interface2()
    #test_member_type_propagation()
    test_bidir_interface2()
    #test_bidir_interface3()

"""
Additional tests needed:

    a[3].pink <<= blue
    blue <<= a[0].yellow

Simulation has different behavior, so that needs to be tested as well
"""
