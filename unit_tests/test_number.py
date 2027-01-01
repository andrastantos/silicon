#!/usr/bin/python3

### TODO: add tests for all sorts of slices:
# a[3:1]
# a[1:3]
# a[3:3]
# a[3:1:1]
# a[1:3:1]
# a[3:3:1]
# a[1]

import sys
from pathlib import Path
sys.path.append(str(Path(__file__).parent / ".."))

from typing import *

from silicon import *
from test_utils import *
import inspect
import itertools
import operator
import os
import random
import pytest

class and_gate(Module):
    in_a = Input(logic)
    in_b = Input(logic)
    out_a = Output(logic)
    def generate(self, netlist: 'Netlist', back_end: 'BackEnd') -> str:
        ret_val = ""
        assert back_end.language == "SystemVerilog"
        ret_val += self.generate_module_header(back_end) + "\n"
        with back_end.indent_block():
            ret_val += back_end.indent("assign out_a = in_a & in_b;\n")
        ret_val += "endmodule\n\n\n"
        return ret_val

class or_gate(Module):
    in_a = Input(logic)
    in_b = Input(logic)
    out_a = Output(logic)
    def generate(self, netlist: 'Netlist', back_end: 'BackEnd') -> str:
        ret_val = ""
        assert back_end.language == "SystemVerilog"
        ret_val += self.generate_module_header(back_end) + "\n"
        with back_end.indent_block():
            ret_val += back_end.indent("assign out_a = in_a | in_b;\n")
        ret_val += "endmodule\n\n\n"
        return ret_val

class xor_gate(Module):
    in_a = Input(logic)
    in_b = Input(logic)
    out_a = Output(logic)
    def generate(self, netlist: 'Netlist', back_end: 'BackEnd') -> str:
        ret_val = ""
        assert back_end.language == "SystemVerilog"
        ret_val += self.generate_module_header(back_end) + "\n"
        with back_end.indent_block():
            ret_val += back_end.indent("assign out_a = in_a ^ in_b;\n")
        ret_val += "endmodule\n\n\n"
        return ret_val

class full_adder(Module):
    in_a = Input(logic)
    in_b = Input(logic)
    in_c = Input(logic)
    out_a = Output(logic)
    out_c = Output(logic)

    def body(self):
        self.out_a = xor_gate(self.in_a, xor_gate(self.in_b, self.in_c))
        self.out_c = or_gate(
            and_gate(self.in_a, self.in_b),
            or_gate(
                and_gate(self.in_a, self.in_c),
                and_gate(self.in_b, self.in_c)
            )
        )

def test_mix1():
    class top(Module):
        in_a = Input(Unsigned(length=5))
        in_b = Input(Unsigned(length=16))
        in_c = Input(Unsigned(length=16))
        out_num = Output(Unsigned(length=16))
        out_num_b = Output(Signed(length=16))
        out_a = Output(Unsigned(length=1))
        out_b = Output(Unsigned(length=11))
        out_c = Output(Unsigned(length=5))
        out_d = Output(Unsigned(length=11))

        def body(self):
            # Funny thing. This works:
            #   (a, b) = some_multi_output_gate()
            # This also works:
            #   bus = (a, b, c)
            # This stuff doesn't:
            #   (a, b) = (c, d, e)
            # But, this works too, provided all elements are broken out:
            #   (a, b) = bus
            # This again, is borken:
            #   (a, bus_a) = bus_b
            # But maybe it's an edge-case enough that it doesn't matter. We at least get a Python error for the broken cases.
            # We can also make a 'concat' and a 'split' module if we really want to to make single-line assignments like that work.
            a0 = self.in_a[0]
            #a0_alias1 = a0
            #a0_alias2 = a0
            b0 = self.in_b[0]
            c0 = and_gate(a0, b0)
            #in_a_alias = c0.get_parent_module().in_a
            self.out_num <<= self.in_b & self.in_c
            self.out_num_b <<= 31
            self.out_b[0] <<= c0
            self.out_b[4] <<= and_gate(self.in_a[3], self.in_a[4])
            self.out_b[3:1] <<= self.in_a[2:0]
            self.out_b[10:5] <<= 0
            self.out_c <<= concat(a0, b0, c0, c0, b0)
            # There's a strange artifact in the generation of this code. It outputs:
            #   assign out_d = {{7{1'bX}}, {in_a[4], in_b[0], u1_out}};
            # This is probably not a big deal, but maybe at some point we should optimize away the extra {} braces to improve readability.
            self.out_d[3:0] <<= concat(c0, b0, self.in_a[4])
            self.out_d[10:4] <<= 1

    test.rtl_generation(top, inspect.currentframe().f_code.co_name)

def test_assign():
    class top(Module):
        uout1 = Output(Unsigned(length=16))
        sout1 = Output(Signed(length=16))
        uout2 = Output(Unsigned(length=16))
        sout2 = Output(Signed(length=16))
        in1 = Input(logic)
        in2 = Input(logic)
        out1 = Output(logic)

        def body(self):
            self.out1 = self.in1
            self.uout1 = 42
            self.sout1 = 43
            self.uout2 = -44 # This should blow up (eventually)
            self.sout2 = -45

    with ExpectError(SyntaxErrorException):
        test.rtl_generation(top, inspect.currentframe().f_code.co_name)

def test_concatenate():
    class top(Module):
        uout1 = Output(Unsigned(length=16))
        sout1 = Output(Signed(length=16))
        uin1 = Input(Unsigned(length=4))
        uin2 = Input(Unsigned(length=4))
        sin1 = Input(Signed(length=4))
        sin2 = Input(Signed(length=4))

        def body(self):
            self.uout1 <<= concat(self.uin1, self.uin2)
            self.sout1 <<= concat(self.sin1, self.uin1)

    test.rtl_generation(top, inspect.currentframe().f_code.co_name)

def test_binary_ops():
    class top(Module):
        uout1 = Output(Unsigned(length=4))
        uout2 = Output(Unsigned(length=4))
        uout3 = Output(Unsigned(length=4))
        uout4 = Output(Unsigned(length=4))
        uout5 = Output(Unsigned(length=4))
        uout6 = Output(Unsigned(length=4))
        uout7 = Output(Unsigned(length=4))
        uout8 = Output(Unsigned(length=4))
        uout9 = Output(Unsigned(length=4))
        uout10 = Output(Unsigned(length=4))
        uout11 = Output(Unsigned(length=4))
        uout12 = Output(Unsigned(length=4))
        sout1 = Output(Signed(length=4))
        sout4 = Output(Signed(length=4))
        sout5 = Output(Signed(length=4))
        uin1 = Input(Unsigned(length=4))
        uin2 = Input(Unsigned(length=4))
        uin3 = Input(Unsigned(length=1))
        uin4 = Input(Unsigned(length=3))
        uin5 = Input(Unsigned(length=4))
        sin1 = Input(Signed(length=4))
        sin2 = Input(Signed(length=4))
        sin3 = Input(Signed(length=2))
        sout2 = Output(Signed(length=5))
        sout3 = Output(Signed(length=5))
        lt_out = Output(Unsigned(length=1))
        le_out = Output(Unsigned(length=1))
        eq_out = Output(Unsigned(length=1))
        ne_out = Output(Unsigned(length=1))
        gt_out = Output(Unsigned(length=1))
        ge_out = Output(Unsigned(length=1))
        slsh_out = Output(Signed(length=4+2<<4))
        ulsh_out = Output(Unsigned(length=4+2<<4))
        srsh_out = Output(Signed(length=4+2<<4))
        ursh_out = Output(Unsigned(length=4+2<<4))

        def body(self):
            self.uout1 <<= self.uin1 & self.uin2
            self.sout1 <<= self.sin1 & self.sin1
            self.uout2 <<= self.uin1 & self.uin2 & self.uin3
            self.uout3 <<= self.uin1 & self.uin2 | self.uin1 & self.uin3
            self.uout4 <<= self.uin1 | self.uin2 & self.uin3 | self.uin4
            self.sout4 <<= (self.sin1 & self.sin3) | self.sin1
            self.sout5 <<= (self.sin1 | self.sin3) & self.sin1
            self.uout7 <<= self.uin1 & (self.uin2 | self.uin3)
            self.uout8 <<= self.uin1 | (self.uin2 & self.uin3)
            for i in range(0,4):
                self.uout9[i] <<= self.uin1[i] & (self.uin2[3-i] | self.uin5[i])
                self.uout10[i] <<= (self.uin1 & (self.uin2 | self.uin5))[i]
                self.uout11[3-i] <<= (self.uin1 & (self.uin2 | self.uin5))[i]
                #if i >= 2:
                    #self.uout10[i] = (self.uin1 & (self.uin2 | self.sin1))[i]
                    #self.uout11[3-i] = (self.uin1 & (self.uin2 | self.sin1))[i]
                    #self.uout12[(3-i)*2] = (self.uin1 & (self.uin2 | self.sin1))[i]
            self.sout2 <<= self.sin1 + self.sin2
            self.sout3 <<= self.sin1 - self.sin2
            self.lt_out <<= self.sin1 < self.sin2
            self.le_out <<= self.sin1 <= self.sin2
            self.eq_out <<= self.sin1 == self.sin2
            self.ne_out <<= self.sin1 != self.sin2
            self.gt_out <<= self.sin1 > self.sin2
            self.ge_out <<= self.sin1 >= self.sin2
            self.slsh_out <<= self.sin1 << self.uin1
            self.ulsh_out <<= self.uin1 << self.uin1
            self.srsh_out <<= self.sin1 >> self.uin1
            self.ursh_out <<= self.uin1 >> self.uin1
    test.rtl_generation(top, inspect.currentframe().f_code.co_name)

@pytest.mark.parametrize("ranges", [
    ((-8, 7), (-8, 7)),
    ((-8, 7), (0, 15)),
    ((0, 15), (-8, 7)),
    ((0, 15), (0, 15)),
    ((-8, -3), (-5, -2)),
    ((-8, -3), (2, 5)),
    ((3, 6), (2, 5)),
    ((-8, 7), (-8, 7), (-8, 7)),
    ((-8, 7), (-3, 2), (1, 5)),
])
def test_product_range(ranges):
    """The type of a product must cover the range of the possible results, and nothing more"""
    from itertools import product
    from math import prod
    net_types = tuple(Number(min_val=min_val, max_val=max_val) for min_val, max_val in ranges)
    result_type = net_types[0].result_type(net_types, "PROD")
    values = tuple(prod(v) for v in product(*(range(min_val, max_val + 1) for min_val, max_val in ranges)))
    assert (result_type.min_val, result_type.max_val) == (min(values), max(values))

@pytest.mark.parametrize("formats", [
    # (length, signed, precision) for each operand
    ((4, False, 2), (4, False, 2)),
    ((4, True, 2), (4, True, 2)),
    ((4, False, 2), (4, True, 2)),
    ((5, False, 3), (4, False, 1)),
    ((5, True, 3), (4, False, 0)),
    ((4, False, 0), (5, True, 3)),
    ((4, True, 1), (4, True, 2), (4, False, 1)),
])
def test_fractional_product_type(formats):
    """The product of fractional numbers must be exact and the type of it must cover the range of the possible results"""
    from itertools import product
    from math import prod
    net_types = tuple(Number(length=length, signed=signed, precision=precision) for length, signed, precision in formats)
    result_type = net_types[0].result_type(net_types, "PROD")
    # All possible results as integers, scaled by 2**precision
    values = tuple(prod(v) for v in product(*(range(t.min_sim_val, t.max_sim_val + 1) for t in net_types)))
    precision = sum(t.precision for t in net_types)
    assert result_type.precision == precision
    assert (result_type.min_val, result_type.max_val) == (min(values) >> precision, max(values) >> precision)

@pytest.mark.parametrize("operation", ["SUM", "SUB", "NEG", "ABS"])
def test_additive_result_range(operation):
    """The type of the result must cover the range of the possible results and nothing more, for fractional types as well"""
    from itertools import product
    function, operand_cnt = {
        "SUM": (lambda a, b: a + b, 2),
        "SUB": (lambda a, b: a - b, 2),
        "NEG": (lambda a: -a, 1),
        "ABS": (lambda a: abs(a), 1),
    }[operation]
    net_types = (
        Number(length=4, signed=False),
        Number(length=4, signed=True),
        Number(min_val=-4, max_val=-2),
        Number(length=4, signed=False, precision=2),
        Number(length=4, signed=True, precision=2),
        Number(length=5, signed=True, precision=3),
        Number(min_val=-4, max_val=-2, precision=2),
    )
    for operands in product(net_types, repeat=operand_cnt):
        result_type = operands[0].result_type(operands, operation)
        precision = max(t.precision for t in operands)
        # All possible results as integers, scaled by 2**precision
        ranges = (range(t.min_sim_val, t.max_sim_val + 1) for t in operands)
        scales = tuple(1 << (precision - t.precision) for t in operands)
        values = tuple(function(*(v * s for v, s in zip(vs, scales))) for vs in product(*ranges))
        names = f"{operation} {' '.join(t.__name__ for t in operands)}"
        assert result_type.precision == precision, names
        assert (result_type.min_val, result_type.max_val) == (min(values) >> precision, max(values) >> precision), names

@pytest.mark.parametrize("operation", ["SHL", "SHR"])
def test_shift_result_range(operation):
    """The type of a shift must cover the range of the possible results and nothing more. The binary point doesn't move."""
    net_types = (
        Number(length=4, signed=False),
        Number(length=4, signed=True),
        Number(min_val=2, max_val=5),
        Number(min_val=-4, max_val=-2),
        Number(length=4, signed=False, precision=2),
        Number(length=4, signed=True, precision=2),
        Number(min_val=1, max_val=2, precision=2),
        Number(min_val=-4, max_val=-1, precision=2),
    )
    shift_types = (Number(min_val=0, max_val=3), Number(min_val=1, max_val=1), Number(min_val=1, max_val=3), Number(min_val=3, max_val=3))
    for net_type in net_types:
        for shift_type in shift_types:
            result_type = net_type.result_type((net_type, shift_type), operation)
            values = tuple(
                value << shift if operation == "SHL" else value >> shift
                for value in range(net_type.min_sim_val, net_type.max_sim_val + 1)
                for shift in range(shift_type.min_val, shift_type.max_val + 1)
            )
            precision = net_type.precision
            names = f"{operation} {net_type.__name__} {shift_type.__name__}"
            assert result_type.precision == precision, names
            assert (result_type.min_val, result_type.max_val) == (min(values) >> precision, max(values) >> precision), names

def test_and_result_type():
    """AND narrows to the range of possible results, staying signed only if all operands can be negative."""
    assert Number.Instance.result_type((Unsigned(32), Number(min_val=7, max_val=7)), "AND") is Unsigned(3)
    assert Number.Instance.result_type((Signed(32), Number(min_val=7, max_val=7)), "AND") is Unsigned(3)
    assert Number.Instance.result_type((Unsigned(32), Number(min_val=5, max_val=5)), "AND") is Number(min_val=0, max_val=5)
    assert Number.Instance.result_type((Unsigned(32), Unsigned(4)), "AND") is Unsigned(4)
    assert Number.Instance.result_type((Signed(4), Unsigned(4)), "AND") is Unsigned(4)
    assert Number.Instance.result_type((Signed(8), Signed(4)), "AND") is Signed(8)
    assert Number.Instance.result_type((Unsigned(32), Number(length=8, signed=True, min_val=0, max_val=7)), "AND") is Unsigned(3)
    assert Number.Instance.result_type((Unsigned(8), Signed(8), Unsigned(2)), "AND") is Unsigned(2)

    F02 = Number(length=2, signed=False, precision=2)
    F12 = Number(length=3, signed=False, precision=2)
    SF22 = Number(length=4, signed=True, precision=2)
    assert Number.Instance.result_type((F02, F12), "AND") is F02
    assert Number.Instance.result_type((F02, SF22), "AND") is F02

    # Exhaustively verify every possible bitwise AND result fits within the inferred type
    small_types = (
        Unsigned(1), Unsigned(3), Signed(3), Signed(4),
        Number(min_val=0, max_val=5), Number(min_val=2, max_val=6),
        Number(min_val=-3, max_val=2), Number(min_val=-4, max_val=-1),
        Number(length=6, signed=True, min_val=0, max_val=5),
    )
    for t1, t2 in itertools.product(small_types, repeat=2):
        result_type = Number.Instance.result_type((t1, t2), "AND")
        for v1 in range(t1.min_sim_val, t1.max_sim_val + 1):
            for v2 in range(t2.min_sim_val, t2.max_sim_val + 1):
                res = v1 & v2
                assert result_type.min_sim_val <= res <= result_type.max_sim_val, f"{t1} & {t2}: {v1} & {v2} = {res}"

def test_bitwise_result_range():
    """
    The result type of bitwise operations has the exact range of the possible results. It depends on the types of the inputs only.
    """
    result_type = Number.Instance.result_type
    operations = {"AND": operator.and_, "OR": operator.or_, "XOR": operator.xor}
    ranges = [(low, high) for low in range(-5, 7) for high in range(low, 7)]
    rnd = random.Random(1)
    pairs = list(itertools.product(ranges, repeat=2))
    for _ in range(200):
        lows = rnd.randint(-200, 200), rnd.randint(-200, 200)
        pairs.append(tuple((low, low + rnd.randint(0, 40)) for low in lows))
    for name, operation in operations.items():
        for (min_a, max_a), (min_b, max_b) in pairs:
            values = [operation(a, b) for a in range(min_a, max_a + 1) for b in range(min_b, max_b + 1)]
            net_type = result_type((Number(min_val=min_a, max_val=max_a), Number(min_val=min_b, max_val=max_b)), name)
            assert net_type is Number(min_val=min(values), max_val=max(values)), f"{min_a}...{max_a} {name} {min_b}...{max_b}"

    def constant(value):
        return Number(min_val=value, max_val=value)
    U8, U32 = Unsigned(8), Unsigned(32)
    assert result_type((U32, constant(0xabcd)), "AND") is Number(min_val=0, max_val=0xabcd)
    assert result_type((U8, constant(0x80)), "OR") is Number(min_val=0x80, max_val=0xff)
    assert result_type((U32, U8, constant(6)), "AND") is Number(min_val=0, max_val=6)
    # A more precise range needs fewer bits in the operations that follow
    assert result_type((result_type((U8, constant(0xfe)), "AND"), constant(1)), "SUM").length == 8
    assert result_type((result_type((U8, constant(0x80)), "OR"), constant(0x80)), "SUB") is Unsigned(7)
    # The limits of fractional types are integers, so the range can't be more precise than that
    fraction = Number(length=5, signed=False, precision=2)
    for name, operation in operations.items():
        net_type = result_type((fraction, Number(min_val=1, max_val=2, precision=2)), name)
        values = [operation(a, b) for a in range(32) for b in range(4, 12)]
        assert (net_type.min_val, net_type.max_val, net_type.precision) == (min(values) >> 2, max(values) >> 2, 2)
    # Types without integer bits don't get any
    fraction_only = Number(length=2, signed=False, precision=2)
    for name in operations:
        assert result_type((fraction_only, fraction_only), name) is fraction_only

def test_very_wide_numbers():
    """
    Python doesn't convert integers with more than 4300 digits to decimal numbers
    """
    width = Number.max_length
    class Top(Module):
        clk = ClkPort()
        a = Input(Unsigned(width))
        b = Input(Signed(width))
        def body(self):
            self.masked = Wire()
            self.inverted = Wire()
            self.slice = Wire()
            self.limited = Wire(Number(min_val=3, max_val=(1 << width) - 3))
            self.masked <<= self.a & ((1 << width) - 2)
            self.inverted <<= ~self.a
            self.slice <<= self.b[width - 1:1]
            self.limited <<= Select(self.a[0], 3, (1 << width) - 3)
            self.stored = Wire(Unsigned(width))
            self.stored <<= Reg((1 << width) - 5)
        def simulate(self):
            self.a <<= (1 << width) - 1
            self.b <<= -1
            yield 1
            assert self.masked.sim_value == (1 << width) - 2
            assert self.inverted.sim_value == 0
            assert self.slice.sim_value == (1 << (width - 1)) - 1
            assert self.limited.sim_value == (1 << width) - 3
            self.clk <<= 0
            yield 1
            self.clk <<= 1
            yield 1
            assert self.stored.sim_value == (1 << width) - 5
            Top.checked = True
    Top.checked = False
    with Netlist().elaborate() as netlist:
        Top()
    netlist.generate(SystemVerilog(StrStream()))
    netlist.simulate(os.devnull)
    assert Top.checked

def test_lshift_with_and_mask():
    """Expressions like 1 << (op_a & 7) must infer a tight shift range instead of expanding to 2^32 bits."""
    class Top(Module):
        op_u = Input(Unsigned(32))
        op_s = Input(Signed(32))
        out_u = Output()
        out_s = Output()

        def body(self):
            self.out_u <<= 1 << (self.op_u & 7)
            self.out_s <<= 1 << (self.op_s & 7)

        def simulate(self):
            for u_val, s_val in ((0, 0), (1, -1), (7, -8), (0x12345675, -3), (0xffffffff, -(1 << 31))):
                self.op_u <<= u_val
                self.op_s <<= s_val
                yield 1
                assert self.out_u.sim_value == (1 << (u_val & 7))
                assert self.out_s.sim_value == (1 << (s_val & 7))
            self.checked = True

    with Netlist().elaborate() as netlist:
        top = Top()
    assert top.out_u.get_net_type() is Number(min_val=1, max_val=128)
    assert top.out_s.get_net_type() is Number(min_val=1, max_val=128)
    netlist.generate(SystemVerilog(StrStream()))
    netlist.simulate(os.devnull)
    assert top.checked

def test_shift_and_number_range_guards():
    """Huge shift results, negative shift amounts, and excessively wide Numbers must fail fast instead of freezing Python."""
    with pytest.raises(SyntaxErrorException, match="maximum supported"):
        Number.Instance.result_type((Number(min_val=1, max_val=1), Unsigned(32)), "SHL")
    with pytest.raises(SyntaxErrorException, match="maximum supported"):
        Number.Instance.result_type((Unsigned(16), Number(min_val=0, max_val=Number.max_length)), "SHL")
    with pytest.raises(SyntaxErrorException, match="maximum supported"):
        Number(length=10 ** 9, signed=False)
    with pytest.raises(SyntaxErrorException, match="maximum supported"):
        Number(min_val=0, max_val=1 << Number.max_length)
    with pytest.raises(SyntaxErrorException, match="non-negative"):
        Number.Instance.result_type((Unsigned(8), Signed(4)), "SHL")
    with pytest.raises(SyntaxErrorException, match="non-negative"):
        Number.Instance.result_type((Unsigned(8), Signed(4)), "SHR")

    # Shifting 0 left by a wide type still produces 0, and shifting right by a huge unsigned type must not raise OverflowError
    assert Number.Instance.result_type((Number(min_val=0, max_val=0), Unsigned(64)), "SHL") is Number(min_val=0, max_val=0)
    assert Number.Instance.result_type((Unsigned(32), Unsigned(64)), "SHR") is Unsigned(32)
    assert Number.Instance.result_type((Signed(32), Unsigned(64)), "SHR") is Signed(32)

def test_closure():
    class top(Module):
        uout11 = Output(Unsigned(length=1))
        uin1 = Input(Unsigned(length=1))
        uin2 = Input(Unsigned(length=1))

        def body(self):
            self.uout11[0] <<= (self.uin1 & self.uin2)[0]

    test.rtl_generation(top, inspect.currentframe().f_code.co_name)

def test_closure1():
    class top(Module):
        uout11 = Output(Unsigned(length=1))
        uin1 = Input(Unsigned(length=1))
        uin2 = Input(Unsigned(length=1))

        def body(self):
            self.uout11 <<= (self.uin1 & self.uin2)[0]

    test.rtl_generation(top, inspect.currentframe().f_code.co_name)

def test_closure2():
    class top(Module):
        uout11 = Output(Unsigned(length=1))
        uin1 = Input(Unsigned(length=1))
        uin2 = Input(Unsigned(length=1))

        def body(self):
            self.uout11[0] <<= (self.uin1 | self.uin2)[0]

    test.rtl_generation(top, inspect.currentframe().f_code.co_name)

def test_slices():
    class top(Module):
        uout1 = Output(Unsigned(length=1))
        uout2 = Output(Unsigned(length=2))
        sout1 = Output(Signed(length=8))
        sout4 = Output(Signed(length=8))
        uin1 = Input(Unsigned(length=1))
        uin2 = Input(Unsigned(length=2))
        uin3 = Input(Unsigned(length=3))
        uin4 = Input(Unsigned(length=4))
        uin5 = Input(Unsigned(length=5))
        sin1 = Input(Signed(length=1))
        sin2 = Input(Signed(length=2))
        sin3 = Input(Signed(length=3))
        sin4 = Input(Signed(length=4))
        sin5 = Input(Signed(length=5))

        def body(self):
            self.uout1[0] <<= self.uin1
            self.uout2[1] <<= self.uin1
            self.uout2[0] <<= self.uin1
            self.sout1 <<= self.sin1[0]

    test.rtl_generation(top, inspect.currentframe().f_code.co_name)


def test_slice_new():
    class top(Module):
        uout1 = Output(Unsigned(length=2))
        uout2 = Output(Unsigned(length=2))
        uin1 = Input(Unsigned(length=2))

        def body(self):
            self.uout1[0] <<= self.uin1[0]
            self.uout1[1] <<= self.uin1[1]
            #x = self.uout2[0]
            #x <<= self.uin1[0]
            #self.uout2[1] = self.uin1[1]

    test.rtl_generation(top, inspect.currentframe().f_code.co_name)

def test_slice_with():
    class top(Module):
        uout1 = Output(logic)
        uout2 = Output(logic)
        uin1 = Input(Unsigned(length=2))

        def body(self):
            with self.uin1[0] as x:
                self.uout2 <<= x
            self.uout1 <<= self.uin1[1]

    test.rtl_generation(top, inspect.currentframe().f_code.co_name)

def test_slice_slice():
    class top(Module):
        uout1 = Output(logic)
        uout2 = Output(Unsigned(length=5))
        uout3 = Output(Unsigned(length=5))
        uout4 = Output(Unsigned(length=5))
        uin1 = Input(Unsigned(length=10))
        uin2 = Input(logic)

        def body(self):
            # Here a bunch of intermediate wires are generated.
            # The reason is that Verilog doesn't like concatenated slices like this.
            # Theoretically (and there was a time when that was the case) we could collapse
            # these ranges, but that arguably is such an edge-case, it's not really worth it.
            # The reason BTW we don't collapse it anymore is that we don't know if there's
            # a type-change in the middle. Now, we *could* know that by looking at the keys,
            # as type-change can only happen when a single element is selected, in fact, it
            # must happen in that case, if the slice-change is to continue, but that's for
            # later, maybe, when Arrays come back to life.
            self.uout1 <<= self.uin1[5:2][1]
            self.uout2 <<= self.uin1[9:3][6:1][5:1]
            self.uout3[4:1][1] <<= self.uin1[0]
            self.uout3[4:1][3:2] <<= self.uin2
            self.uout3[1:0] <<= self.uin1[2]

    test.rtl_generation(top, inspect.currentframe().f_code.co_name)

def test_partial_assign():
    class top(Module):
        uout = Output(Unsigned(length=5))
        uin = Input(Unsigned(length=10))

        def body(self):
            self.uout[1] <<= self.uin[0]
            self.uout[0] <<= self.uin[1]
            #self.uout3[4:1][3:2] <<= self.uin1[1]
            #self.uout3[1:0] = self.uin1[2]

    with ExpectError(SyntaxErrorException):
        test.rtl_generation(top, inspect.currentframe().f_code.co_name)

def test_decorator_slice():
    @module(1)
    def return_slice(a) -> Output:
        return a[0]
    @module(1)
    def get_slice(a, b) -> Output:
        return a+b

    class Top(Module):
        out_a = Output(Unsigned(5))
        out_b = Output(Unsigned(5))
        in_a = Input(Unsigned(3))
        in_b = Input(Unsigned(3))

        def body(self):
            self.out_a <<= return_slice(self.in_a)
            self.out_b <<= get_slice(self.in_a[2:0], self.in_b[1])

    test.rtl_generation(Top, inspect.currentframe().f_code.co_name)

def test_slice_sim():
    # TODO: test simulation, where 'simulate' function does slice assignment using = and <<=
    # TODO: test sim where we yield a slice (that should maybe be an error??)
    pass

def test_slice_as_return():

    class Top(Module):
        out_a = Output(Unsigned(5))
        out_b = Output(Unsigned(8))
        in_a = Input(Unsigned(4))
        in_b = Input(Unsigned(4))
        in_c = Input(logic)

        def body(self):
            def daa_correct_digit(digit, sub_not_add):
                new_val = Select(sub_not_add, digit + 1, digit - 1)
                return new_val[4], new_val[3:0]

            daa_step_1_carry, daa_digit_1 = daa_correct_digit(self.in_a, self.in_c)
            daa_step_2_carry, daa_digit_2 = daa_correct_digit(self.in_a, self.in_c)
            daa_res = concat(daa_digit_2, daa_digit_1)
            self.out_a <<= self.in_b + daa_step_1_carry + daa_step_2_carry
            self.out_b <<= daa_res

    test.rtl_generation(Top, inspect.currentframe().f_code.co_name)

def test_local_slice():

    class Top(Module):
        out_a = Output(Unsigned(5))
        in_c = Input(logic)

        def body(self):
            x = self.out_a[3:0]
            x <<= self.in_c
            self.out_a[4] <<= 1

    test.rtl_generation(Top, inspect.currentframe().f_code.co_name)

def test_wire_to_wire_loop():

    class Top(Module):
        out_a = Output(Unsigned(5))
        in_c = Input(Unsigned(4))

        def body(self):
            y = Wire(Unsigned(4))
            y[2:0] <<= self.in_c[2:0]
            y[3] <<= y[3]
            self.out_a <<= y

    with ExpectError(SyntaxErrorException):
        test.rtl_generation(Top, inspect.currentframe().f_code.co_name)

def test_precedence():
    class Top(Module):
        in1 = Input(Unsigned(8))
        in2 = Input(Unsigned(8))
        alpha = Input(Unsigned(8))
        outp = Output(Unsigned(8))

        def body(self):
            #pix1 = self.in1 * self.alpha
            pix2 = self.in2 * (255-self.alpha)
            #self.outp <<= (pix1 + pix2)[15:8]
            self.outp <<= pix2[15:8]

    test.rtl_generation(Top, inspect.currentframe().f_code.co_name)

def test_fractional1():
    class Top(Module):
        in1 = Input(Number(length=8, signed=False, precision=3))
        in2 = Input(Number(length=8, signed=False, precision=4))
        outp = Output(Number(length=10, signed=False, precision=4))

        def body(self):
            self.outp <<= self.in1 + self.in2

    test.rtl_generation(Top, inspect.currentframe().f_code.co_name)

def test_fractional2():
    class Top(Module):
        in1 = Input(Number(length=8, signed=True, precision=3))
        in2 = Input(Number(length=8, signed=False, precision=4))
        outp = Output(Number(length=10, signed=True, precision=3))

        def body(self):
            self.outp <<= self.in1 + self.in2

    test.rtl_generation(Top, inspect.currentframe().f_code.co_name)

def test_fractional_const():
    class Top(Module):
        in1 = Input(Number(length=8, signed=False, precision=3))
        outp = Output(Number(length=10, signed=False, precision=4))

        def body(self):
            self.outp <<= self.in1 + Number(length=8, signed=False, precision=3)(1.1)

    test.rtl_generation(Top, inspect.currentframe().f_code.co_name)

def test_fractional1_sim():
    class Top(Module):
        in1 = Input(Number(length=8, signed=False, precision=3))
        in2 = Input(Number(length=8, signed=False, precision=4))
        outp = Output(Number(length=10, signed=False, precision=4))

        def body(self):
            self.outp <<= self.in1 + self.in2

        def simulate(self) -> TSimEvent:
            print("Simulation started")
            self.in1 <<= 1.1 # should get rounded to 1.125
            self.in2 <<= 2
            now = yield 10
            assert self.outp.sim_value == 3.125
            print("Done")

    test.simulation(Top, inspect.currentframe().f_code.co_name)

def test_fractional_sim_precision():
    """Whatever is assigned to a net in simulation, must end up having the precision of the net"""
    values = []
    class Top(Module):
        a = Input(Number(length=5, signed=True, precision=2))

        def simulate(self) -> TSimEvent:
            for value in (1, 1.0, 1.25, -2, -0.25, Number.NetValue(13, 3), Number.NetValue(-13, 3)):
                self.a <<= value
                yield 10
                values.append((self.a.sim_value.value, self.a.sim_value.precision))

    test.simulation(Top, inspect.currentframe().f_code.co_name)
    # The last two are +/-1.625: the bits that don't fit are cut off, just as they are in hardware
    assert values == [(4, 2), (4, 2), (5, 2), (-8, 2), (-1, 2), (6, 2), (-7, 2)]

def test_type_cache():
    """
    A type must have the requested length and signedness, no matter what other types were created before with the same range
    """
    args = (
        dict(length=3, signed=False),
        dict(length=9, signed=False, max_val=7),
        dict(length=9, signed=True, min_val=0, max_val=7),
        dict(min_val=0, max_val=0),
        dict(length=8, signed=False, max_val=0),
        dict(min_val=0, max_val=0, precision=2),
        dict(length=2, signed=False, precision=2),
        dict(length=4, signed=True),
        dict(length=6, signed=True, min_val=-8, max_val=7),
    )
    expected = ((3, False), (9, False), (9, True), (1, False), (8, False), (3, False), (2, False), (4, True), (6, True))
    saved_instances = Number.instances
    try:
        for order in (range(len(args)), reversed(range(len(args)))):
            Number.instances = {}
            for idx in order:
                net_type = Number(**args[idx])
                assert (net_type.length, net_type.signed) == expected[idx], args[idx]
                assert net_type.get_num_bits() == net_type.length
                assert Number(**args[idx]) is net_type
            assert len(Number.instances) == len(args)
            assert len(set(t.__name__ for t in Number.instances.values())) == len(args)
            # Different ways of specifying the same type
            assert Number(min_val=0, max_val=7) is Unsigned(3)
            assert Number(min_val=-8, max_val=7) is Signed(4)
            assert Number(length=3, signed=False, min_val=0, max_val=7) is Unsigned(3)
            assert Unsigned(3).__name__ == "Unsigned(3)"
    finally:
        Number.instances = saved_instances

def test_too_much_precision():
    """
    All bits can be fractional, except for the sign bit. Anything more than that isn't supported
    """
    for length, signed, precision in ((4, False, 4), (1, False, 1), (4, True, 3), (1, True, 0)):
        net_type = Number(length=length, signed=signed, precision=precision)
        assert (net_type.length, net_type.signed, net_type.precision) == (length, signed, precision)
    for length, signed, precision in ((2, False, 4), (1, False, 2), (2, True, 4), (4, True, 4), (1, True, 1)):
        with pytest.raises(SyntaxErrorException) as exc_info:
            Number(length=length, signed=signed, precision=precision)
        message = " ".join(str(exc_info.value).split())
        assert "can't have more fractional bits than their length" in message
        assert f"length is {length}, precision is {precision}" in message

@pytest.mark.parametrize("key, shift, width", [
    (slice(3, 1, -1), 1, 3),
    (slice(1, 3, -1), 1, 3),
    (slice(3, 3, -1), 3, 1),
    (slice(None, None, -1), 0, 4),
])
def test_negative_slice_step(key, shift, width):
    """A step of -1 includes both endpoints in either order and preserves bit order."""
    class Top(Module):
        in_a = Input(Unsigned(4))
        out_a = Output()

        def body(self):
            self.out_a <<= self.in_a[key]

        def simulate(self):
            for value in range(16):
                self.in_a <<= value
                yield 1
                expected = (value >> shift) & ((1 << width) - 1)
                assert self.in_a[key] == expected
                assert self.out_a.sim_value == expected
            self.checked = True

    with Netlist().elaborate() as netlist:
        top = Top()
    assert top.out_a.get_num_bits() == width
    netlist.simulate(os.devnull)
    assert top.checked

def test_slice_bounds():
    """
    Slices must not reach outside of the bits of a number, neither in hardware nor in testbenches. Index 0 is the lowest integer bit.
    """
    F42 = Number(length=4, signed=False, precision=2)
    SF62 = Number(length=6, signed=True, precision=2)
    F22 = Number(length=2, signed=False, precision=2)
    # Type, good slices, bad slices
    cases = (
        (Unsigned(4), (0, 3, slice(3, 0), slice(0, 4)), (4, slice(4, 0), slice(0, 5), slice(9, 8), -1)),
        (Signed(4), (3, slice(3, 0)), (4, slice(4, 1))),
        (logic, (0, ), (1, slice(1, 0), -1)),
        (F42, (0, 1, slice(1, 0), -1, -2, slice(1, -2), slice(-1, -2), slice(None)), (2, 3, 4, slice(2, 0), slice(3, 0), -3, slice(1, -3))),
        (SF62, (3, slice(3, 0), slice(3, -2)), (4, 5, slice(5, 2), -3)),
        (F22, (-1, -2, slice(-1, -2), slice(None)), (0, 1, slice(0, -2))),
    )

    def make_top(net_type, key):
        class Top(Module):
            in_a = Input(net_type)
            out_a = Output()

            def body(self):
                self.out_a <<= self.in_a[key]

            def simulate(self):
                self.in_a <<= Number.NetValue(net_type.max_sim_val, net_type.precision)
                yield 1
                assert self.out_a.sim_value == self.in_a[key]
                self.checked = True
        with Netlist().elaborate() as netlist:
            top = Top()
        return netlist, top

    class Testbench(Module):
        def body(self):
            self.wires = [Wire(net_type) for net_type, _, _ in cases]
            # Unused wires would be removed
            self.readers = [Wire(net_type) for net_type, _, _ in cases]
            for wire, reader in zip(self.wires, self.readers):
                reader <<= wire

        def simulate(self):
            for wire, (net_type, good, bad) in zip(self.wires, cases):
                wire <<= Number.NetValue(net_type.max_sim_val, net_type.precision)
                yield 1
                for key in good:
                    wire[key]
                for key in bad:
                    with pytest.raises(SyntaxErrorException, match="out of bounds"):
                        wire[key]
            self.checked = True

    for net_type, good, bad in cases:
        for key in good:
            netlist, top = make_top(net_type, key)
            netlist.simulate(os.devnull)
            assert top.checked
        for key in bad:
            with pytest.raises(SyntaxErrorException, match="out of bounds"):
                make_top(net_type, key)
    with Netlist().elaborate() as netlist:
        testbench = Testbench()
    netlist.simulate(os.devnull)
    assert testbench.checked

@pytest.mark.parametrize("net_type, keys, message", [
    (Unsigned(4), (slice(3, 1), ), "Not all bits"),
    (Unsigned(4), (slice(2, 0), ), "Not all bits"),
    (Unsigned(4), (3, slice(1, 0)), "Not all bits"),
    (Unsigned(4), (slice(3, 1), slice(1, 0)), "multiple sources"),
    (Unsigned(4), (slice(4, 0), ), "out of bounds"),
    (Unsigned(4), (slice(3, 0), -1), "out of bounds"),
    # Fractional bits must be assigned as well
    (Number(length=4, signed=False, precision=2), (slice(1, 0), ), "Not all bits"),
    (Number(length=4, signed=False, precision=2), (slice(1, -1), ), "Not all bits"),
    (Number(length=4, signed=False, precision=2), (slice(1, -1), slice(-1, -2)), "multiple sources"),
    # The position of the bits in Verilog is not a valid index
    (Number(length=4, signed=False, precision=2), (slice(3, 0), ), "out of bounds"),
    (Number(length=4, signed=False, precision=2), (slice(1, 0), slice(-1, -3)), "out of bounds"),
])
@pytest.mark.parametrize("mode", ["rtl", "sim"])
def test_bad_slice_assignments(net_type, keys, message, mode):
    """All bits of a number must be assigned exactly once. If not, that's an error in both simulation and RTL generation"""
    class Top(Module):
        in_a = Input(logic)
        out_a = Output(net_type)

        def body(self):
            self.w = Wire(net_type)
            for key in keys:
                self.w[key] <<= self.in_a
            self.out_a <<= self.w

        def simulate(self):
            self.in_a <<= 1
            yield 1

    with pytest.raises(SyntaxErrorException, match=message):
        with Netlist().elaborate() as netlist:
            Top()
        if mode == "rtl":
            netlist.generate(SystemVerilog(StrStream()))
        else:
            netlist.simulate(os.devnull)

@pytest.mark.parametrize("net_type, keys, width, error", [
    (Unsigned(4), (slice(3, 2), slice(1, 0)), 2, None),
    (Unsigned(4), (slice(2, 3, -1), slice(1, 0, -1)), 2, None),
    (Unsigned(4), (slice(2, 3, -1), slice(1, 0, -1)), 3, "3-bit value to a 2-bit slice"),
    (Unsigned(4), (slice(3, 2), slice(1, 0)), 1, None), # Narrower values are extended
    (Unsigned(4), (slice(3, 2), slice(1, 0)), 3, "3-bit value to a 2-bit slice"),
    (Unsigned(4), (3, slice(2, 0)), 3, "3-bit value to a 1-bit slice"),
    # Slices that cover everything
    (Unsigned(4), (slice(3, 0), ), 4, None),
    (Unsigned(4), (slice(3, 0), ), 5, "5-bit value to a 4-bit slice"),
    (Unsigned(4), (slice(None), ), 5, "5-bit value to a 4-bit slice"),
    (Number(length=4, signed=False, precision=2), (slice(1, 0), slice(-1, -2)), 2, None),
    (Number(length=4, signed=False, precision=2), (slice(1, 0), slice(-1, -2)), 3, "3-bit value to a 2-bit slice"),
    (Number(length=4, signed=False, precision=2), (slice(None), ), 5, "5-bit value to a 4-bit slice"),
])
@pytest.mark.parametrize("mode", ["rtl", "sim"])
def test_slice_assignment_width(net_type, keys, width, error, mode):
    """Values must fit into the slice they're assigned to, in both simulation and RTL generation"""
    class Top(Module):
        in_a = Input(Unsigned(width))
        out_a = Output(net_type)

        def body(self):
            self.w = Wire(net_type)
            for key in keys:
                self.w[key] <<= self.in_a
            self.out_a <<= self.w

        def simulate(self):
            self.in_a <<= 1
            yield 1

    def run():
        with Netlist().elaborate() as netlist:
            Top()
        if mode == "rtl":
            netlist.generate(SystemVerilog(StrStream()))
        else:
            netlist.simulate(os.devnull)

    if error is None:
        run()
    else:
        with pytest.raises(SyntaxErrorException) as ex:
            run()
        assert error in " ".join(str(ex.value).split())

@pytest.mark.parametrize("key", [slice(None, 0), slice(1, None)])
def test_fractional_open_slice(key):
    """It's not clear if the missing end includes the fractional bits or not"""
    class Top(Module):
        in_a = Input(Number(length=4, signed=False, precision=2))
        out_a = Output()

        def body(self):
            self.out_a <<= self.in_a[key]

    with pytest.raises(SyntaxErrorException, match="either both ends"):
        with Netlist().elaborate():
            Top()

@pytest.mark.parametrize("key", [2, -1, slice(1, -1)])
def test_bad_slice_of_slice_assignment(key):
    class Top(Module):
        in_a = Input(Unsigned(4))
        out_a = Output(Unsigned(4))

        def body(self):
            self.w = Wire(Unsigned(4))
            self.w[3:2][key] <<= self.in_a[0]
            self.out_a <<= self.w

    with pytest.raises(SyntaxErrorException, match="Slice of slices is out of bounds"):
        with Netlist().elaborate():
            Top()

def value_and_precision(sim_value):
    """The value of nets without fractional bits is a plain integer, NetValue is only used if there are some"""
    if type(sim_value) is int:
        return sim_value, 0
    assert sim_value.precision != 0
    return sim_value.value, sim_value.precision

def test_sim_values_are_integers():
    """
    The value of a net without fractional bits must be a plain integer or None for X, no matter where it came from
    """
    class Color(Enum):
        red = 0
        green = 2

    class Pair(Struct):
        a = Unsigned(3)
        b = Signed(4)

    class Top(Module):
        a = Input(Unsigned(4))
        s = Input(Signed(4))
        f = Input(Number(length=5, signed=True, precision=2))
        color = Input(EnumNet(Color))

        def body(self):
            a, s, f = self.a, self.s, self.f
            self.pair = Wire(Pair)
            self.pair.a <<= a[2:0]
            self.pair.b <<= s
            self.pair_bits = Wire(Unsigned(7))
            self.pair_bits <<= explicit_adapt(self.pair, Unsigned(7))
            # The expression and the expected value for a=5, s=-3, f=2.25 and color=green
            self.outs = tuple((wire_of(expression), expected) for expression, expected in (
                (a + 1, 6), (a - s, 8), (a * s, -15), (a << 1, 10), (s >> 1, -2), (a & 4, 4), (a | s, -3), (a ^ 1, 4),
                (-a, -5), (~a, 10), (~s, 2), (abs(s), 3),
                (a < s, 0), (a <= 5, 1), (a == 5, 1), (a != 5, 0), (a > s, 1), (s >= a, 0),
                (f > 2, 1), (f == a, 0), (f[2:0], 2), (f[-1:-2], 1),
                (self.color == Color.green, 1), (self.color != Color.green, 0),
                (a[2], 1), (s[3:1], 6), (concat(a, s), 0x5d), (Select(a[0], s, a), 5), (Reg(a, clock_port=self.f[-2]), None),
                (Unsigned(2)(a), 1), (Signed(3)(a), -3), (self.pair.b, -3), (self.pair_bits, 0x6d),
            ))

        def simulate(self):
            self.a <<= 5
            self.s <<= -3
            self.f <<= 2.25
            self.color <<= Color.green
            yield 10
            for idx, (out, expected) in enumerate(self.outs):
                value = out.sim_value
                assert type(value) is (int if expected is not None else type(None)) and value == expected, f"{idx}: {value!r} {expected}"
            assert value_and_precision(self.f.sim_value) == (9, 2)
            # What can be assigned to these nets
            for value in (True, 5.0, Number.NetValue(5), Number.NetValue(20, 2), Number.NetValue(None), Color.green, self.color, self.f, self.s[1], self.a + self.s, None):
                self.a <<= value
                yield 10
                assert self.a.sim_value is None or type(self.a.sim_value) is int, f"{value!r}"
                results.append(self.a.sim_value)

    def wire_of(expression):
        wire = Wire()
        wire <<= expression
        return wire

    results = []
    with Netlist().elaborate() as netlist:
        Top()
    netlist.simulate(os.devnull)
    assert results == [1, 5, 5, 5, None, 2, 2, 2, 0, 2, None]

def test_sim_port_operators():
    """
    Operators on ports in a testbench: plain integers don't know about X, fractions and enums, but these must still work
    """
    class Color(Enum):
        red = 0
        green = 2

    class Top(Module):
        a = Input(Unsigned(4))
        s = Input(Signed(4))
        x = Input(Unsigned(4))
        f = Input(Number(length=5, signed=True, precision=2))
        color = Input(EnumNet(Color))

        def simulate(self):
            a, s, x, f = self.a, self.s, self.x, self.f
            a <<= 5
            s <<= -3
            f <<= 2.25
            self.color <<= Color.green
            yield 10
            assert (a + s, a - s, a * s, a << 1, a >> 1, a & 4, a | 2, a ^ 1) == (2, 8, -15, 10, 2, 4, 7, 4)
            assert (1 + a, 7 - a, 2 * a, 1 << a, 64 >> a) == (6, 2, 10, 32, 2)
            assert (a < 6, a <= 4, a == 5, a != 5, a > s, a >= 6, a == s) == (True, False, True, False, True, False, False)
            # Fractions
            assert (a + f, f + a, a - f, a * f, a & 1.5) == (7.25, 7.25, 2.75, 11.25, 1.0)
            assert (a > f, a < f, a == 5.0, a == 5.25, a != 5.25) == (True, False, True, False, True)
            # Enums
            assert a + self.color == 7 and a > self.color and not a == self.color
            # Neither equal nor different, if one of them is X
            assert not (a == x) and not (a != x) and not (a < x) and not (a >= x) and not (x == a)
            for result in (a + x, a - x, a & x, a ^ x):
                assert result.value is None
                x <<= result
            yield 10
            assert x.sim_value is None
            for shift in (lambda: a << s, lambda: a >> s, lambda: a << -1, lambda: a >> -1):
                with pytest.raises(SimulationException, match="negative"):
                    shift()
            self.checked = True

    with Netlist().elaborate() as netlist:
        top = Top()
    netlist.simulate(os.devnull)
    assert top.checked

def test_sim_int_assignment():
    """
    Assigning integers in a testbench must give the right values, and must not create new types
    """
    values = (0, 1, 1000, 1001, 65535, -1, -1000, -32768, True, False)

    class Top(Module):
        in_a = Input(Signed(17))
        in_f = Input(Number(length=20, signed=True, precision=3))
        out_a = Output(Signed(17))
        out_f = Output(Number(length=20, signed=True, precision=3))

        def body(self):
            self.out_a <<= self.in_a
            self.out_f <<= self.in_f

        def simulate(self):
            type_cnt = len(Number.instances)
            for value in values:
                self.in_a <<= value
                self.in_f <<= value
                yield 1
                assert type(self.out_a.sim_value) is int and self.out_a.sim_value == value
                assert (self.out_f.sim_value.value, self.out_f.sim_value.precision) == (value * 8, 3)
            # These must be refused right at the assignment: that's the line with the mistake
            for value in (65536, -65537, Number.NetValue(65536), Number.NetValue(65536 * 4, 2)):
                with pytest.raises(SyntaxErrorException, match="Can't generate adaptor"):
                    self.in_a <<= value
            assert len(Number.instances) == type_cnt
            self.checked = True

    with Netlist().elaborate() as netlist:
        top = Top()
    netlist.simulate(os.devnull)
    assert top.checked

def test_sim_cast():
    """Casts in simulation must return what the same cast does in hardware, whether the value is a number or a net"""
    S4 = Signed(4)
    U4 = Unsigned(4)
    F42 = Number(length=4, signed=False, precision=2)
    SF42 = Number(length=4, signed=True, precision=2)
    source_types = (Number(length=7, signed=True), Number(length=7, signed=True, precision=3))
    target_types = (S4, U4, F42, SF42)
    checked = []
    class Top(Module):
        def body(self):
            self.sources = tuple(Wire(t) for t in source_types)
            self.targets = tuple(tuple(Wire(t) for t in target_types) for _ in source_types)
            for source, targets in zip(self.sources, self.targets):
                for target, target_type in zip(targets, target_types):
                    target <<= target_type(source)

        def simulate(self) -> TSimEvent:
            for source, targets in zip(self.sources, self.targets):
                source_type = source.get_net_type()
                for bits in range(source_type.min_sim_val, source_type.max_sim_val + 1):
                    value = Number.NetValue(bits, source_type.precision)
                    source <<= value
                    yield 10
                    for target, target_type in zip(targets, target_types):
                        result = target_type(value)
                        assert value_and_precision(result) == value_and_precision(target.sim_value), f"{target_type.__name__}({value})"
                        checked.append(value)
            # Native Python numbers
            assert S4(9) == -7
            assert S4(25) == -7
            assert S4(-9) == 7
            assert U4(20) == 4
            assert U4(-1) == 15
            assert F42(1.5) == 1.5
            assert F42(5.5) == 1.5
            assert SF42(2.25) == -1.75
            assert S4(None) is None

    test.simulation(Top, inspect.currentframe().f_code.co_name)
    assert len(checked) == 2 * 4 * 128

def test_sim_invert():
    """
    Inverting a net in a testbench must give the same result as inverting it in hardware
    """
    net_types = (
        logic, Unsigned(4), Signed(4), Signed(1), Number(min_val=0, max_val=9), Number(min_val=-5, max_val=2),
        Number(length=4, signed=False, precision=2), Number(length=4, signed=True, precision=2),
    )
    checked = []

    class Top(Module):
        def body(self):
            self.ins = [Wire(t) for t in net_types]
            self.outs = [Wire() for _ in net_types]
            for i, o in zip(self.ins, self.outs):
                o <<= ~i

        def simulate(self):
            for net_type, i, o in zip(net_types, self.ins, self.outs):
                for value in range(net_type.min_sim_val, net_type.max_sim_val + 1):
                    i <<= Number.NetValue(value, net_type.precision)
                    yield 1
                    inverted = ~i
                    expected = -value - 1 if net_type.signed else (1 << net_type.length) - 1 - value
                    assert value_and_precision(inverted) == (expected, net_type.precision), f"{net_type} {value}"
                    assert value_and_precision(o.sim_value) == (expected, net_type.precision), f"{net_type} {value}"
                    # The result can be assigned to a net of the same type, if that uses the full range
                    if net_type.min_val <= int(inverted) <= net_type.max_val:
                        i <<= inverted
                        yield 1
                        assert value_and_precision(i.sim_value) == value_and_precision(inverted)
                i <<= None
                yield 1
                assert ~i is None and o.sim_value is None
                checked.append(net_type)

    with Netlist().elaborate() as netlist:
        Top()
    netlist.simulate(os.devnull)
    assert len(checked) == len(net_types)

def test_inverting_gates_match_operators():
    """
    'nand_gate(a, b)' is the same as '~(a & b)' and 'nor_gate(a, b)' the same as '~(a | b)': both the type and the value
    """
    from math import prod
    from silicon.gates import and_gate, or_gate
    types = (
        Unsigned(1), Unsigned(3), Unsigned(4), Signed(3), Signed(4), Number(min_val=2, max_val=5), Number(min_val=7, max_val=7),
        Number(min_val=-5, max_val=2), Number(min_val=-5, max_val=-5), Number(min_val=-3, max_val=-1)
    )
    combinations = tuple(itertools.product(types, repeat=2)) + ((Unsigned(4), Signed(3), Unsigned(3)), (Unsigned(4), Unsigned(1), Unsigned(3)))

    class Top(Module):
        def body(self):
            self.ins = [[Wire(t) for t in types] for types in combinations]
            self.gates = [[Wire(), Wire()] for _ in combinations]
            self.operators = [[Wire(), Wire()] for _ in combinations]
            for ins, (nand_out, nor_out), (not_and_out, not_or_out) in zip(self.ins, self.gates, self.operators):
                nand_out <<= nand_gate(*ins)
                nor_out <<= nor_gate(*ins)
                not_and_out <<= ~and_gate(*ins)
                not_or_out <<= ~or_gate(*ins)

        def simulate(self):
            for types, ins, gates, operators in zip(combinations, self.ins, self.gates, self.operators):
                for gate, operator in zip(gates, operators):
                    assert gate.get_net_type() is operator.get_net_type(), f"{types}"
                for values in itertools.product(*(range(t.min_val, t.max_val + 1) for t in types)):
                    for wire, value in zip(ins, values):
                        wire <<= value
                    yield 1
                    assert [gate.sim_value for gate in gates] == [operator.sim_value for operator in operators], f"{types} {values}"
                    checked.append(values)

    checked = []
    with Netlist().elaborate() as netlist:
        Top()
    netlist.simulate(False)
    assert len(checked) == sum(prod(t.max_val - t.min_val + 1 for t in types) for types in combinations)

def test_nand_with_constant():
    class top(Module):
        a = Input(Unsigned(8))
        o = Output()
        def body(self):
            self.o <<= nand_gate(self.a, 7)
        def simulate(self):
            for value, expected in ((0, 7), (5, 2), (255, 0)):
                self.a <<= value
                yield 1
                results.append((self.o.sim_value, expected))

    results = []
    with Netlist().elaborate() as netlist:
        dut = top()
    assert (dut.o.get_net_type().min_val, dut.o.get_net_type().max_val) == (0, 7)
    netlist.simulate(False)
    assert len(results) == 3 and all(value == expected for value, expected in results)

def test_bitwise_gates_with_unknown_inputs():
    """
    ORs and ANDs with some inputs being X. The result must never be known if it depends on the X input. For ORs, it must
    be known if it doesn't. NORs and NANDs must be the inverse of these, and X when they are.
    """
    U1, U2, U3, S2, S3 = Unsigned(1), Unsigned(2), Unsigned(3), Signed(2), Signed(3)
    F02 = Number(length=2, signed=False, precision=2)
    F12 = Number(length=3, signed=False, precision=2)
    F22 = Number(length=4, signed=False, precision=2)
    SF12 = Number(length=3, signed=True, precision=2)
    SF22 = Number(length=4, signed=True, precision=2)
    combinations = (
        (U2, U2), (U1, U3), (U3, U1), (S2, S3), (S3, S2), (U2, S3), (S2, U3), (U3, S3), (F02, F12), (F12, F22), (F12, SF22), (SF12, SF22), (SF12, F22),
        (U2, U2, U2), (U1, U2, U3), (S2, U2, S3),
    )

    def all_values(net_type):
        return [Number.NetValue(v, net_type.precision) for v in range(net_type.min_sim_val, net_type.max_sim_val + 1)]

    class Top(Module):
        def body(self):
            self.ins = [[Wire(t) for t in types] for types in combinations]
            self.ors = [Wire() for _ in combinations]
            self.ands = [Wire() for _ in combinations]
            self.nors = [Wire() for _ in combinations]
            self.nands = [Wire() for _ in combinations]
            for ins, or_out, and_out, nor_out, nand_out in zip(self.ins, self.ors, self.ands, self.nors, self.nands):
                or_out <<= or_gate(*ins)
                and_out <<= and_gate(*ins)
                nor_out <<= nor_gate(*ins)
                nand_out <<= nand_gate(*ins)

        def simulate(self):
            def get_value(out):
                return None if out.sim_value is None else value_and_precision(out.sim_value)

            for types, ins, or_out, and_out, nor_out, nand_out in zip(combinations, self.ins, self.ors, self.ands, self.nors, self.nands):
                results = {}
                choices = [range(-1, len(all_values(t))) for t in types] # -1 stands for X
                for choice in itertools.product(*choices):
                    for t, wire, idx in zip(types, ins, choice):
                        wire <<= None if idx < 0 else all_values(t)[idx]
                    yield 1
                    results[choice] = (get_value(or_out), get_value(and_out))
                    for out, inverted_out in ((or_out, nor_out), (and_out, nand_out)):
                        value, inverted = get_value(out), get_value(inverted_out)
                        if value is None:
                            assert inverted is None, f"{types} {choice}"
                        else:
                            max_sim_val = inverted_out.get_net_type().max_sim_val
                            # For signed types ~x is -x-1, for unsigned ones, it's max-x
                            expected = -value[0] - 1 if inverted_out.signed else max_sim_val - value[0]
                            assert inverted == (expected, value[1]), f"{types} {choice}"
                for choice, (or_result, and_result) in results.items():
                    completions = [results[c] for c in itertools.product(*(
                        range(len(all_values(t))) if idx < 0 else (idx,) for t, idx in zip(types, choice)
                    ))]
                    possible_ors = {c[0] for c in completions}
                    possible_ands = {c[1] for c in completions}
                    assert None not in possible_ors | possible_ands
                    where = f"{types} {choice}"
                    assert or_result == (possible_ors.pop() if len(possible_ors) == 1 else None), where
                    assert and_result is None or possible_ands == {and_result}, where
                    if any(idx >= 0 and all_values(t)[idx] == 0 for t, idx in zip(types, choice)):
                        assert and_result is not None, where
                self.checked += 1

    # The gates of the library: this file has its own, logic-only ones
    from silicon.gates import or_gate, and_gate, nor_gate, nand_gate
    Top.checked = 0
    with Netlist().elaborate() as netlist:
        top = Top()
    netlist.simulate(os.devnull)
    assert top.checked == len(combinations)


def test_sim_value_fract():
    def test_result(expected_value, operation, *args):
        result = getattr(type(args[0]), operation)(*args)
        diag_line = f"{operation}("
        if len(args) > 0: diag_line += f"{args[0]}"
        for a in args[1:]: diag_line += f", {a}"
        diag_line += f") = {result} ?= {expected_value}"
        print(diag_line)
        if isinstance(expected_value, Number.NetValue):
            assert(result.value == expected_value.value)
            assert(result.precision == expected_value.precision)
        else:
            assert(result == expected_value)
    def n(value, precision = 0):
        ret_val = Number.NetValue(value, precision)
        return ret_val

    test_result(n(4,2), "__add__", n(1, 2), n(3,2))
    test_result(n(8,3), "__add__", n(1, 2), n(6,3))
    test_result(n(8,3), "__add__", n(2, 3), n(3,2))
    test_result(n(-2,2), "__sub__", n(1, 2), n(3,2))
    test_result(n(-4,3), "__sub__", n(1, 2), n(6,3))
    test_result(n(-4,3), "__sub__", n(2, 3), n(3,2))
    test_result(n(13*27, 4+8), "__mul__", n(13, 4), n(27,8))
    test_result(n(27>>4,3), "__rshift__", n(27, 3), 4)
    test_result(n(-27>>4,3), "__rshift__", n(-27, 3), 4)
    test_result(n(27<<4,3), "__lshift__", n(27, 3), 4)
    test_result(n(-27<<4,3), "__lshift__", n(-27, 3), 4)
    test_result(n(1,2), "__and__", n(1, 2), n(3,2))
    test_result(n(2,3), "__and__", n(1, 2), n(3,3))
    test_result(n(2,2), "__xor__", n(1, 2), n(3,2))
    test_result(n(1,3), "__xor__", n(1, 2), n(3,3))
    test_result(n(3,2), "__or__", n(1, 2), n(3,2))
    test_result(n(3,3), "__or__", n(1, 2), n(3,3))
    test_result(n(-27,2), "__neg__", n(27, 2))

    test_result(n(4,2), "__radd__", n(1, 2), n(3,2))
    test_result(n(8,3), "__radd__", n(1, 2), n(6,3))
    test_result(n(8,3), "__radd__", n(2, 3), n(3,2))
    test_result(n(2,2), "__rsub__", n(1, 2), n(3,2))
    test_result(n(4,3), "__rsub__", n(1, 2), n(6,3))
    test_result(n(4,3), "__rsub__", n(2, 3), n(3,2))
    test_result(n(13*27, 4+8), "__rmul__", n(13, 4), n(27,8))
    test_result(n(27>>4,3), "__rrshift__", n(4), n(27, 3))
    test_result(n(-27>>4,3), "__rrshift__", n(4), n(-27, 3))
    test_result(n(27<<4,3), "__rlshift__", n(4), n(27, 3))
    test_result(n(-27<<4,3), "__rlshift__", n(4), n(-27, 3))
    test_result(n(1,2), "__rand__", n(1, 2), n(3,2))
    test_result(n(2,3), "__rand__", n(1, 2), n(3,3))
    test_result(n(2,2), "__rxor__", n(1, 2), n(3,2))
    test_result(n(1,3), "__rxor__", n(1, 2), n(3,3))
    test_result(n(3,2), "__ror__", n(1, 2), n(3,2))
    test_result(n(3,3), "__ror__", n(1, 2), n(3,3))


    test_result(n(1), "lt", n(1, 2), n(3,2))
    test_result(n(1), "lt", n(1, 2), n(3,3))
    test_result(n(0), "lt", n(1, 2), n(3,4))
    test_result(n(0), "gt", n(1, 2), n(3,2))
    test_result(n(0), "gt", n(1, 2), n(3,3))
    test_result(n(1), "gt", n(1, 2), n(3,4))
    test_result(n(1), "le", n(1, 2), n(3,2))
    test_result(n(1), "le", n(1, 2), n(3,3))
    test_result(n(0), "le", n(1, 2), n(3,4))
    test_result(n(1), "le", n(2, 3), n(2,3))
    test_result(n(1), "le", n(1, 2), n(2,3))
    test_result(n(0), "ge", n(1, 2), n(3,2))
    test_result(n(0), "ge", n(1, 2), n(3,3))
    test_result(n(1), "ge", n(1, 2), n(3,4))
    test_result(n(1), "ge", n(2, 3), n(2,3))
    test_result(n(1), "ge", n(1, 2), n(2,3))
    test_result(n(0), "eq", n(1, 2), n(3,2))
    test_result(n(0), "eq", n(1, 2), n(3,3))
    test_result(n(1), "eq", n(2, 3), n(2,3))
    test_result(n(1), "eq", n(1, 2), n(2,3))
    test_result(n(1), "ne", n(1, 2), n(3,2))
    test_result(n(1), "ne", n(1, 2), n(3,3))
    test_result(n(0), "ne", n(2, 3), n(2,3))
    test_result(n(0), "ne", n(1, 2), n(2,3))

    test_result(True, "__lt__", n(1, 2), n(3,2))
    test_result(True, "__lt__", n(1, 2), n(3,3))
    test_result(False, "__lt__", n(1, 2), n(3,4))
    test_result(False, "__gt__", n(1, 2), n(3,2))
    test_result(False, "__gt__", n(1, 2), n(3,3))
    test_result(True, "__gt__", n(1, 2), n(3,4))
    test_result(True, "__le__", n(1, 2), n(3,2))
    test_result(True, "__le__", n(1, 2), n(3,3))
    test_result(False, "__le__", n(1, 2), n(3,4))
    test_result(True, "__le__", n(2, 3), n(2,3))
    test_result(True, "__le__", n(1, 2), n(2,3))
    test_result(False, "__ge__", n(1, 2), n(3,2))
    test_result(False, "__ge__", n(1, 2), n(3,3))
    test_result(True, "__ge__", n(1, 2), n(3,4))
    test_result(True, "__ge__", n(2, 3), n(2,3))
    test_result(True, "__ge__", n(1, 2), n(2,3))
    test_result(False, "__eq__", n(1, 2), n(3,2))
    test_result(False, "__eq__", n(1, 2), n(3,3))
    test_result(True, "__eq__", n(2, 3), n(2,3))
    test_result(True, "__eq__", n(1, 2), n(2,3))
    test_result(True, "__ne__", n(1, 2), n(3,2))
    test_result(True, "__ne__", n(1, 2), n(3,3))
    test_result(False, "__ne__", n(2, 3), n(2,3))
    test_result(False, "__ne__", n(1, 2), n(2,3))

def test_sim_value_int():
    def test_result(result, expected_value, expected_precision = 0):
        if isinstance(expected_value, Number.NetValue):
            expected_precision = expected_value.precision
            expected_value = expected_value.value
        assert(result.value == expected_value)
        assert(result.precision == expected_precision)
    def n(value, precision = 0):
        return Number.NetValue(value, precision)

    test_result(n(1)+n(2), n(3))
    test_result(n(1)+2, n(3))
    test_result(1+n(2), n(3))

    test_result(n(1)-n(2), n(-1))
    test_result(n(52)-n(2), n(50))
    test_result(n(1)-2, n(-1))
    test_result(1-n(2), n(-1))

    test_result(n(6)*n(9), n(54))
    test_result(n(6)*7, n(42))
    test_result(5*n(-3), n(-15))

    test_result(n(6)|n(9), n(6|9))
    test_result(6|n(9), n(6|9))
    test_result(n(6)|9, n(6|9))

    test_result(n(6)&n(5), n(6&5))
    test_result(6&n(5), n(6&5))
    test_result(n(6)&5, n(6&5))

    test_result(n(2) << n(5), n(64))
    test_result(2 << n(5), n(64))
    test_result(n(2) << 5, n(64))
    test_result(n(-2) << n(5), n(-64))

    test_result(n(16) >> n(2), n(4))
    test_result(16 >> n(2), n(4))
    test_result(n(17) >> 2, n(4))
    test_result(n(-16) >> 2, n(-4))

    # This is weird. We have to follow Pythons rules here because we don't (and can't always) know the length of the number
    #test_result(~n(1), n(-2))
    #test_result(-n(1), n(-1))
    test_result(abs(n(3)), n(3))
    test_result(abs(n(-3)), n(3))

    assert (n(3) < n(2)) == False
    assert (3 < n(2)) == False
    assert (n(3) < 2) == False
    assert (n(2) < n(3)) == True
    assert (2 < n(3)) == True
    assert (n(2) < 3) == True
    assert (n(3) <= n(2)) == False
    assert (3 <= n(2)) == False
    assert (n(3) <= 2) == False
    assert (n(2) <= n(3)) == True
    assert (2 <= n(3)) == True
    assert (n(2) <= 3) == True
    assert (n(3) == n(2)) == False
    assert (3 == n(2)) == False
    assert (n(2) == 3) == False
    assert (n(3) != n(2)) == True
    assert (3 != n(2)) == True
    assert (n(2) != 3) == True
    assert (n(3) > n(2)) == True
    assert (3 > n(2)) == True
    assert (n(3) > 2) == True
    assert (n(2) > n(3)) == False
    assert (2 > n(3)) == False
    assert (n(2) > 3) == False
    assert (n(3) >= n(2)) == True
    assert (3 >= n(2)) == True
    assert (n(3) >= 2) == True
    assert (n(2) >= n(3)) == False
    assert (2 >= n(3)) == False
    assert (n(2) >= 3) == False
    assert (n(2) < n(2)) == False
    assert (n(2) <= n(2)) == True
    assert (n(2) == n(2)) == True
    assert (n(2) != n(2)) == False
    assert (n(2) > n(2)) == False
    assert (n(2) >= n(2)) == True


    test_result(Number.NetValue.lt(n(3), n(2)), n(False))
    test_result(Number.NetValue.lt(3, n(2)), n(False))
    test_result(Number.NetValue.lt(n(3), 2), n(False))
    test_result(Number.NetValue.lt(n(2), n(3)), n(True))
    test_result(Number.NetValue.lt(2, n(3)), n(True))
    test_result(Number.NetValue.lt(n(2), 3), n(True))
    test_result(Number.NetValue.le(n(3), n(2)), n(False))
    test_result(Number.NetValue.le(3, n(2)), n(False))
    test_result(Number.NetValue.le(n(3), 2), n(False))
    test_result(Number.NetValue.le(n(2), n(3)), n(True))
    test_result(Number.NetValue.le(2, n(3)), n(True))
    test_result(Number.NetValue.le(n(2), 3), n(True))
    test_result(Number.NetValue.eq(n(3), n(2)), n(False))
    test_result(Number.NetValue.eq(3, n(2)), n(False))
    test_result(Number.NetValue.eq(n(2), 3), n(False))
    test_result(Number.NetValue.ne(n(3), n(2)), n(True))
    test_result(Number.NetValue.ne(3, n(2)), n(True))
    test_result(Number.NetValue.ne(n(2), 3), n(True))
    test_result(Number.NetValue.gt(n(3), n(2)), n(True))
    test_result(Number.NetValue.gt(3, n(2)), n(True))
    test_result(Number.NetValue.gt(n(3), 2), n(True))
    test_result(Number.NetValue.gt(n(2), n(3)), n(False))
    test_result(Number.NetValue.gt(2, n(3)), n(False))
    test_result(Number.NetValue.gt(n(2), 3), n(False))
    test_result(Number.NetValue.ge(n(3), n(2)), n(True))
    test_result(Number.NetValue.ge(3, n(2)), n(True))
    test_result(Number.NetValue.ge(n(3), 2), n(True))
    test_result(Number.NetValue.ge(n(2), n(3)), n(False))
    test_result(Number.NetValue.ge(2, n(3)), n(False))
    test_result(Number.NetValue.ge(n(2), 3), n(False))
    test_result(Number.NetValue.lt(n(2), n(2)), n(False))
    test_result(Number.NetValue.le(n(2), n(2)), n(True))
    test_result(Number.NetValue.eq(n(2), n(2)), n(True))
    test_result(Number.NetValue.ne(n(2), n(2)), n(False))
    test_result(Number.NetValue.gt(n(2), n(2)), n(False))
    test_result(Number.NetValue.ge(n(2), n(2)), n(True))

def test_float_convert():
    p, v = Number.NetValue._precision_and_value(1.0)
    assert p == 0 and v == 1
    p, v = Number.NetValue._precision_and_value(0.5)
    assert p == 1 and v == 1
    p, v = Number.NetValue._precision_and_value(0.125)
    assert p == 3 and v == 1
    p, v = Number.NetValue._precision_and_value(0.625)
    assert p == 3 and v == 5
    p, v = Number.NetValue._precision_and_value(4.0)
    assert p == 0 and v == 4
    p, v = Number.NetValue._precision_and_value(4.5)
    assert p == 1 and v == 9
    p, v = Number.NetValue._precision_and_value(-1.0)
    assert p == 0 and v == -1
    p, v = Number.NetValue._precision_and_value(-0.5)
    assert p == 1 and v == -1
    p, v = Number.NetValue._precision_and_value(-0.125)
    assert p == 3 and v == -1
    p, v = Number.NetValue._precision_and_value(-0.625)
    assert p == 3 and v == -5
    p, v = Number.NetValue._precision_and_value(-4.0)
    assert p == 0 and v == -4
    p, v = Number.NetValue._precision_and_value(-4.5)
    assert p == 1 and v == -9
    p, v = Number.NetValue._precision_and_value(0.000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000001)
    assert p == 1089, v == 202402253307
    p, v = Number.NetValue._precision_and_value(0.1)
    assert p == 55

def test_lhs_slice():
    class top(Module):
        in_a = Input(Unsigned(length=5))
        in_b = Input(logic)
        out_b = Output(Unsigned(length=11))

        def body(self):
            c0 = and_gate(self.in_b, self.in_b)
            self.out_b[0] <<= c0
            self.out_b[4] <<= and_gate(self.in_a[3], self.in_a[4])
            self.out_b[3:1] <<= self.in_a[2:0]
            self.out_b[10:5] <<= 0
            pass

    test.rtl_generation(top, inspect.currentframe().f_code.co_name)

@pytest.mark.parametrize("net_type, name", (
    (logic, "logic"),
    (Unsigned(1), "logic"),
    (Unsigned(8), "Unsigned(8)"),
    (Signed(1), "Signed(1)"),
    (Signed(2), "Signed(2)"),
    (Signed(8), "Signed(8)"),
    (Number(min_val=-128, max_val=127), "Signed(8)"),
    (Number(min_val=6, max_val=7), "Number(6...7)"),
    (Number(min_val=0, max_val=0), "Number(0...0)"),
    (Number(min_val=0, max_val=5), "Number(0...5)"),
    (Number(min_val=-128, max_val=-1), "Number(-128...-1)"),
    (Number(min_val=-1, max_val=127), "Number(-1...127)"),
    (Number(length=6, signed=True, precision=3), "Number(-4...3:3)"),
    (Number(length=5, signed=False, precision=2), "Number(0...7:2)"),
    (Number(length=8, signed=True, min_val=0, max_val=5), "Number(0...5)[signed 8 bits]"),
))
def test_type_name(net_type, name: str):
    assert net_type.__name__ == name

def test_type_names_are_unique():
    """
    The name is what identifies the type in the netlist
    """
    net_types = set()
    for min_val in range(-9, 10):
        for max_val in range(min_val, 10):
            for precision in (0, 1, 2):
                net_types.add(Number(min_val=min_val, max_val=max_val, precision=precision))
                for signed in (False, True):
                    if signed or min_val >= 0:
                        net_types.add(Number(min_val=min_val, max_val=max_val, precision=precision, length=8, signed=signed))
    names = [net_type.get_type_name() for net_type in net_types]
    assert len(net_types) > 1000
    assert len(set(names)) == len(names)

@pytest.mark.parametrize("name, args", (
    ("min_val", dict(min_val=-0.5, max_val=3)),
    ("max_val", dict(min_val=0, max_val=3.5)),
    ("max_val", dict(min_val=0, max_val=3.75, precision=2)),
    ("max_val", dict(min_val=0, max_val=float("inf"))),
    ("max_val", dict(min_val=0, max_val=float("nan"))),
    ("max_val", dict(min_val=0, max_val=[])),
    ("max_val", dict(min_val=0, max_val="many")),
    ("length", dict(length=7.5, signed=False)),
    ("precision", dict(length=8, signed=False, precision=1.5)),
), ids=str)
def test_type_needs_integers(name, args):
    with pytest.raises(SyntaxErrorException) as error:
        Number(**args)
    assert f"{name} must be an integer, not {args[name]!r}" in " ".join(str(error.value).split())

def test_type_from_whole_floats():
    """
    The result of a division is a float, even if it's a whole number
    """
    assert Number(min_val=0, max_val=510 / 2) is Unsigned(8)
    assert Unsigned(16 / 2) is Unsigned(8)

_digit = Number(min_val=0, max_val=9)

@pytest.mark.parametrize("function, input_type, expression, result_type, results", (
    (increment, Unsigned(4), lambda a: a, Unsigned(4), {0: 1, 14: 15, 15: 0}),
    (increment, Signed(4), lambda a: a, Signed(4), {-8: -7, -1: 0, 7: -8}),
    (increment, logic, lambda a: a, logic, {0: 1, 1: 0}),
    (increment, _digit, lambda a: a, Unsigned(4), {0: 1, 9: 10}),
    (increment, Number(min_val=-3, max_val=5), lambda a: a, Signed(4), {-3: -2, 5: 6}),
    (increment, Number(length=4, signed=False, precision=2), lambda a: a, Number(length=4, signed=False, precision=2), {1.25: 2.25, 3.25: 0.25}),
    # The range of these is calculated by Silicon
    (increment, Unsigned(8), lambda a: a & 0x55, Unsigned(7), {0x54: 0x55, 0x55: 0x56}),
    (increment, Unsigned(8), lambda a: a + 1, Unsigned(9), {255: 257}),
    (increment, logic, lambda a: Select(a, 3, 5), Unsigned(3), {0: 4, 1: 6}),
    (decrement, Unsigned(4), lambda a: a, Unsigned(4), {15: 14, 1: 0, 0: 15}),
    (decrement, Signed(4), lambda a: a, Signed(4), {7: 6, 0: -1, -8: 7}),
    (decrement, _digit, lambda a: a, Unsigned(4), {9: 8, 0: 15}),
    (decrement, Unsigned(8), lambda a: a | 1, Unsigned(8), {255: 254, 0: 0}),
), ids=str)
def test_increment_decrement(function, input_type, expression, result_type, results):
    sim_results = {}
    class top(Module):
        a = Input(input_type)
        y = Output()
        def body(self):
            self.y <<= function(expression(self.a))
        def simulate(self):
            for value in results:
                self.a <<= value
                yield 1
                sim_results[value] = float(self.y.sim_value)
    with Netlist().elaborate() as netlist:
        inst = top()
    assert inst.y.get_net_type() is result_type
    netlist.simulate(False)
    assert sim_results == results

def test_increment_is_inline():
    class top(Module):
        clk = ClkPort()
        y = Output(Unsigned(4))
        def body(self):
            count = Wire(Unsigned(4))
            count <<= Reg(increment(count))
            self.y <<= count
    with Netlist().elaborate() as netlist:
        top()
    rtl = StrStream()
    netlist.generate(SystemVerilog(rtl))
    assert str(rtl).count("endmodule") == 1
    assert "4'(count + 4'h1)" in str(rtl)

def test_increment_needs_a_number():
    class Pair(Struct):
        first = logic
        second = logic
    class top(Module):
        a = Input(Pair)
        y = Output()
        def body(self):
            self.y <<= increment(self.a)
    with pytest.raises(SyntaxErrorException, match="Only numbers can be used with 'increment', not Pair"):
        with Netlist().elaborate():
            top()

def test_increment_needs_a_decision_at_the_end_of_the_range():
    """
    An incremented digit can be 10, which is not a digit
    """
    class top(Module):
        clk = ClkPort()
        y = Output(_digit)
        def body(self):
            count = Wire(_digit)
            count <<= Reg(increment(count))
            self.y <<= count
    with pytest.raises(SyntaxErrorException, match="Can't generate adaptor"):
        with Netlist().elaborate():
            top()

if __name__ == "__main__":
    #test_sim_value_fract()
    #test_sim_value_int()
    test_mix1()
    #test_binary_ops()
    #test_closure()
    #test_closure1()
    #test_closure2()
    #test_slices()
    #test_assign()
    #test_concatenate()
    #test_slice_new()
    #test_slice_with()
    #test_slice_slice()
    #test_decorator_slice()
    #test_slice_as_return()
    #test_local_slice()
    #test_wire_to_wire_loop()
    #test_partial_assign()
    #test_precedence()
    #test_fractional1()
    #test_fractional2()
    #test_fractional1_sim()
    #test_fractional_const()
    #test_float_convert()
    #test_binary_ops()
    #test_lhs_slice()
    pass

'''
class S(object):
    def __set__(self, instance, value):
        print(f"Set called with {value} on instance {instance}")
    def __get__(self, instance, owner):
        print(f"Get called with {owner} on instance {instance}")
        return 42

class B(object):
    ss = S() # Descriptors need to be set on the *class*, not on the instance
    def __init__(self):
        self.s = S() # This doesn't do anything special

b = B()
b.ss = 32
print(b.ss)


import random

class Die(object):
    def __init__(self, sides=6):
        self.sides = sides

    def __get__(self, instance, owner):
        return int(random.random() * self.sides) + 1


class Game(object):
    d6 = Die()
    d10 = Die(sides=10)
    d20 = Die(sides=20)

print(Game.d6)
print(Game.d6)
print(Game.d6)
'''


def test_length_from_range():
    """
    Numbers have the smallest number of bits that can hold their range
    """
    for min_val in range(-20, 21):
        for max_val in range(min_val, 21):
            if min_val < 0:
                expected = next(length for length in range(1, 10) if min_val >= -(1 << (length - 1)) and max_val < 1 << (length - 1))
            else:
                expected = next(length for length in range(1, 10) if max_val < 1 << length)
            for precision in (0, 3):
                net_type = Number(min_val=min_val, max_val=max_val, precision=precision)
                assert net_type.signed == (min_val < 0)
                assert net_type.length == expected + precision, f"{net_type.__name__} has {net_type.length} bits"

def test_sized_constants_in_simulation():
    """
    Constants with a size work with the operators of nets in test-benches, the same way as they do in 'body'
    """
    results = []
    Fixed = Number(length=6, signed=False, precision=2)

    class Top(Module):
        a = Input(Unsigned(4))
        fraction = Input(Fixed)
        unknown = Input(Unsigned(4))
        def simulate(self):
            self.a <<= "4'b1010"
            self.fraction <<= 2.5
            yield 1
            operators = (
                operator.add, operator.sub, operator.mul, operator.and_, operator.or_, operator.xor, operator.lshift, operator.rshift,
                operator.eq, operator.ne, operator.lt, operator.le, operator.gt, operator.ge
            )
            for text, value in (("4'b1010", 10), ("8'h3", 3), ("-4'd3", -3), ("8'b1010_0101", 0xa5)):
                for constant in (text, const(text)):
                    for op in operators:
                        if value < 0 and op in (operator.lshift, operator.rshift):
                            continue
                        result, expected = op(self.a, constant), op(10, value)
                        assert type(result) is type(op(self.a, value)) and result == expected, f"{op.__name__} {text}: {result}"
                    assert constant + self.a == value + 10
                    assert constant - self.a == value - 10
                    assert self.unknown + constant is None
                    assert (self.unknown == constant) is None
            assert self.fraction + "4'd1" == 3.5
            assert self.fraction > "4'd2"
            assert self.fraction < "4'd3"
            with pytest.raises(SyntaxErrorException, match="isn't a valid Constant"):
                self.a == "ten"
            results.append("done")

    with Netlist().elaborate() as netlist:
        Top()
    netlist.simulate(False)
    assert results == ["done"]

@pytest.mark.parametrize("text, message", (
    ("", "It misses the ' size delimiter"),
    ("-", "It misses the ' size delimiter"),
    ("5", "It misses the ' size delimiter"),
    ("'b1", "It misses the ' size delimiter"),
    ("2'", "It misses the base and the value"),
    ("2'b", "Its value field 'b' isn't an integer"),
    ("2'q1", "Its base 'q' is not valid"),
    ("w'd1", "Its size field 'w' isn't an integer"),
    ("0'd0", "Its size must be positive"),
    ("--4'd3", "Its size must be positive"),
    ("4'd-3", "The sign must be in front of the size"),
    ("4'd+3", "The sign must be in front of the size"),
    ("4'b10x1", "Its value field 'b10x1' isn't an integer"),
    ("2'd4", "doesn't fit in the declared size"),
    ("-2'd3", "doesn't fit in the declared size"),
))
def test_invalid_sized_constants(text: str, message: str):
    with pytest.raises(SyntaxErrorException) as error:
        const(text)
    error_message = " ".join(str(error.value).split())
    assert "isn't a valid Constant" in error_message and message in error_message
