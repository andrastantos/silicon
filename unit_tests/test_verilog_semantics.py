#!/usr/bin/python3
"""
Checks that the generated SystemVerilog computes what Silicon's simulator computes.

The RTL tests compare generated code against reference files and only compile it. Verilog's sizing rules, however, can
make textually reasonable code compute something else: most operators are evaluated at the width of their context
(so '~a' of a 4-bit 'a' inside an 8-bit operation has its upper bits set), and a single unsigned operand makes a
whole operation unsigned. These tests run each case in Silicon's simulator and, through Icarus Verilog, on the
generated code with the same inputs, and compare the results bit for bit.

Needs 'iverilog' and 'vvp' on the PATH; skipped otherwise.
"""
import enum
import math
import os
import random
import re
import shutil
import subprocess
from pathlib import Path
from typing import Callable, Dict, Optional, Sequence, Tuple

import pytest

import silicon
from silicon import *

U, S = Unsigned, Signed

OUTPUT_DIR = Path(__file__).resolve().parent / "output" / "test_verilog_semantics"

requires_iverilog = pytest.mark.skipif(
    shutil.which("iverilog") is None or shutil.which("vvp") is None,
    reason="Icarus Verilog (iverilog, vvp) not found"
)

CASES: Dict[str, tuple] = {}


def case(name: str, inputs: Dict[str, type], outputs: Sequence[str] = ("o",)):
    def register(body: Callable):
        CASES[name] = (inputs, tuple(outputs), body)
        return body
    return register


# An inverted (or negated) operand narrower than the operation it takes part in
@case("not_and_wider", {"a": U(4), "b": U(8)})
def _(s): s.o <<= ~s.a & s.b
@case("not_or_wider", {"a": U(4), "b": U(8)})
def _(s): s.o <<= ~s.a | s.b
@case("not_xor_wider", {"a": U(4), "b": U(8)})
def _(s): s.o <<= ~s.a ^ s.b
@case("not_add_wider", {"a": U(4), "b": U(8)})
def _(s): s.o <<= ~s.a + s.b
@case("not_eq_wider", {"a": U(4), "b": U(8)})
def _(s): s.o <<= ~s.a == s.b
@case("not_lt_wider", {"a": U(4), "b": U(8)})
def _(s): s.o <<= ~s.a < s.b

# Structs and Arrays are compared member by member
class ComparedPoint(Struct):
    x = S(4)
    y = U(3)
class _CastPair(Struct):
    first = U(4)
    second = S(3)
    def swap(self):
        return _CastPair(U(4)(self.second), S(3)(self.first))
class _CastNested(Struct):
    pair = _CastPair
    flag = logic
# The type of a Select isn't known in 'body', so there's nothing to convert in the end
@case("struct_cast_same_type", {"sel": logic, "a": U(4), "b": S(3), "c": U(4), "d": S(3)}, ("first", "swapped_first", "swapped_second", "nested", "element"))
def _(s):
    pairs = _CastPair(s.a, s.b), _CastPair(s.c, s.d)
    s.first <<= _CastPair(Select(s.sel, *pairs)).first
    swapped = _CastPair(Select(s.sel, *pairs)).swap()
    s.swapped_first <<= swapped.first
    s.swapped_second <<= swapped.second
    s.nested <<= _CastNested(Select(s.sel, _CastNested(pairs[0], s.sel), _CastNested(pairs[1], s.sel))).pair.second
    pair_array = Array(_CastPair, 2)
    first_array, second_array = Wire(pair_array), Wire(pair_array)
    for idx in range(2):
        first_array[idx] <<= pairs[idx]
        second_array[idx] <<= pairs[1 - idx]
    s.element <<= pair_array(Select(s.sel, first_array, second_array))[1].second
# Some of the members have a name, and others are not used at all
@case("struct_partly_used", {"sel": logic, "a": U(4), "b": S(3), "c": U(4), "d": S(3)}, ("o", "p", "q"))
def _(s):
    pairs = _CastPair(s.a, s.b), _CastPair(s.c, s.d)
    wires = [Wire(_CastPair) for _ in range(3)]
    for wire, value in zip(wires, (Select(s.sel, *pairs), SelectOne(s.sel, pairs[0], ~s.sel, pairs[1]), SelectFirst(s.sel, pairs[0], default_port=pairs[1]))):
        wire <<= value
    del wire
    s.o <<= wires[0].first
    s.p <<= wires[1].second
    s.q <<= wires[2].first
@case("struct_compare", {"a": S(4), "b": U(3), "c": S(4), "d": U(3)}, ("eq", "ne", "eq_not"))
def _(s):
    first, second = ComparedPoint(s.a, s.b), ComparedPoint(s.c, s.d)
    s.eq <<= first == second
    s.ne <<= first != second
    s.eq_not <<= ~(first == second)
@case("struct_compare_narrow", {"a": S(2), "b": U(2), "c": U(2), "d": S(2)}, ("eq", "ne", "neg", "mix"))
def _(s):
    # Both x members are signed, but the values that drive them don't have the same sign and width
    first, second = ComparedPoint(s.a, s.b), ComparedPoint(s.c, s.b)
    s.eq <<= first == second
    s.ne <<= first != second
    s.neg <<= ComparedPoint(-s.a, ~s.b) == ComparedPoint(s.d, s.c)
    s.mix <<= (first == second) + (first != ComparedPoint(s.d, s.c))
@case("struct_compare_constant", {"a": S(4), "b": U(3)}, ("pos", "neg", "constants"))
def _(s):
    s.pos <<= ComparedPoint(s.a, s.b) == ComparedPoint(3, 1)
    s.neg <<= ComparedPoint(-1, 7) != ComparedPoint(s.a, s.b)
    s.constants <<= ComparedPoint(-1, s.b) == ComparedPoint(3, s.b)
@case("array_compare", {"a": U(4), "b": U(4)}, ("eq", "ne"))
def _(s):
    first, second = (explicit_adapt(x, Array(U(2), 2)) for x in (s.a, s.b))
    s.eq <<= first == second
    s.ne <<= first != second

@case("not_mul", {"a": U(4), "b": U(4)})
def _(s): s.o <<= ~s.a * s.b
@case("not_shl_wider", {"a": U(4), "b": U(8)})
def _(s): s.o <<= (~s.a << 2) | s.b
@case("neg_add_wider", {"a": U(4), "b": U(8)})
def _(s): s.o <<= -s.a + s.b
@case("neg_signed_add", {"a": U(4), "b": S(8)})
def _(s): s.o <<= -s.a + s.b

# Operations with signed inputs, but a result that can't be negative: signed in Verilog, but unsigned for Silicon
@case("signed_and_unsigned_operand", {"a": S(3), "b": U(6), "c": U(6)}, ("o", "p", "q"))
def _(s):
    s.o <<= s.c ^ (s.a & s.b)
    s.p <<= (s.a & s.b) + s.c
    s.q <<= (s.a & s.b) >= s.c
@case("positive_signed_sum_compare", {"a": S(4), "b": U(4)})
def _(s): s.o <<= s.a + 8 <= s.b
@case("not_positive_difference", {"a": U(1), "b": S(1)})
def _(s): s.o <<= ~(s.a - s.b)
@case("concat_positive_difference", {"a": S(3), "b": S(3)})
def _(s): s.o <<= concat(s.a, 4 - s.b)
@case("positive_negation_xor", {"a": S(3), "b": U(4)})
def _(s): s.o <<= -(s.a - 4) ^ s.b
@case("positive_signed_product", {"a": S(3), "b": S(2), "c": U(6)})
def _(s): s.o <<= ((s.a - 4) * (s.b - 2)) ^ s.c

# Operations whose operands are wider than their result
@case("masked_operand", {"a": U(8), "b": U(3), "c": U(3), "d": U(8)}, ("o", "p", "q"))
def _(s):
    s.o <<= ((s.a & 7) | ~s.b) == s.c
    s.p <<= ((s.a & 7) | ~s.b) + s.d
    s.q <<= ((s.a & 7) ^ ~s.b) >> 1
@case("cast_unary_operand", {"a": U(6), "b": U(3)}, ("o", "p"))
def _(s):
    # The operands get cast, but Quartus doesn't accept a cast right after a unary operator
    s.o <<= ~(s.a | -4)
    s.p <<= -((s.b | 8) ^ 8)
@case("masked_signed_operand", {"a": S(8), "b": U(3), "c": U(3)}, ("o", "p"))
def _(s):
    s.o <<= ((s.a & s.c) | ~s.b) == s.c
    s.p <<= Select(s.a == s.c, s.a & s.c, ~s.b) == s.c

@case("masked_xor", {"a": U(3), "b": U(3), "c": U(3), "d": S(6)}, ("o", "p", "q", "r"))
def _(s):
    # The top bits are the same, so the result has only 3 bits
    s.o <<= ~((s.a | 8) ^ (s.b | 8)) == s.c
    s.p <<= concat(s.c, (s.a | 8) ^ (s.b | 8))
    s.q <<= ((s.a | 8) ^ (s.b | 8)) + s.d
    # Both are negative, so the result isn't
    s.r <<= ((s.a - 8) ^ (s.b - 8)) | ~s.c

FRACTION_ONLY = Number(length=2, signed=False, precision=2)
@case("bitwise_fraction_only", {"a": FRACTION_ONLY, "b": FRACTION_ONLY, "c": Number(length=4, signed=False, precision=2)}, ("o", "p", "q"))
def _(s):
    s.o <<= ~(s.a | s.b)
    s.p <<= ~(s.a ^ s.b) + s.c
    s.q <<= ~(s.a & s.c)

# The operand of a cast isn't as wide as its type in the generated code
@case("signed_cast_size", {"a": U(3), "b": S(3), "c": U(4)}, ("o", "p", "q", "r"))
def _(s):
    s.o <<= S(8)(U(8)(s.a))
    s.p <<= S(4)(s.b + 12) + s.b
    s.q <<= S(6)(23 | U(6)(s.c))
    s.r <<= concat(s.a, S(4)(s.b + 12))
@case("repeated_cast", {"a": U(3), "b": S(6)}, ("o", "p", "q", "r"))
def _(s):
    # The second cast has nothing to do
    s.o <<= U(4)(U(4)(s.b))
    s.p <<= U(3)(s.a) + U(3)(s.a)
    wide = U(5)(s.a)
    s.q <<= U(5)(wide) - wide[1:0]
    s.r <<= S(6)(S(6)(S(6)(s.b)))
@case("unsigned_cast_size", {"a": S(3), "b": U(3)}, ("o", "p", "q"))
def _(s):
    s.o <<= U(8)(S(8)(s.a))
    s.p <<= U(5)(S(5)(s.a)) + s.b
    s.q <<= concat(s.b, U(5)(S(5)(s.a)))

# The shift to a lower precision is an operand of another operation
@case("lower_precision_operand", {"a": Number(length=6, signed=True, precision=3), "b": Number(length=6, signed=False, precision=3)}, ("o", "p", "q", "r", "t"))
def _(s):
    signed = Number(length=5, signed=True, precision=2)
    unsigned = Number(length=5, signed=False, precision=2)
    s.o <<= signed(s.a) + 5
    s.p <<= 16 - unsigned(s.b)
    s.q <<= 4 * signed(s.a)
    s.r <<= -signed(s.a)
    s.t <<= ~U(3)(s.b)

# The operand gets more bits when its binary point is aligned with the one of the other
@case("aligned_operand_width", {"a": Number(length=6, signed=False, precision=3), "b": Number(length=6, signed=True, precision=2)}, ("o", "p", "q", "r"))
def _(s):
    s.o <<= ~s.a >= 10
    s.p <<= 5 != ~(s.a >> 1)
    s.q <<= concat(s.a, s.b + 18)
    s.r <<= ~(s.b + 20) + s.a
# 'a & 7' is wider than its type in the generated code, also after its binary point is aligned. It must not widen the inversion.
@case("aligned_masked_operand", {"a": U(5), "b": Number(length=5, signed=False, precision=2), "c": logic}, ("o", "p"))
def _(s):
    s.o <<= ~s.b < Number(length=5, signed=False, precision=2)(s.a & 7)
    s.p <<= ~s.b < Select(s.c, s.b, s.a & 7)
# The values have no integer bits, but the type of the result has one
@case("select_fractions", {"a": Number(length=3, signed=False, precision=3), "b": Number(length=2, signed=False, precision=2), "c": logic}, ("o", "p", "q"))
def _(s):
    s.o <<= (Select(s.c, s.a, s.b) << 1) + s.a
    s.p <<= (SelectFirst(s.c, s.a, default_port=s.b) << 1) + s.a
    s.q <<= concat(s.c, Select(s.c, s.a, s.b))
@case("abs_expression", {"a": S(4), "b": S(4), "c": U(3), "d": Number(length=3, signed=False, precision=3)}, ("o", "p", "q", "r", "t", "u"))
def _(s):
    s.o <<= abs(s.a - s.b)
    s.p <<= abs(~s.a) + abs(-s.c)
    s.q <<= abs(s.c - 5) - abs(s.a ^ s.b)
    s.r <<= abs(s.a < s.b)
    s.t <<= (abs(s.d) << 1) + s.d
    s.u <<= concat(abs(s.a), abs(~s.c))
@case("cast_slice", {"a": U(5), "b": S(4)}, ("o", "p", "q", "r", "t"))
def _(s):
    s.o <<= U(4)(s.a[0])
    s.p <<= S(3)(s.a[3:1])
    s.q <<= explicit_adapt((s.a + s.b)[2:0], U(6))
    s.r <<= U(2)(U(3)(s.b[3:1])[2:1])
    s.t <<= Number(length=4, signed=False, precision=2)(s.a[1:0]) + s.b
# There's nothing to slice in a single bit, but the result is still unsigned
@case("slice_signed_bit", {"a": S(1), "b": U(2), "c": logic}, ("o", "p", "q", "r", "t"))
def _(s):
    s.o <<= s.a[0] << s.b
    s.p <<= (-s.c)[0] << s.b
    s.q <<= s.a[0] - s.b
    s.r <<= s.a[0]
    s.t <<= U(4)(s.a[0]) + (s.a[0] > s.b)
# The values and the result have different precisions, and -1 is all sign
@case("select_wide_value", {"a": Number(length=2, signed=True, precision=1), "b": Number(length=4, signed=False, precision=1), "c": U(2)}, ("o", "p", "q", "r"))
def _(s):
    unsigned = Number(length=2, signed=False, precision=1)
    s.o <<= unsigned(SelectFirst(s.c > 1, s.a, default_port=-1)) | s.b
    s.p <<= unsigned(SelectOne(s.c > 1, s.a, default_port=-1)) | s.b
    s.q <<= unsigned(Select(s.c > 1, s.a, -1)) | s.b
    s.r <<= unsigned(Select(s.c, s.a, -1, s.a)) | s.b
# These constants are the most negative values of their length: 1'sh1, 2'sh2, 4'sh8
@case("negative_constants", {"a": S(3), "b": U(3), "c": logic}, ("o", "p", "q", "r", "t"))
def _(s):
    s.o <<= s.a + -1
    s.p <<= s.b * -2
    s.q <<= Select(s.c, -1, s.a) & -8
    s.r <<= Select(s.c, -1, -2)
    s.t <<= concat(s.b, -1 - s.a)
@case("select_arrays", {"a": U(12), "b": U(12), "c": U(2)}, tuple("opqr"))
def _(s):
    first, second = make_array(s.a, U(4), 3), make_array(s.b, U(4), 3)
    def get_bits(array):
        selected = Wire(Array(U(4), 3))
        selected <<= array
        return concat(selected[2], selected[1], selected[0])
    s.o <<= get_bits(Select(s.c, first, second, second, first))
    s.p <<= get_bits(Select(s.c, first, second, default_port=first))
    s.q <<= get_bits(Select(s.c[0], first, second))
    s.r <<= get_bits(SelectOne(s.c == 1, first, s.c == 2, second, default_port=first))
# The operand of the shift to a lower precision must keep its own width
@case("lower_precision_of_inverted", {"a": Number(length=3, signed=False, precision=2)}, ("o", "p"))
def _(s):
    s.o <<= U(4)(~s.a)
    s.p <<= U(3)(~s.a) + 1

# Operations on the right side of others with the same precedence
@case("nested_shift_amount", {"a": U(8), "b": U(3), "c": U(2)}, ("o", "p", "q", "r"))
def _(s):
    s.o <<= s.a >> (s.b >> s.c)
    s.p <<= s.a << (s.b >> s.c)
    s.q <<= s.a >> (s.c << s.c)
    s.r <<= (s.a >> s.b) >> s.c
@case("nested_comparison", {"a": U(1), "b": U(1), "c": U(1)}, ("o", "p", "q", "r"))
def _(s):
    s.o <<= s.a < (s.b < s.c)
    s.p <<= s.a >= (s.b > s.c)
    s.q <<= s.a == (s.b != s.c)
    s.r <<= (s.a < s.b) < s.c
@case("nested_difference", {"a": U(5), "b": U(2)}, ("o", "p"))
def _(s):
    s.o <<= -5 - (s.a - (s.b + 16))
    s.p <<= -5 - ((s.b + 16) + s.a[3:0])

# Selects with narrower values or an expression as selector
@case("selectone_not_value", {"c": logic, "a": U(4), "b": U(8)})
def _(s): s.o <<= SelectOne(s.c, ~s.a, ~s.c, s.b)
@case("select2_not_value", {"c": logic, "a": U(4), "b": U(8)})
def _(s): s.o <<= Select(s.c, ~s.a, s.b)
@case("select3_not_value", {"sel": U(2), "a": U(4), "b": U(8), "c": U(8)})
def _(s): s.o <<= Select(s.sel, ~s.a, s.b, s.c)
@case("select3_not_selector", {"sel": U(2), "a": U(4), "b": U(4), "c": U(4)})
def _(s): s.o <<= Select(~s.sel, s.a, s.b, s.c)
@case("select4_not_selector", {"sel": U(2), "a": U(4), "b": U(4), "c": U(4), "d": U(4), "m": U(4)})
def _(s): s.o <<= Select(~s.sel, s.a, s.b, s.c, s.d) & s.m
@case("select4_sum_selector", {"x": U(1), "y": U(1), "a": U(4), "b": U(4), "c": U(4), "d": U(4), "m": U(4)})
def _(s): s.o <<= Select(s.x + s.y, s.a, s.b, s.c, s.d) & s.m
@case("selectfirst_not_value", {"c": logic, "d": logic, "a": U(4), "b": U(8)})
def _(s): s.o <<= SelectFirst(s.c, ~s.a, s.d, s.b, default_port=s.b)

# Types with the same range, but with different lengths or signedness
U3W = Number(length=6, signed=False, max_val=7)
U3S = Number(length=6, signed=True, min_val=0, max_val=7)
S3W = Number(length=6, signed=True, min_val=-4, max_val=3)
@case("same_range_widen", {"a": U(3)}, ("o", "p"))
def _(s):
    s.o <<= explicit_adapt(s.a, U3W)
    s.p <<= explicit_adapt(s.a, U3S)
@case("same_range_narrow", {"a": U3W, "b": U3S, "c": S3W}, ("o", "p", "q"))
def _(s):
    s.o <<= explicit_adapt(s.a, U(3))
    s.p <<= explicit_adapt(s.b, U(3))
    s.q <<= explicit_adapt(s.c, S(3))
@case("same_range_widen_signed", {"a": S(3)})
def _(s): s.o <<= explicit_adapt(s.a, S3W)
@case("same_range_select", {"c": logic, "a": U3W, "b": U(3)})
def _(s): s.o <<= Select(s.c, s.a, s.b)
@case("same_range_ops", {"a": U3W, "b": U(3), "c": S3W}, ("o", "p", "q"))
def _(s):
    s.o <<= s.a + s.b
    s.p <<= ~s.a & s.b
    s.q <<= s.c - s.b
@case("same_range_concat", {"a": U3W, "b": U(3)})
def _(s): s.o <<= concat(s.a, s.b)

# Structs within structs. The casts give the inputs a structure and compare all members of the result at once.
class InnerStruct(Struct):
    s = S(3)
    f = Number(length=4, signed=True, precision=2)
class NestedStruct(Struct):
    a = InnerStruct
    b = U(2)
    c = InnerStruct
NESTED_BITS = NestedStruct.get_num_bits()
class NestedPassThrough(GenericModule):
    input_port = Input()
    output_port = Output()
    def construct(self, net_type):
        self.input_port.set_net_type(net_type)
        self.output_port.set_net_type(net_type)
    def body(self):
        self.output_port <<= self.input_port
class UntypedPassThrough(Module):
    input_port = Input()
    output_port = Output()
    def body(self):
        self.output_port <<= self.input_port

@case("nested_struct_convert", {"a": U(NESTED_BITS)})
def _(s): s.o <<= explicit_adapt(explicit_adapt(s.a, NestedStruct), U(NESTED_BITS))
# The number has the bits of the struct, and gets converted further from there: extended, or for a cast, truncated as well
@case("nested_struct_convert_wider", {"a": U(NESTED_BITS)}, ("o", "p"))
def _(s):
    s.o <<= explicit_adapt(explicit_adapt(s.a, NestedStruct), U(NESTED_BITS + 3))
    s.p <<= explicit_adapt(explicit_adapt(s.a, NestedStruct), S(NESTED_BITS + 1))
@case("nested_struct_cast", {"a": U(NESTED_BITS)}, ("o", "p"))
def _(s):
    s.o <<= cast(explicit_adapt(s.a, NestedStruct), U(NESTED_BITS - 3))
    s.p <<= cast(explicit_adapt(s.a, NestedStruct), S(NESTED_BITS))
@case("nested_struct_members", {"a": U(NESTED_BITS)}, ("o", "p", "q"))
def _(s):
    s.w = Wire(NestedStruct)
    s.w <<= explicit_adapt(s.a, NestedStruct)
    s.o <<= s.w.a.f
    s.p <<= s.w.c.s
    s.q <<= s.w.b
@case("nested_struct_select", {"c": logic, "a": U(NESTED_BITS), "b": U(NESTED_BITS)})
def _(s): s.o <<= explicit_adapt(Select(s.c, explicit_adapt(s.a, NestedStruct), explicit_adapt(s.b, NestedStruct)), U(NESTED_BITS))
@case("nested_struct_selectone", {"c": logic, "a": U(NESTED_BITS), "b": U(NESTED_BITS)})
def _(s): s.o <<= explicit_adapt(SelectOne(s.c, explicit_adapt(s.a, NestedStruct), default_port=explicit_adapt(s.b, NestedStruct)), U(NESTED_BITS))
@case("nested_struct_selectfirst", {"c": logic, "a": U(NESTED_BITS), "b": U(NESTED_BITS)})
def _(s): s.o <<= explicit_adapt(SelectFirst(s.c, explicit_adapt(s.a, NestedStruct), 1, explicit_adapt(s.b, NestedStruct)), U(NESTED_BITS))
@case("nested_struct_selectfirst_default", {"c": logic, "a": U(NESTED_BITS), "b": U(NESTED_BITS)})
def _(s): s.o <<= explicit_adapt(SelectFirst(s.c, explicit_adapt(s.a, NestedStruct), default_port=explicit_adapt(s.b, NestedStruct)), U(NESTED_BITS))
@case("struct_selectfirst", {"c": logic, "d": logic, "a": U(7), "b": U(7)}, ("o", "p"))
def _(s):
    s.o <<= explicit_adapt(SelectFirst(s.c, explicit_adapt(s.a, InnerStruct), 1, explicit_adapt(s.b, InnerStruct)), U(7))
    s.p <<= explicit_adapt(SelectFirst(s.d, explicit_adapt(s.a, InnerStruct), default_port=explicit_adapt(s.b, InnerStruct)), U(7))
@case("nested_struct_generic", {"a": U(NESTED_BITS)})
def _(s): s.o <<= explicit_adapt(NestedPassThrough(NestedStruct)(explicit_adapt(s.a, NestedStruct)), U(NESTED_BITS))
@case("nested_struct_untyped", {"a": U(NESTED_BITS)})
def _(s): s.o <<= explicit_adapt(UntypedPassThrough()(explicit_adapt(s.a, NestedStruct)), U(NESTED_BITS))

# Arrays that are assigned one element at a time
@case("array_element_assign", {"a": U(4), "b": U(8), "c": U(7)}, ("o", "p"))
def _(s):
    s.numbers = Wire(Array(U(8), 3))
    s.numbers[2] <<= s.a + 1
    s.numbers[0][3:0] <<= s.b[7:4]
    s.numbers[0][7:4] <<= s.a
    s.numbers[1] <<= s.b
    s.o <<= concat(s.numbers.element_2, s.numbers.element_1, s.numbers.element_0)
    s.structs = Wire(Array(InnerStruct, 2))
    s.structs[1] <<= explicit_adapt(s.c, InnerStruct)
    s.structs[0] <<= s.structs.element_1
    s.p <<= concat(explicit_adapt(s.structs.element_1, U(7)), explicit_adapt(s.structs.element_0, U(7)))

# Arrays from and to numbers: element_0 has the lowest bits
@case("array_from_number", {"a": U(12), "b": U(7), "k": U(7)}, ("o", "p", "q"))
def _(s):
    numbers = explicit_adapt(s.a, Array(S(4), 3))
    s.o <<= concat(numbers[2], numbers[0], numbers[1])
    structs = explicit_adapt(concat(s.b, s.k), Array(InnerStruct, 2))
    s.p <<= explicit_adapt(structs[0], U(7)) - explicit_adapt(structs[1], U(7))
    s.q <<= explicit_adapt(U(12)(0x5a3), Array(S(4), 3))[1] + s.b
@case("array_to_number", {"a": U(12), "b": U(7), "c": logic}, ("o", "p", "q"))
def _(s):
    s.numbers = Wire(Array(S(4), 3))
    s.numbers <<= explicit_adapt(s.a, Array(S(4), 3))
    s.o <<= ~explicit_adapt(s.numbers, U(12))
    s.p <<= explicit_adapt(s.numbers[2:1], U(8)) + s.b
    # A number that's narrower than the array
    s.q <<= explicit_adapt(Select(s.c, s.numbers, explicit_adapt(~s.b, Array(S(4), 3))), U(12))
@case("array_nested_round_trip", {"a": U(12)}, ("o", "p"))
def _(s):
    s.nested = Wire(Array(Array(U(2), 2), 3))
    s.nested <<= explicit_adapt(s.a, Array(Array(U(2), 2), 3))
    s.o <<= explicit_adapt(s.nested, U(12))
    s.p <<= explicit_adapt(explicit_adapt(s.nested, Array(U(6), 2)), U(12)) # The same bits as another type

# Elements and slices of arrays
def make_array(value, element_type, size: int):
    """Returns a wire with an array that has the bits of 'value' in it"""
    array = Wire(Array(element_type, size))
    bits = element_type.get_num_bits()
    for idx in range(size):
        element = getattr(array, f"element_{idx}")
        element_bits = Wire(U(bits))
        element_bits <<= value[(idx + 1) * bits - 1:idx * bits]
        element <<= explicit_adapt(element_bits, element_type)
    return array
@case("array_read_numbers", {"a": U(12), "b": S(6)}, ("o", "p", "q", "r"))
def _(s):
    array = make_array(s.a, U(4), 3)
    s.o <<= ~array[1] + s.b
    s.p <<= array[2][2:1]
    s.q <<= array[2:1][0]
    part = Wire(Array(U(4), 2))
    part <<= array[2:1]
    s.r <<= concat(part.element_1, part.element_0)
@case("array_read_in_concat", {"a": U(12), "b": U(4)}, ("o", "p"))
def _(s):
    array = make_array(s.a, U(4), 3)
    s.o <<= concat(array[2], array[0], s.b)
    widened = Wire(Array(U(8), 2))
    widened.element_0 <<= U(8)(s.b)
    widened.element_1 <<= U(8)(~s.b)
    s.p <<= concat(widened[1], widened[0], s.b)
@case("array_read_structs", {"a": U(14)}, ("o", "p"))
def _(s):
    array = make_array(s.a, InnerStruct, 2)
    first, second = Wire(InnerStruct), Wire(InnerStruct)
    first <<= array[0]
    second <<= array[1]
    s.o <<= explicit_adapt(first, U(7))
    s.p <<= explicit_adapt(second, U(7))

# Constants at the edge of their range and positive ones of signed types
@case("constant_most_negative", {"a": S(6)}, ("o", "p", "q", "r"))
def _(s):
    s.o <<= s.a + -8
    s.p <<= s.a - -1
    s.q <<= s.a < -8
    s.r <<= s.a * -8
@case("constant_most_negative_fraction", {"a": S(6)}, ("o", "p"))
def _(s):
    s.o <<= s.a + Number(length=4, signed=True, precision=2)(-2.0)
    s.p <<= s.a < Number(length=4, signed=True, precision=2)(-2.0)
@case("constant_signed_type", {"a": S(6)}, ("o", "p"))
def _(s):
    s.o <<= s.a + S(4)(5)
    s.p <<= s.a < S(4)(-8)
# The members of a constant that is converted to a struct are constants as well. They must keep their size and signedness.
def constant_struct():
    return explicit_adapt(U(NESTED_BITS)(0b0110_011_10_1000_101), NestedStruct)
@case("constant_struct_signed", {"a": S(6)}, ("o", "p", "q", "r"))
def _(s):
    s.o <<= s.a + constant_struct().a.s
    s.p <<= s.a + constant_struct().c.s
    s.q <<= s.a < constant_struct().a.s
    s.r <<= s.a * constant_struct().b
@case("constant_struct_fraction", {"a": S(6)}, ("o", "p"))
def _(s):
    s.o <<= s.a + constant_struct().a.f
    s.p <<= s.a + constant_struct().c.f
@case("constant_struct_select", {"c": logic, "a": U(NESTED_BITS)}, ("o", "p"))
def _(s):
    k = constant_struct()
    s.o <<= explicit_adapt(Select(s.c, explicit_adapt(s.a, NestedStruct), k), U(NESTED_BITS))
    s.p <<= explicit_adapt(k, U(NESTED_BITS))

# Latches holding plain numbers, structs and structs within structs
@case("latch", {"en": logic, "a": U(NESTED_BITS)}, ("o", "p"))
def _(s):
    s.o <<= HighLatch(s.a, latch_port=s.en)
    s.p <<= LowLatch(s.a, latch_port=s.en)
@case("struct_latch", {"en": logic, "a": U(7)}, ("o", "p"))
def _(s):
    value = explicit_adapt(s.a, InnerStruct)
    s.o <<= explicit_adapt(HighLatch(value, latch_port=s.en), U(7))
    s.p <<= explicit_adapt(LowLatch(value, latch_port=s.en), U(7))
@case("nested_struct_latch", {"en": logic, "a": U(NESTED_BITS)}, ("o", "p"))
def _(s):
    value = explicit_adapt(s.a, NestedStruct)
    s.o <<= explicit_adapt(HighLatch(value, latch_port=s.en), U(NESTED_BITS))
    s.p <<= explicit_adapt(LowLatch(value, latch_port=s.en), U(NESTED_BITS))
@case("struct_latch_reset", {"en": logic, "r": logic, "a": U(7)}, ("o", "p"))
def _(s):
    value = explicit_adapt(s.a, InnerStruct)
    s.o <<= explicit_adapt(HighLatch(value, latch_port=s.en, reset_port=s.r), U(7))
    s.p <<= explicit_adapt(LowLatch(value, latch_port=s.en, reset_port=s.r), U(7))

# An expression assigned to a wider net is evaluated at its own width and extended after that
@case("widen_not", {"a": U(4), "b": U(4), "c": logic}, ("o", "p", "q", "r", "t", "u", "v"))
def _(s):
    s.o <<= U(8)(~s.a)
    s.p <<= U(8)(nand_gate(s.a, s.b))
    s.q <<= U(8)(nor_gate(s.a, s.b))
    s.r <<= U(8)(Select(s.c, ~s.a, s.b))
    s.t <<= U(8)(~s.a >> 1)
    s.u <<= U(8)(~s.a & s.b | ~s.b)
    s.v <<= U(8)(SelectOne(s.c, ~s.a, ~s.c, s.b))
@case("widen_not_in_expression", {"a": U(4), "b": U(8)}, ("o", "p"))
def _(s):
    wide = Wire(U(8))
    wide <<= ~s.a
    s.o <<= wide ^ s.b
    s.p <<= U(8)(~s.a) + s.b
@case("widen_not_output", {"a": U(4)})
def _(s):
    s.o.set_net_type(U(8))
    s.o <<= ~s.a
@case("widen_not_register", {"en": logic, "a": U(4)})
def _(s):
    s.o <<= HighLatch(U(8)(~s.a), latch_port=s.en)
@case("widen_not_logic", {"a": logic, "b": logic}, ("o", "p"))
def _(s):
    s.o <<= U(4)(~s.a)
    s.p <<= U(4)(~s.a & s.b)
@case("widen_not_fraction", {"a": Number(length=4, signed=False, precision=2)})
def _(s): s.o <<= Number(length=8, signed=False, precision=2)(~s.a)
@case("widen_not_signed", {"a": S(4), "b": U(4)}, ("o", "p", "q"))
def _(s):
    s.o <<= S(8)(~s.a)
    s.p <<= S(8)(-s.a)
    s.q <<= S(8)(~s.b)
@case("widen_arithmetic", {"a": U(4), "b": U(4), "c": S(4)}, ("o", "p", "q", "r", "t", "u", "v"))
def _(s):
    s.o <<= U(9)(s.a + s.b)
    s.p <<= S(9)(s.a - s.b)
    s.q <<= U(12)(s.a * s.b)
    s.r <<= U(9)(s.a << 2)
    s.t <<= S(9)(-s.a)
    s.u <<= S(9)(s.c >> 1)
    s.v <<= U(9)(abs(s.c))

# Casting a signed value to unsigned extends the sign first: the result is the same modulo 2**length, whatever the length is
@case("cast_signed_to_unsigned", {"a": S(4), "b": S(8), "c": U(10)}, ("o", "p", "q", "r", "t", "u"))
def _(s):
    s.o <<= cast(s.a, U(8))
    s.p <<= cast(s.a, U(4))
    s.q <<= cast(s.b, U(4))
    s.r <<= cast(s.a, U(8)) + s.c
    s.t <<= cast(s.a, U(4)) + s.c
    s.u <<= cast(s.a, U(8)) == cast(s.b, U(8))
@case("cast_signed_expression_to_unsigned", {"a": S(4), "b": S(4), "c": logic}, ("o", "p", "q", "r"))
def _(s):
    s.o <<= cast(-s.a, U(8))
    s.p <<= cast(~s.a, U(8))
    s.q <<= cast(s.a + s.b, U(8))
    s.r <<= cast(Select(s.c, s.a, s.b), U(8)) >> 2
@case("cast_signed_fraction_to_unsigned", {"a": Number(length=6, signed=True, precision=2), "c": U(10)}, ("o", "p", "q", "r", "t"))
def _(s):
    s.o <<= cast(s.a, Number(length=8, signed=False, precision=2))
    s.p <<= cast(s.a, Number(length=10, signed=False, precision=4))
    s.q <<= cast(s.a, U(8)) + s.c
    s.r <<= cast(s.a, U(4)) + s.c # The same integer bits, but without the fractional ones
    s.t <<= cast(s.a, Number(length=5, signed=False, precision=1))

# Casting an unsigned value to signed re-interprets its top bit as the sign, unless the result has more bits
@case("cast_unsigned_to_signed", {"a": U(4), "b": S(8), "c": logic}, ("o", "p", "q", "r", "t", "u", "v"))
def _(s):
    s.o <<= cast(s.a, S(4)) + s.b
    s.p <<= cast(s.a, S(3)) + s.b
    s.q <<= cast(s.a, S(5)) + s.b
    s.r <<= cast(s.a, S(4)) < s.b
    s.t <<= concat(cast(s.a, S(4)), cast(s.a, S(3)), cast(s.a, S(5)))
    s.u <<= Select(s.c, cast(s.a, S(4)), s.b)
    s.v <<= cast(s.a, S(4))
@case("cast_unsigned_expression_to_signed", {"a": U(4), "b": U(4), "c": S(8)}, ("o", "p", "q"))
def _(s):
    s.o <<= cast(~s.a, S(4)) + s.c
    s.p <<= cast(s.a + s.b, S(5)) + s.c
    s.q <<= cast(s.a + s.b, S(3)) + s.c
@case("cast_unsigned_fraction_to_signed", {"a": Number(length=6, signed=False, precision=2), "c": S(8)}, ("o", "p", "q", "r", "t"))
def _(s):
    s.o <<= cast(s.a, Number(length=6, signed=True, precision=2)) + s.c
    s.p <<= cast(s.a, Number(length=8, signed=True, precision=4)) + s.c
    s.q <<= cast(s.a, S(4)) + s.c # The same integer bits, but without the fractional ones
    s.r <<= cast(s.a, S(3)) + s.c
    s.t <<= concat(cast(s.a, S(5)), s.c)

# In a concatenation, every operand must have exactly as many bits as its type, or the ones above it end up in the wrong place
@case("concat_widened", {"a": U(4), "b": U(4), "c": S(4)}, ("o", "p", "q", "r", "t", "u", "v"))
def _(s):
    s.o <<= concat(s.b, U(8)(s.a))
    s.p <<= concat(s.b, S(8)(s.c))
    s.q <<= concat(s.b, S(8)(s.a))
    s.r <<= concat(s.b, U(8)(~s.a))
    s.t <<= concat(s.b, Number(length=10, signed=False, precision=2)(s.a))
    s.u <<= concat(s.b, S(8)(-s.c))
    s.v <<= concat(U(8)(s.a), U(6)(s.b))
@case("concat_shifted", {"a": U(4), "b": U(4), "c": S(4)}, ("o", "p", "q", "r", "t"))
def _(s):
    s.o <<= concat(s.b, s.a >> 2)
    s.p <<= concat(s.b, s.c >> 1)
    s.q <<= concat(s.b, s.a >> s.b)
    s.r <<= concat(s.b, s.a << 2)
    s.t <<= concat(s.b, (s.a >> 2) + (s.b >> 2))
@case("concat_dropped_fraction", {"a": Number(length=6, signed=False, precision=2), "b": U(4), "c": Number(length=6, signed=True, precision=2)}, ("o", "p", "q"))
def _(s):
    s.o <<= concat(s.b, cast(s.a, U(4)))
    s.p <<= concat(s.b, cast(s.c, S(4)))
    s.q <<= concat(s.b, cast(s.a, U(4)) & s.b)
@case("concat_operations", {"a": U(4), "b": U(4), "c": logic, "d": U(8)}, ("o", "p", "q", "r", "t", "u"))
def _(s):
    s.o <<= concat(s.b, s.a & U(8)(15))
    s.p <<= concat(s.b, Select(s.c, U(8)(s.a), U(8)(s.b)))
    s.q <<= concat(s.b, Select(s.c, s.a, s.d))
    s.r <<= concat(s.b, U(8)(s.a) + U(8)(s.b))
    s.t <<= concat(s.b, concat(s.c, U(8)(s.a)), s.a == s.b)
    s.u <<= concat(s.b, U(8)(5))
@case("narrowed_and_and_shift", {"a": U(8), "b": U(4), "c": U(4), "s": S(8)}, ("o", "p", "q", "r", "t", "u"))
def _(s):
    s.o <<= 1 << (s.a & 7)
    s.p <<= 1 << (s.s & 7)
    s.q <<= concat(s.b, s.s & s.c)
    s.r <<= ~(s.s & s.c)
    s.t <<= (s.s & 7) + s.s
    s.u <<= (s.s & 7) >> 1
@case("concat_inverted", {"a": U(4), "b": U(4), "c": logic}, ("o", "p", "q"))
def _(s):
    s.o <<= concat(s.b, ~U(8)(s.a))
    s.p <<= concat(s.b, nor_gate(U(8)(s.a), U(8)(s.b)))
    s.q <<= concat(s.b, Select(s.c, ~U(8)(s.a), U(8)(s.b)))
@case("concat_slices", {"a": U(4), "b": U(4)}, ("o", "p"))
def _(s):
    w = Wire(U(12))
    w[11:8] <<= s.b
    w[7:0] <<= U(8)(s.a)
    s.o <<= w
    x = Wire(U(6))
    x[5:2] <<= s.b
    x[1:0] <<= s.a >> 2
    s.p <<= x

# The bits an inversion turns into 1s are the ones of its type, even if the Verilog expression of its operand is narrower or wider
@case("inverted_widened_shift", {"a": U(4), "b": U(4), "c": S(4), "l": logic}, ("o", "p", "q", "r", "t"))
def _(s):
    s.o <<= ~U(8)(s.a) >> 1
    s.p <<= nor_gate(U(8)(s.a), U(8)(s.b)) >> 1
    s.q <<= nand_gate(U(8)(s.a), U(8)(s.b)) >> s.b
    s.r <<= Select(s.l, ~U(8)(s.a), U(8)(s.b)) >> 1
    s.t <<= ~S(8)(s.c) >> 1
@case("inverted_widened_compare", {"a": U(4), "b": U(4)}, ("o", "p", "q"))
def _(s):
    s.o <<= ~U(8)(s.a) == s.b
    s.p <<= s.b < ~U(8)(s.a)
    s.q <<= nor_gate(U(8)(s.a), U(8)(s.b)) > s.b
@case("inverted_widened_arithmetic", {"a": U(4), "b": U(4), "c": S(4)}, ("o", "p", "q", "r", "t"))
def _(s):
    s.o <<= U(16)(~U(8)(s.a))
    s.p <<= ~U(8)(s.a) + U(16)(300)
    s.q <<= ~U(8)(s.a) - s.b
    s.r <<= -(~U(8)(s.a))
    s.t <<= S(9)(~U(8)(s.a)) + s.c
@case("inverted_shifted", {"a": U(4), "b": U(4)}, ("o", "p", "q", "r"))
def _(s):
    s.o <<= ~(s.a >> 2) + s.b
    s.p <<= ~(s.a >> 2) == s.b
    s.q <<= nor_gate(s.a >> 2, s.b >> 2) + s.b
    s.r <<= U(8)(~(s.a >> 2))

# Memories with ports of different widths. The words in a text file are as wide as the widest port, in a binary they are contiguous.
def read_mixed_width_memory(s, init_content):
    def port(prefix, addr_bits, data_bits):
        return MemoryPortConfig(addr_type=U(addr_bits), data_type=U(data_bits), registered_input=False, registered_output=False, prefix=prefix)
    memory = Memory(MemoryConfig((port("wide", 3, 16), port("narrow", 5, 4)), init_content=init_content))
    memory.wide_clk <<= 0 # Not used: nothing is written and nothing is registered
    memory.narrow_clk <<= 0
    memory.wide_addr <<= s.a
    memory.narrow_addr <<= s.b
    s.o <<= memory.wide_data_out
    s.p <<= memory.narrow_data_out
@case("memory_mixed_width_text", {"a": U(3), "b": U(5)}, ("o", "p"))
def _(s):
    # Keep non-ASCII checkout paths out of the filename passed to Icarus.
    read_mixed_width_memory(s, os.path.relpath(Path(__file__).with_name("memory_content.hex")))
@case("memory_mixed_width_binary", {"a": U(3), "b": U(5)}, ("o", "p"))
def _(s): read_mixed_width_memory(s, bytes(range(1, 256, 17))[:16])
@case("memory_mixed_width_list", {"a": U(3), "b": U(5)}, ("o", "p"))
def _(s): read_mixed_width_memory(s, [value % 16 for value in range(5, 5 + 7 * 32, 7)])
@case("memory_signed_list", {"a": U(3)}, ("o", ))
def _(s):
    s.rom = Memory(MemoryConfig([MemoryPortConfig(data_type=S(5), registered_input=False)], init_content=[0, -1, 15, -16, 7, -7, 1, -3]))
    s.rom.clk <<= 0
    s.rom.addr <<= s.a
    s.o <<= s.rom.data_out
@case("memory_partly_unknown_list", {"a": U(3)}, ("o", ))
def _(s):
    s.rom = Memory(MemoryConfig([MemoryPortConfig(data_type=U(5), registered_input=False)], init_content=[1, None, 2, None, 3]))
    s.rom.clk <<= 0
    s.rom.addr <<= s.a
    s.o <<= s.rom.data_out

# Carries kept by padding the expression
@case("sum_eq_same_width", {"a": U(4), "b": U(4), "c": U(4)})
def _(s): s.o <<= (s.a + s.b) == s.c
@case("sum_shr", {"a": U(4), "b": U(4)})
def _(s): s.o <<= (s.a + s.b) >> 1
@case("sum_and", {"a": U(4), "b": U(4), "m": U(5)})
def _(s): s.o <<= (s.a + s.b) & s.m
@case("shl_eq", {"a": U(4), "b": U(6)})
def _(s): s.o <<= (s.a << 2) == s.b
# The negated value of the most negative number needs an extra bit
@case("neg_signed_wider", {"a": S(4), "b": S(8), "c": logic}, ("o", "p", "q", "r", "t"))
def _(s):
    s.o <<= -s.a + s.b
    s.p <<= s.b - -s.a
    s.q <<= -s.a < s.b
    s.r <<= Select(s.c, -s.a, s.b)
    s.t <<= concat(-s.a, s.b)
@case("neg_signed_same_width", {"a": S(4), "b": S(4)}, ("o", "p", "q", "r"))
def _(s):
    s.o <<= -s.a + s.b
    s.p <<= -s.a == s.b
    s.q <<= -(-s.a)
    s.r <<= -s.a >> 1
@case("neg_signed_wire", {"a": S(4), "b": S(8)}, ("o", "p"))
def _(s):
    negated = Wire(S(5))
    negated <<= -s.a
    s.o <<= negated + s.b
    s.p <<= negated
@case("neg_signed_fraction", {"a": Number(length=4, signed=True, precision=2), "b": Number(length=8, signed=True, precision=3)})
def _(s): s.o <<= -s.a + s.b
@case("sub_unsigned", {"a": U(4), "b": U(8)})
def _(s): s.o <<= s.a - s.b

# Signed operands, alone and mixed with unsigned ones
@case("signed_add", {"a": S(4), "b": S(8)})
def _(s): s.o <<= s.a + s.b
@case("signed_lt", {"a": S(4), "b": S(8)})
def _(s): s.o <<= s.a < s.b
@case("signed_unsigned_add", {"a": S(4), "b": U(8)})
def _(s): s.o <<= s.a + s.b
@case("signed_unsigned_lt", {"a": S(4), "b": U(8)})
def _(s): s.o <<= s.a < s.b
@case("signed_not_add", {"a": S(4), "b": S(8)})
def _(s): s.o <<= ~s.a + s.b
@case("signed_sum_padding", {"a": S(4), "b": S(4), "c": S(8)})
def _(s): s.o <<= (s.a + s.b) < s.c
@case("signed_narrow_expr", {"a": S(4), "b": S(4), "c": S(8)})
def _(s): s.o <<= (s.a - s.b) + s.c
@case("sub_into_signed_add", {"a": U(4), "b": U(4), "c": S(8)})
def _(s): s.o <<= (s.a - s.b) + s.c
@case("signed_shr", {"a": S(8), "b": U(3)})
def _(s): s.o <<= s.a >> s.b
@case("unsigned_to_signed_wire", {"a": U(4), "b": S(8)})
def _(s):
    t = Wire(S(8))
    t <<= s.a
    s.o <<= t + s.b
@case("signed_bit_slice", {"a": S(1)})
def _(s):
    t = Wire(S(8))
    t <<= s.a[0]
    s.o <<= t
@case("fractional_signed_add", {"a": Number(length=6, signed=True, precision=2), "b": Number(length=6, signed=True, precision=0)})
def _(s): s.o <<= s.a + s.b

# Signed products: the type of the result is exactly as wide as the range of the product
@case("signed_mul", {"a": S(4), "b": S(4)})
def _(s): s.o <<= s.a * s.b
@case("signed_unsigned_mul", {"a": S(4), "b": U(8)})
def _(s): s.o <<= s.a * s.b
@case("signed_mul3", {"a": S(4), "b": S(4), "c": S(4)})
def _(s): s.o <<= s.a * s.b * s.c

# Fractional products: the result has the fractional bits of both operands
@case("fractional_mul", {"a": Number(length=4, signed=False, precision=2), "b": Number(length=5, signed=False, precision=3)})
def _(s): s.o <<= s.a * s.b
@case("fractional_signed_mul", {"a": Number(length=5, signed=True, precision=3), "b": Number(length=5, signed=True, precision=3)})
def _(s): s.o <<= s.a * s.b
@case("fractional_mixed_mul", {"a": Number(length=5, signed=True, precision=3), "b": U(4)})
def _(s): s.o <<= s.a * s.b

# Fractional sums and differences: the fractional bits can carry (or borrow) into the integer part
@case("fractional_add", {"a": Number(length=4, signed=False, precision=2), "b": Number(length=4, signed=False, precision=2)})
def _(s): s.o <<= s.a + s.b
@case("fractional_mixed_add", {"a": Number(length=4, signed=False, precision=2), "b": Number(length=5, signed=False, precision=3)})
def _(s): s.o <<= s.a + s.b
@case("fractional_sub", {"a": Number(length=4, signed=False, precision=2), "b": Number(length=4, signed=False, precision=2)})
def _(s): s.o <<= s.a - s.b
@case("fractional_mixed_sub", {"a": S(4), "b": Number(length=5, signed=True, precision=3)})
def _(s): s.o <<= s.a - s.b
@case("fractional_neg", {"a": Number(length=4, signed=False, precision=2)})
def _(s): s.o <<= -s.a

# Unsigned operands with fewer fractional bits than a signed one: these are both padded and made signed
@case("fractional_unsigned_signed_add", {"a": Number(length=4, signed=False, precision=2), "b": Number(length=5, signed=True, precision=3)})
def _(s): s.o <<= s.a + s.b
@case("fractional_signed_unsigned_add", {"a": Number(length=5, signed=True, precision=3), "b": Number(length=4, signed=False, precision=2)})
def _(s): s.o <<= s.a + s.b
@case("fractional_unsigned_signed_sub", {"a": U(4), "b": Number(length=5, signed=True, precision=3)})
def _(s): s.o <<= s.a - s.b
@case("fractional_nested_signed_add", {"a": Number(length=4, signed=False, precision=2), "b": Number(length=4, signed=False, precision=2), "c": Number(length=5, signed=True, precision=3)})
def _(s): s.o <<= (s.a + s.b) + s.c
@case("fractional_unsigned_signed_lt", {"a": Number(length=4, signed=False, precision=2), "b": Number(length=5, signed=True, precision=3)})
def _(s): s.o <<= s.a < s.b
@case("fractional_unsigned_signed_eq", {"a": U(2), "b": Number(length=3, signed=True, precision=1)})
def _(s): s.o <<= s.a == s.b

# Selects between values of different precision: the binary points must be aligned
F42 = Number(length=4, signed=False, precision=2)
F53 = Number(length=5, signed=False, precision=3)
SF53 = Number(length=5, signed=True, precision=3)
@case("fractional_select2", {"c": logic, "a": F42, "b": F53})
def _(s): s.o <<= Select(s.c, s.a, s.b)
@case("fractional_select2_mixed_sign", {"c": logic, "a": F42, "b": SF53, "m": Number(length=8, signed=True, precision=3)})
def _(s): s.o <<= Select(s.c, s.a, s.b) + s.m
@case("fractional_select2_sum", {"c": logic, "a": F42, "b": F42, "d": F53})
def _(s): s.o <<= Select(s.c, s.a + s.b, s.d)
@case("fractional_select2_const", {"c": logic, "a": F53})
def _(s): s.o <<= Select(s.c, s.a, 1)
@case("fractional_select3", {"sel": Number(min_val=0, max_val=2), "a": F42, "b": SF53, "c": U(2)})
def _(s): s.o <<= Select(s.sel, s.a, s.b, s.c)
@case("fractional_select4", {"sel": U(2), "a": F42, "b": SF53, "c": U(2), "d": F42})
def _(s): s.o <<= Select(s.sel, s.a, s.b, s.c, s.d)
@case("fractional_select_default", {"sel": U(2), "a": F42, "b": F53, "d": U(2)})
def _(s): s.o <<= Select(s.sel, s.a, s.b, default_port=s.d)
@case("fractional_selectone", {"c": logic, "a": F42, "b": SF53})
def _(s): s.o <<= SelectOne(s.c, s.a, ~s.c, s.b)
@case("fractional_selectone_default", {"c": logic, "a": F53, "d": U(2)})
def _(s): s.o <<= SelectOne(s.c, s.a, default_port=s.d)
@case("fractional_selectfirst", {"c": logic, "d": logic, "a": F42, "b": SF53, "e": U(2)})
def _(s): s.o <<= SelectFirst(s.c, s.a, s.d, s.b, default_port=s.e)

SF42 = Number(length=4, signed=True, precision=2)

# Inverting gates
@case("nand_wider", {"a": U(4), "b": U(8)})
def _(s): s.o <<= nand_gate(s.a, s.b)
@case("nand_signed", {"a": S(4), "b": S(8)})
def _(s): s.o <<= nand_gate(s.a, s.b)
@case("nand_mixed", {"a": U(4), "b": S(8)})
def _(s): s.o <<= nand_gate(s.a, s.b)
@case("nand_fract", {"a": SF42, "b": SF42})
def _(s): s.o <<= nand_gate(s.a, s.b)
@case("nor_wider", {"a": U(4), "b": U(8)})
def _(s): s.o <<= nor_gate(s.a, s.b)
@case("nor_signed", {"a": S(4), "b": S(8)})
def _(s): s.o <<= nor_gate(s.a, s.b)
@case("nor_mixed", {"a": U(4), "b": S(8)})
def _(s): s.o <<= nor_gate(s.a, s.b)
@case("nor_fract", {"a": SF42, "b": SF42})
def _(s): s.o <<= nor_gate(s.a, s.b)

# The result has the width of 'a & b', which can be narrower than the inputs. The bits above it must not be inverted
@case("nand_constant", {"a": U(8), "b": U(3)}, ("o", "p", "q", "r"))
def _(s):
    s.o <<= nand_gate(s.a, 7)
    s.p <<= U(8)(nand_gate(s.a, 7))
    s.q <<= nand_gate(s.a, 7) + s.a
    s.r <<= nand_gate(s.a, 7) + nand_gate(s.a, s.b)
@case("nand_unsigned_result", {"a": S(4), "b": U(4), "c": S(8)}, ("o", "p", "q", "r"))
def _(s):
    s.o <<= U(8)(nand_gate(s.a, s.b))
    s.p <<= nand_gate(s.a, s.b) + s.a
    s.q <<= nand_gate(s.a, s.b) + s.b
    s.r <<= nand_gate(s.c, s.b, 3) + s.c

# Mixed signs, with the unsigned operand being at least as long as the signed one: the result needs an extra bit
@case("mixed_long_unsigned_or", {"a": S(4), "b": U(8)})
def _(s): s.o <<= s.a | s.b
@case("mixed_long_unsigned_and", {"a": S(4), "b": U(8)})
def _(s): s.o <<= s.a & s.b
@case("mixed_long_unsigned_xor", {"a": S(4), "b": U(8)})
def _(s): s.o <<= s.a ^ s.b
@case("mixed_long_unsigned_nand", {"a": S(4), "b": U(8)})
def _(s): s.o <<= nand_gate(s.a, s.b)
@case("mixed_long_unsigned_nor", {"a": S(4), "b": U(8)})
def _(s): s.o <<= nor_gate(s.a, s.b)
@case("mixed_same_length_or", {"a": S(4), "b": U(4)})
def _(s): s.o <<= s.a | s.b
@case("mixed_three_inputs", {"a": S(4), "b": U(4), "c": S(3)})
def _(s): s.o <<= or_gate(s.a, s.b, s.c)
@case("mixed_long_unsigned_nested", {"a": S(4), "b": U(6), "c": S(8)})
def _(s): s.o <<= (~s.a ^ s.b) + s.c
@case("mixed_long_unsigned_fract", {"a": SF42, "b": Number(length=6, signed=False, precision=2)})
def _(s): s.o <<= s.a ^ s.b

# Operations on the bit-pattern of fractional numbers. Some of the test vectors are integers, which must get the right precision
@case("fractional_not", {"a": F42})
def _(s): s.o <<= ~s.a
@case("fractional_signed_not", {"a": SF42})
def _(s): s.o <<= ~s.a
@case("fractional_slice", {"a": F42})
def _(s): s.o <<= s.a[1:0]
@case("fractional_signed_slice", {"a": SF42})
def _(s): s.o <<= s.a[1:0]
@case("fractional_bit", {"a": F42})
def _(s): s.o <<= s.a[1]
@case("fractional_concat", {"a": F42, "b": U(4), "c": SF42})
def _(s): s.o <<= concat(s.a, s.b, s.c)
@case("signed_concat", {"a": S(4), "b": U(4), "c": S(4)})
def _(s): s.o <<= concat(s.a, s.b, s.c)

# Changing the type of fractional numbers
@case("fractional_cast_to_lower_precision", {"a": F53})
def _(s): s.o <<= F42(s.a)
@case("fractional_cast_to_higher_precision", {"a": F42})
def _(s): s.o <<= Number(length=8, signed=False, precision=4)(s.a)
@case("fractional_cast_to_int", {"a": SF53})
def _(s): s.o <<= S(2)(s.a)
@case("fractional_cast_truncate", {"a": Number(length=6, signed=True, precision=2)})
def _(s): s.o <<= SF42(s.a)

# Index 0 is the lowest integer bit: fractional bits have negative indices. Slices are always unsigned integers.
@case("fractional_slice_bits", {"a": SF53})
def _(s): s.o <<= concat(s.a[-3], s.a[-1:-2], s.a[1:0])
@case("fractional_slice_across", {"a": F42})
def _(s): s.o <<= s.a[0:-1]
@case("fractional_slice_all", {"a": SF42})
def _(s): s.o <<= s.a[:]
@case("fractional_slice_of_slice", {"a": F42})
def _(s): s.o <<= concat(s.a[1:-2][3], s.a[:][1:0])
@case("fractional_iterate", {"a": SF42})
def _(s): s.o <<= concat(*(bit for bit in s.a)) # Reverses the order of the bits
@case("integer_slice_all", {"a": S(4)})
def _(s): s.o <<= s.a[:]

def assign_slices(s, net_type, assign):
    s.w = Wire(net_type)
    assign(s.w)
    s.o <<= s.w
@case("fractional_slice_assign", {"a": U(2), "b": U(2)})
def _(s):
    def assign(w):
        w[1:0] <<= s.a
        w[-1:-2] <<= s.b
    assign_slices(s, F42, assign)
@case("fractional_slice_assign_across", {"a": U(3), "b": logic})
def _(s):
    def assign(w):
        w[-2] <<= s.b
        w[1:-1] <<= s.a
    assign_slices(s, SF42, assign)
@case("fractional_slice_assign_nested", {"a": U(2), "b": U(2)})
def _(s):
    def assign(w):
        w[:][3:2] <<= s.a
        w[0:-2][1:0] <<= s.b
    assign_slices(s, F42, assign)
@case("fractional_slice_assign_all", {"a": U(4)})
def _(s):
    def assign(w):
        w[:] <<= s.a
    assign_slices(s, SF42, assign)
@case("integer_slice_assign_open", {"a": U(2), "b": U(4)})
def _(s):
    def assign(w):
        w[:4] <<= s.a # The missing end is the top of the wire, and has nothing to do with the width of the source
        w[3:] <<= s.b
    assign_slices(s, U(6), assign)
@case("fractional_slice_assign_narrow", {"a": S(2), "b": U(1)})
def _(s):
    def assign(w):
        w[1:-1] <<= s.a # Sign-extended
        w[-2] <<= s.b
    assign_slices(s, F42, assign)


# Fractional constants
@case("fractional_const_add", {"a": F42})
def _(s): s.o <<= s.a + F42(1.5)
@case("fractional_const_signed_add", {"a": SF42})
def _(s): s.o <<= s.a + SF42(-1.25)
@case("fractional_const_mul", {"a": F42})
def _(s): s.o <<= s.a * F53(1.125)
@case("fractional_const_select", {"c": logic, "a": F53})
def _(s): s.o <<= Select(s.c, s.a, F42(1.5))

# Shifts of fractional numbers: the binary point stays where it is
@case("fractional_shl", {"a": F42})
def _(s): s.o <<= s.a << 1
@case("fractional_signed_shl", {"a": SF42})
def _(s): s.o <<= s.a << 3
@case("fractional_variable_shl", {"a": SF42, "n": U(2)})
def _(s): s.o <<= s.a << s.n
@case("fractional_shl_add", {"a": F42, "b": F53})
def _(s): s.o <<= (s.a << 1) + s.b
@case("fractional_shr", {"a": F42})
def _(s): s.o <<= s.a >> 1
@case("fractional_variable_shr", {"a": SF42, "n": U(2)})
def _(s): s.o <<= s.a >> s.n

# Gates with their own expressions
@case("bool_nonzero", {"a": U(4)})
def _(s): s.o <<= bool_gate(s.a)
@case("abs_signed", {"a": S(4)})
def _(s): s.o <<= abs(s.a)

# These keep the number of bits
_DIGIT = Number(min_val=0, max_val=9)
@case("increment_unsigned", {"a": U(4)})
def _(s): s.o <<= increment(s.a)
@case("increment_signed", {"a": S(4)})
def _(s): s.o <<= increment(s.a)
@case("increment_digit", {"a": _DIGIT})
def _(s): s.o <<= increment(s.a)
@case("increment_fractional", {"a": SF42})
def _(s): s.o <<= increment(s.a)
@case("decrement_unsigned", {"a": U(4)})
def _(s): s.o <<= decrement(s.a)
@case("decrement_signed", {"a": S(4)})
def _(s): s.o <<= decrement(s.a)
@case("decrement_digit", {"a": _DIGIT})
def _(s): s.o <<= decrement(s.a)
@case("increment_mixed_range", {"a": Number(min_val=-3, max_val=5)})
def _(s): s.o <<= increment(s.a)
@case("increment_logic", {"a": logic})
def _(s): s.o <<= increment(s.a)
@case("increment_one_signed_bit", {"a": S(1)})
def _(s): s.o <<= increment(s.a)
@case("increment_no_integer_bits", {"a": Number(length=3, signed=False, precision=3)})
def _(s): s.o <<= increment(s.a)
@case("decrement_fractional", {"a": F42})
def _(s): s.o <<= decrement(s.a)
# Operands that don't have a type until the body is finished
@case("increment_expression", {"a": U(5)})
def _(s): s.o <<= increment(s.a & 0x15)
@case("increment_inverted", {"a": U(4)})
def _(s): s.o <<= increment(~s.a)
@case("increment_difference", {"a": U(3), "b": U(3)})
def _(s): s.o <<= increment(s.a - s.b)
@case("increment_slice", {"a": U(5)})
def _(s): s.o <<= increment(s.a[2:0])
@case("increment_select", {"a": U(2), "b": U(4), "x": logic})
def _(s): s.o <<= increment(Select(s.x, s.a, s.b))
# The carry must not show up in a wider expression
@case("increment_in_sum", {"a": U(4), "b": U(6)})
def _(s): s.o <<= increment(s.a) + s.b
@case("increment_signed_in_sum", {"a": S(4), "b": S(5)})
def _(s): s.o <<= increment(s.a) + s.b
@case("increment_mixed_signs", {"a": U(4), "b": S(5)})
def _(s): s.o <<= increment(s.a) + s.b
@case("increment_compared", {"a": U(4), "b": U(6)})
def _(s): s.o <<= increment(s.a) > s.b
@case("increment_shifted", {"a": U(4)})
def _(s): s.o <<= increment(s.a) >> 1
@case("increment_signed_shifted", {"a": S(4)})
def _(s): s.o <<= increment(s.a) >> 1
@case("increment_inverted_result", {"a": U(4), "b": U(6)})
def _(s): s.o <<= ~increment(s.a) | s.b
@case("increment_nested", {"a": U(4), "b": S(4)})
def _(s): s.o <<= concat(increment(increment(s.a)), decrement(decrement(s.b)))
@case("increment_widened", {"a": U(3)}, outputs=("o", "p"))
def _(s):
    s.p <<= U(6)(increment(s.a))
    s.o <<= S(6)(decrement(s.a))
@case("increment_signed_widened", {"a": S(3)})
def _(s): s.o <<= S(6)(increment(s.a))

# Self-determined contexts: these were always fine
@case("concat_not", {"a": U(4), "b": U(4)})
def _(s): s.o <<= concat(~s.a, s.b)
@case("not_same_width", {"a": U(8), "b": U(8)})
def _(s): s.o <<= ~s.a & s.b

class UnsignedPassThrough(Module):
    i = Input(U(8))
    o = Output(U(8))
    def body(self):
        self.o <<= self.i

@case("narrow_unsigned_port", {"a": S(4)})
def _(s):
    # Icarus 12 extends this one with the sign
    s.sub = UnsignedPassThrough()
    s.sub.i <<= U(8)(U(3)(s.a))
    s.o <<= s.sub.o
@case("narrow_unsigned_port_invert", {"a": U(4)})
def _(s):
    s.sub = UnsignedPassThrough()
    s.sub.i <<= U(8)(~s.a)
    s.o <<= s.sub.o


def make_dut(name: str, inputs: Dict[str, type], outputs: Sequence[str], body: Callable) -> type:
    attrs = {k: Input(t) for k, t in inputs.items()}
    attrs.update({k: Output() for k in outputs})
    attrs["body"] = body
    return type(name, (Module,), attrs)


def make_vectors(inputs: Dict[str, type], count: int = 48) -> list:
    """Edge values for every input, rotated against each other, then random ones. Plus, for (a: 4 bits, b: 8 bits)
    unsigned pairs, every b == ~a so that comparisons for equality actually hit."""
    def edges(t):
        if t.precision != 0:
            scale = 1 << t.precision
            return [0, 1 / scale, t.min_sim_val / scale, t.max_sim_val / scale]
        values = [0, -1, t.min_val, t.max_val] if t.min_val < 0 else [0, 1, t.max_val, t.max_val - 1]
        return [min(max(value, t.min_val), t.max_val) for value in values]
    def random_value(t):
        if t.precision != 0:
            return rnd.randint(t.min_sim_val, t.max_sim_val) / (1 << t.precision)
        return rnd.randint(t.min_val, t.max_val)
    rnd = random.Random(1)
    names = list(inputs)
    vectors = [{k: edges(inputs[k])[(i + j) % 4] for j, k in enumerate(names)} for i in range(4)]
    vectors += [{k: random_value(t) for k, t in inputs.items()} for _ in range(count)]
    if set(names) == {"a", "b"} and inputs["a"].length == 4 and inputs["b"].length == 8 and not inputs["a"].signed:
        vectors += [{"a": a, "b": (~a) & 15} for a in range(16)]
    return vectors


def raw_bits(value, precision: int) -> int:
    """Silicon simulates fractional numbers by value; Verilog holds them as scaled integers"""
    return int(round(float(value) * (1 << precision)))


def simulate_silicon(dut: type, inputs, outputs, vectors, work_dir: Path):
    results, widths, precisions = [], {}, {}

    class SimTop(Module):
        def body(self):
            self.ins = {k: Wire(t) for k, t in inputs.items()}
            self.outs = {k: Wire() for k in outputs}
            d = dut()
            for k in inputs:
                getattr(d, k).__ilshift__(self.ins[k])
            for k in outputs:
                self.outs[k] <<= getattr(d, k)

        def simulate(self):
            for o in outputs:
                widths[o] = self.outs[o].get_num_bits()
                precisions[o] = self.outs[o].precision
            for vector in vectors:
                for k, value in vector.items():
                    self.ins[k] <<= value
                yield 10
                results.append({
                    o: None if self.outs[o].sim_value is None else raw_bits(self.outs[o].sim_value, precisions[o])
                    for o in outputs
                })

    with Netlist().elaborate() as netlist:
        SimTop()
    netlist.simulate(str(work_dir / f"{dut.__name__}.vcd"))
    return results, widths


# A cast right after a unary operator ('~ 8'(a)', '- 8'(a)', '~ type_t'(a)'): legal, but Quartus (25.1 Lite) rejects it. It accepts
# the cast in parentheses. '~' alone is always unary ('~&', '~|', '~^' and '^~' aren't followed by a cast this way); '-' is unary
# where it starts an operand.
UNARY_BEFORE_CAST = re.compile(r"(?<!\^)~\s*\w+'\(|(?:^|[(=?:,{])\s*-\s*\w+'\(", re.MULTILINE)


def assert_quartus_compatible(sv_file: Path) -> None:
    text = sv_file.read_text()
    bad = [m.group(0) for m in UNARY_BEFORE_CAST.finditer(text)]
    assert not bad, f"a cast right after a unary operator, which Quartus rejects, in {sv_file}: {bad[:3]}"


def assert_no_self_assignment(sv_file: Path) -> None:
    bad = re.findall(r"^\s*assign (\S+) = \1;", sv_file.read_text(), re.MULTILINE)
    assert not bad, f"nets assigned to themselves in {sv_file}: {bad[:3]}"


def simulate_verilog(dut: type, inputs, outputs, vectors, widths, work_dir: Path, support_enum: bool = False):
    name = dut.__name__
    sv_file = work_dir / f"{name}.sv"
    with Netlist().elaborate() as netlist:
        dut()
    back_end = SystemVerilog()
    back_end.support_enum = support_enum
    netlist.generate(back_end, file_names=str(sv_file))
    assert_quartus_compatible(sv_file)
    assert_no_self_assignment(sv_file)

    lines = ["module tb;"]
    lines += [f"  logic [{t.length - 1}:0] {k};" for k, t in inputs.items()]
    lines += [f"  logic [{widths[o] - 1}:0] {o};" for o in outputs]
    ports = ", ".join(f".{k}({k})" for k in list(inputs) + list(outputs))
    lines.append(f"  {name} dut({ports});")
    lines.append("  initial begin")
    for vector in vectors:
        for k, value in vector.items():
            bits = inputs[k].length
            lines.append(f"    {k} = {bits}'" + ("bx;" if value is None else f"d{raw_bits(value, inputs[k].precision) & ((1 << bits) - 1)};"))
        lines.append("    #1;")
        lines.append('    $display("' + " ".join("%0d" for _ in outputs) + '", ' + ", ".join(outputs) + ");")
    lines += ["  end", "endmodule"]
    tb_file = work_dir / f"{name}_tb.sv"
    tb_file.write_text("\n".join(lines) + "\n")

    vvp_file = work_dir / f"{name}.vvp"
    compile_result = subprocess.run(["iverilog", "-g2012", "-o", str(vvp_file), str(tb_file), str(sv_file)], capture_output=True, text=True)
    assert compile_result.returncode == 0, f"iverilog failed on {sv_file}:\n{compile_result.stdout}{compile_result.stderr}"
    run_result = subprocess.run(["vvp", "-n", str(vvp_file)], capture_output=True, text=True)
    rows = [l.split() for l in run_result.stdout.splitlines() if re.fullmatch(r"([0-9]+|[xXzZ])( ([0-9]+|[xXzZ]))*", l)] # There can be warnings too
    return [{o: int(x) if x.isdigit() else None for o, x in zip(outputs, row)} for row in rows], sv_file


@requires_iverilog
@pytest.mark.parametrize("name", list(CASES))
def test_verilog_matches_simulation(name: str):
    inputs, outputs, body = CASES[name]
    work_dir = OUTPUT_DIR / name
    work_dir.mkdir(parents=True, exist_ok=True)
    dut = make_dut(name, inputs, outputs, body)
    vectors = make_vectors(inputs)

    expected, widths = simulate_silicon(dut, inputs, outputs, vectors, work_dir)
    got, sv_file = simulate_verilog(dut, inputs, outputs, vectors, widths, work_dir)

    assert len(got) == len(expected), f"Verilog simulation produced {len(got)} results instead of {len(expected)}"
    mismatches = []
    for vector, exp, act in zip(vectors, expected, got):
        for o in outputs:
            if exp[o] is None:
                continue
            mask = (1 << widths[o]) - 1
            if act[o] is None or (exp[o] & mask) != (act[o] & mask):
                mismatches.append(f"{vector}: Silicon {o}={exp[o] & mask}, Verilog {o}={act[o]}")
    assert not mismatches, f"{len(mismatches)} of {len(vectors)} vectors differ (see {sv_file}):\n" + "\n".join(mismatches[:5])


def get_random_select(rnd: random.Random, condition: str, first: str, second: str) -> str:
    return rnd.choice((
        f"Select({condition}, {first}, {second})",
        f"SelectFirst({condition}, {first}, default_port={second})",
        f"SelectOne({condition}, {first}, ~({condition}), {second})",
        f"SelectOne({condition}, {first}, default_port={second})",
    ))

class RandomExpressions(object):
    """
    Creates expressions (as Python code) from inputs with random types. The same seed always gives the same ones.
    """
    def __init__(self, seed: int):
        self.rnd = random.Random(seed)
        self.inputs = {name: self.get_type() for name in "abc"}
        self.inputs["n"] = U(2) # For shifts: with others, the results could get huge

    def get_type(self) -> type:
        kind = self.rnd.randrange(4)
        if kind == 0:
            return U(self.rnd.randint(1, 6))
        if kind == 1:
            return S(self.rnd.randint(1, 6))
        limits = self.rnd.randint(-20, 20), self.rnd.randint(-20, 20)
        if kind == 2:
            limits = tuple(abs(limit) for limit in limits)
        return Number(min_val=min(limits), max_val=max(limits))

    def get_input(self) -> str:
        return f"s.{self.rnd.choice('abc')}"

    def get_operands(self, depth: int) -> Tuple[str, str]:
        """
        Returns two operands. One of them can be a constant, but not both: that would be calculated by Python.
        """
        operands = [self.get_expression(depth), self.get_expression(depth) if self.rnd.random() < 0.7 else str(self.rnd.randint(-9, 40))]
        self.rnd.shuffle(operands)
        return tuple(operands)

    def get_expression(self, depth: int) -> str:
        if depth == 0:
            return self.get_input()
        depth -= 1
        kind = self.rnd.choices(
            ("bitwise", "invert", "arithmetic", "compare", "shift", "cast", "concat", "select", "abs", "slice"),
            (10, 3, 3, 2, 2, 1, 1, 2, 1, 1)
        )[0]
        if kind == "abs":
            return f"abs({self.get_expression(depth)})"
        if kind == "slice":
            return f"({self.get_expression(depth)})[0]"
        if kind == "invert":
            return f"{self.rnd.choice('~~~-')}({self.get_expression(depth)})"
        if kind == "shift":
            amount = self.rnd.choice(("s.n", "1", "(s.n >> 1)", "(s.n >> s.n)"))
            return f"({self.get_expression(depth)} {self.rnd.choice(('>>', '<<'))} {amount})"
        if kind == "cast":
            return f"{self.rnd.choice('US')}({self.rnd.randint(1, 9)})({self.get_expression(depth)})"
        if kind == "concat":
            return f"concat({self.get_expression(depth)}, {self.get_expression(depth)})"
        first, second = self.get_operands(depth)
        if kind == "select":
            return get_random_select(self.rnd, f"{self.get_input()} > 1", first, second)
        if kind == "bitwise" and self.rnd.random() < 0.2:
            return f"{self.rnd.choice(('nand_gate', 'nor_gate'))}({first}, {second})"
        operators = {"bitwise": ("&", "|", "^"), "arithmetic": ("+", "-", "*"), "compare": ("<", "<=", ">", ">=", "==", "!=")}
        return f"({first} {self.rnd.choice(operators[kind])} {second})"

class RandomFractionalExpressions(object):
    """
    The same for numbers with fractional bits. The precision of the expressions is needed as well: bitwise operations only accept operands
    with the same one.
    """
    def __init__(self, seed: int):
        self.rnd = random.Random(seed)
        self.inputs = {name: self.get_type(self.rnd.randint(0, 3)) for name in "abc"}
        self.inputs["n"] = U(2)

    def get_type(self, precision: int) -> type:
        signed = self.rnd.random() < 0.5
        int_length = self.rnd.randint(1 if signed else 0, 4)
        return Number(length=max(int_length + precision, 1), signed=signed, precision=precision)

    def get_input(self) -> Tuple[str, int]:
        name = self.rnd.choice("abc")
        return f"s.{name}", self.inputs[name].precision

    def get_cast(self, expression: str, precision: int) -> Tuple[str, int]:
        net_type = self.get_type(precision)
        return f"Number(length={net_type.length}, signed={net_type.signed}, precision={precision})({expression})", precision

    def get_expression(self, depth: int) -> Tuple[str, int]:
        """
        Returns an expression and its precision
        """
        if depth == 0:
            return self.get_input()
        depth -= 1
        kind = self.rnd.choices(("bitwise", "invert", "arithmetic", "compare", "shift", "cast", "concat", "select", "abs", "slice"), (6, 2, 8, 3, 2, 4, 1, 3, 2, 1))[0]
        first, precision = self.get_expression(depth)
        if kind == "abs":
            return f"abs({first})", precision
        if kind == "slice":
            return f"concat({first})[0]", 0 # Numbers with nothing but fractional bits have no bit 0, but their bit-pattern does
        if kind == "invert":
            return f"{self.rnd.choice('~~-')}({first})", precision
        if kind == "shift":
            return f"({first} {self.rnd.choice(('>>', '<<'))} {self.rnd.choice(('s.n', '1'))})", precision
        if kind == "cast":
            return self.get_cast(first, self.rnd.randint(0, 3))

        second, second_precision = self.get_expression(depth)
        if kind == "concat":
            return f"concat({first}, {second})", 0 # It works on the bits
        if kind == "bitwise":
            if second_precision != precision:
                second, _ = self.get_cast(second, precision)
            if self.rnd.random() < 0.2:
                return f"{self.rnd.choice(('nand_gate', 'nor_gate'))}({first}, {second})", precision
            return f"({first} {self.rnd.choice('&|^')} {second})", precision
        if self.rnd.random() < 0.3:
            second, second_precision = str(self.rnd.randint(-9, 20)), 0 # Expressions can't have float constants
        if self.rnd.random() < 0.5:
            first, second, precision, second_precision = second, first, second_precision, precision
        if kind == "compare":
            return f"({first} {self.rnd.choice(('<', '<=', '>', '>=', '==', '!='))} {second})", 0
        if kind == "select":
            return get_random_select(self.rnd, f"{self.get_input()[0]} > 1", first, second), max(precision, second_precision)
        operator = self.rnd.choice("+-*")
        return f"({first} {operator} {second})", precision + second_precision if operator == "*" else max(precision, second_precision)

class RandomInner(Struct):
    i = S(3)
    f = Number(length=4, signed=False, precision=2)

class RandomOuter(Struct):
    u = U(4)
    inner = RandomInner
    f = Number(length=5, signed=True, precision=1)
    b = logic

RandomNumbers = Array(S(4), 3)
RandomStructs = Array(RandomInner, 2)

def make_composite(net_type: type, **members):
    """
    Returns a Wire of a composite type. The values of the members are cast to their types.
    """
    composite = Wire(net_type)
    for name, value in members.items():
        member = getattr(composite, name)
        member <<= value if member.is_composite() else cast(value, member.get_net_type())
    return composite

def to_wire(net_type: type, value):
    wire = Wire(net_type)
    wire <<= value
    return wire

class RandomCompositeExpressions(RandomFractionalExpressions):
    """
    The same with values that go through members of a Struct or elements of an Array
    """
    # The members of the composite types: their names, and their type if that's a composite, or their precision
    MEMBERS = {
        "RandomInner": {"i": 0, "f": 2},
        "RandomOuter": {"u": 0, "inner": "RandomInner", "f": 1, "b": 0},
        "RandomNumbers": {"element_0": 0, "element_1": 0, "element_2": 0},
        "RandomStructs": {"element_0": "RandomInner", "element_1": "RandomInner"}
    }

    def get_composite(self, net_type: str, depth: int) -> str:
        """
        Returns a value of a composite type
        """
        kind = self.rnd.choice(("members", "cast", "select")) if depth > 0 else "cast"
        depth = max(depth - 1, 0)
        if kind == "cast":
            return f"explicit_adapt(U({net_type}.get_num_bits())({self.get_expression(depth)[0]}), {net_type})"
        if kind == "select":
            return get_random_select(self.rnd, f"{self.get_input()[0]} > 1", self.get_composite(net_type, depth), self.get_composite(net_type, depth))
        members = ", ".join(
            f"{name}={self.get_composite(member, depth) if isinstance(member, str) else self.get_expression(depth)[0]}"
            for name, member in self.MEMBERS[net_type].items()
        )
        return f"make_composite({net_type}, {members})"

    def get_expression(self, depth: int) -> Tuple[str, int]:
        if depth == 0 or self.rnd.random() < 0.6:
            return super().get_expression(depth)
        net_type = self.rnd.choice(tuple(self.MEMBERS))
        composite = self.get_composite(net_type, depth - 1)
        if self.rnd.random() < 0.3:
            return f"explicit_adapt({composite}, U({net_type}.get_num_bits()))", 0
        composite = f"to_wire({net_type}, {composite})"
        while isinstance(net_type, str):
            name, net_type = self.rnd.choice(tuple(self.MEMBERS[net_type].items()))
            composite += f"[{name[-1]}]" if name.startswith("element_") else f".{name}"
        return composite, net_type

class RandomSequentialExpressions(RandomCompositeExpressions):
    """
    The same with registers and latches between the operations. There are registers with feedback as well: expressions can use their
    values (s.p and s.q) just like the inputs.

    Only things that work the same way in every simulator are allowed: nothing can depend on the order of simultaneous events. That's why
    all latches are open at the same time, and why the data, the controls and the clock never change together (see 'get_vectors').
    """
    WARM_UP_CYCLES = 10 # All registers have a known value after this many: it's more than the number of registers in series

    def __init__(self, seed: int):
        super().__init__(seed)
        self.data_inputs = dict(self.inputs)
        self.inputs.update({"clk": logic, "r": logic, "en": logic})
        self.registers = {} # The type and the value for each register with feedback
        self.register_types = {name: self.get_type_name(self.rnd.randint(0, 2)) for name in "pq"}
        self.readable = "abc"
        # These would never get a known value, if their reset or their reset value could depend on their own value
        reset_values = {name: f"{net_type}({self.get_expression(2)[0]})" for name, net_type in self.register_types.items()}
        self.readable = "abcpq"
        for name, net_type in self.register_types.items():
            value, reset_value = f"{net_type}({self.get_expression(2)[0]})", reset_values[name]
            reset_value = self.rnd.choice(("", f", reset_value_port={reset_value}"))
            enable = self.rnd.choice(("", f", clock_en={self.get_control('en')}"))
            self.registers[name] = net_type, f"{self.rnd.choice(('Reg', 'NegReg'))}({value}, reset_port=s.r{reset_value}{enable})"

    def get_type_name(self, precision: int) -> str:
        net_type = self.get_type(precision)
        return f"Number(length={net_type.length}, signed={net_type.signed}, precision={precision})"

    def get_input(self) -> Tuple[str, int]:
        name = self.rnd.choice(self.readable)
        return f"s.{name}", (self.inputs[name] if name in self.inputs else eval(self.register_types[name])).precision

    def get_control(self, name: str) -> str:
        """
        Returns an expression for an enable or a reset. The enables are always active if the input is.
        """
        condition = f"({self.get_input()[0]} > 1)"
        return self.rnd.choice((f"s.{name}", f"(s.{name} | {condition})") + ((f"(s.{name} & {condition})", ) if name == "r" else ()))

    def get_stored(self, value: str, reset_value: str) -> str:
        """
        Returns the output of a register or a latch
        """
        kind = self.rnd.choice(("Reg", "Reg", "NegReg", "LatchReg", "HighLatch", "LowLatch"))
        is_latch = kind.endswith("Latch")
        ports = [value]
        if is_latch:
            ports.append(f"latch_port={'s.en' if kind == 'HighLatch' else '~s.en'}")
        elif kind == "LatchReg" or self.rnd.random() < 0.5:
            ports.append(f"{'enable' if kind == 'LatchReg' else 'clock_en'}={self.get_control('en')}")
        if self.rnd.random() < 0.6:
            ports.append(f"reset_port={'s.r' if is_latch else self.get_control('r')}")
            if self.rnd.random() < 0.6:
                ports.append(f"reset_value_port={reset_value}")
        return f"{kind}({', '.join(ports)})"

    def get_composite(self, net_type: str, depth: int) -> str:
        if depth == 0 or self.rnd.random() < 0.6:
            return super().get_composite(net_type, depth)
        return self.get_stored(super().get_composite(net_type, depth - 1), super().get_composite(net_type, depth - 1))

    def get_expression(self, depth: int) -> Tuple[str, int]:
        if depth == 0 or self.rnd.random() < 0.6:
            return super().get_expression(depth)
        value, precision = super().get_expression(depth - 1)
        # The reset value has to fit into the type of the value
        net_type = self.get_type_name(precision)
        reset_value = f"{net_type}({super().get_expression(depth - 1)[0]})"
        if self.rnd.random() < 0.3:
            limits = eval(net_type)
            reset_value = str(self.rnd.randint(math.ceil(limits.min_val), math.floor(limits.max_val)))
        return self.get_stored(f"{net_type}({value})", reset_value), precision

    def get_vectors(self) -> list:
        """
        Returns the values of the inputs for each step. Only one of the data, the controls and the clock changes at a time.
        """
        data = make_vectors(self.data_inputs)
        step = {**data[0], "clk": 0, "r": 1, "en": 1}
        vectors = []
        for idx in range(self.WARM_UP_CYCLES * 2 + len(data)):
            step = {**step, **data[idx % len(data)]}
            vectors.append(step)
            if idx >= self.WARM_UP_CYCLES * 2:
                step = {**step, "r": int(self.rnd.random() < 0.15), "en": int(self.rnd.random() < 0.5)}
                vectors.append(step)
            step = {**step, "clk": 1 - step["clk"]}
            vectors.append(step)
        return vectors

class RandomState(enum.Enum):
    zero = 0
    one = 1
    two = 2
    three = 3

class RandomSignedState(enum.Enum):
    zero = 0
    one = 1
    minus_two = -2
    minus_one = -1

class RandomStateStruct(Struct):
    state = EnumNet(RandomState)
    number = S(3)
    signed_state = EnumNet(RandomSignedState)

def make_state_struct(state, number, signed_state):
    value = Wire(RandomStateStruct)
    value.state <<= state
    value.number <<= number
    value.signed_state <<= signed_state
    return value

class ImplicitPorts(GenericModule):
    """
    Converts a value implicitly at its input, and then again at its output
    """
    i = Input()
    o = Output()
    def construct(self, input_type, output_type):
        self.i.set_net_type(input_type)
        self.o.set_net_type(output_type)
    def body(self):
        self.o <<= self.i

class RandomConversions(RandomSequentialExpressions):
    """
    The same with implicit conversions, and with enums
    """
    # The type with the same values as the enum
    ENUMS = {"RandomState": "U(2)", "RandomSignedState": "S(2)"}

    def get_wider_type(self, net_type: str) -> str:
        """
        Returns a type that values of 'net_type' can be implicitly converted to: only the integer part has to fit, the precision can be different
        """
        net_type = eval(net_type)
        signed = net_type.signed or self.rnd.random() < 0.5
        precision = self.rnd.randint(0, 3)
        int_length = net_type.length - net_type.precision + (1 if signed and not net_type.signed else 0) + self.rnd.randint(0, 3)
        return f"Number(length={max(int_length + precision, 1)}, signed={signed}, precision={precision})"

    def get_converted(self, value: str, net_type: str) -> Tuple[str, int]:
        """
        Returns a value of type 'net_type' after one or two implicit conversions
        """
        wider_type = self.get_wider_type(net_type)
        if self.rnd.random() < 0.5:
            return f"to_wire({wider_type}, {value})", eval(wider_type).precision
        output_type = self.get_wider_type(wider_type)
        return f"ImplicitPorts({wider_type}, {output_type})({value})", eval(output_type).precision

    def get_struct_from_number(self, net_type: str, depth: int) -> str:
        number_type = f"U({self.rnd.randint(1, 7)})" # Both structs have 7 bits
        value = f"{number_type}({self.get_expression(depth)[0]})"
        return self.rnd.choice((f"to_wire({net_type}, {value})", f"ImplicitPorts({number_type}, {net_type})({value})"))

    def get_enum_number(self, net_type: str, depth: int) -> str:
        """
        Returns a number for a cast to an enum. It's never one that's always 0, such as the integer part of a number that has nothing but
        fractional bits: Icarus calculates those during compilation, and then complains about a missing cast.
        """
        value, _ = self.get_input()
        input_type = eval(self.register_types[value[-1]]) if value[-1] in self.register_types else self.inputs[value[-1]]
        if input_type.length > input_type.precision and self.rnd.random() < 0.5:
            return f"{net_type}({value})"
        return f"{net_type}({net_type}({self.get_expression(depth)[0]}) ^ s.n)"

    def get_enum(self, name: str, depth: int) -> str:
        kind = self.rnd.choice(("cast", "constant", "select", "stored", "member")) if depth > 0 else "cast"
        depth = max(depth - 1, 0)
        if kind == "constant":
            return f"{name}.{self.rnd.choice(tuple(globals()[name])).name}"
        if kind == "select":
            return get_random_select(self.rnd, f"{self.get_input()[0]} > 1", self.get_enum(name, depth), self.get_enum(name, depth))
        if kind == "member":
            return self.get_state_struct(depth) + (".state" if name == "RandomState" else ".signed_state")
        value = f"EnumNet({name})({self.get_enum_number(self.ENUMS[name], depth)})"
        return self.get_stored(value, self.get_enum(name, depth)) if kind == "stored" else value

    def get_state_struct(self, depth: int) -> str:
        def get_value(depth: int) -> str:
            state, signed_state = (self.get_enum(name, depth) for name in self.ENUMS)
            return f"make_state_struct({state}, S(3)({self.get_expression(depth)[0]}), {signed_state})"

        kind = self.rnd.choice(("value", "stored", "number")) if depth > 0 else "value"
        depth = max(depth - 1, 0)
        if kind == "stored":
            return f"to_wire(RandomStateStruct, {self.get_stored(get_value(depth), get_value(depth))})"
        if kind == "number":
            return self.get_struct_from_number("RandomStateStruct", depth)
        return get_value(depth)

    def get_expression(self, depth: int) -> Tuple[str, int]:
        if depth == 0 or self.rnd.random() < 0.5:
            return super().get_expression(depth)
        depth -= 1
        kind = self.rnd.choice(("number", "number", "struct", "member", "enum", "enum"))
        if kind == "number":
            net_type = self.get_type_name(self.rnd.randint(0, 3))
            return self.get_converted(f"{net_type}({self.get_expression(depth)[0]})", net_type)
        if kind == "struct":
            member, precision = self.rnd.choice(tuple(self.MEMBERS["RandomInner"].items()))
            return f"{self.get_struct_from_number('RandomInner', depth)}.{member}", precision
        if kind == "member":
            return f"{self.get_state_struct(depth)}.number", 0

        name = self.rnd.choice(tuple(self.ENUMS))
        value = self.get_enum(name, depth)
        if value.startswith(f"{name}."):
            value = f"to_wire(EnumNet({name}), {value})" # Python can't do anything with the constant on its own
        kind = self.rnd.choice(("compare", "convert", "add", "concat", "select", "invert"))
        if kind == "compare":
            return f"({value} {self.rnd.choice(('==', '!='))} {self.get_enum(name, depth)})", 0
        if kind == "convert":
            return self.get_converted(value, self.ENUMS[name])
        if kind == "invert":
            return f"~({value})", 0
        other, precision = self.get_expression(depth)
        if kind == "add":
            return f"({value} {self.rnd.choice('+-*')} {other})", precision
        if kind == "concat":
            return f"concat({value}, {other})", 0
        return get_random_select(self.rnd, f"{self.get_input()[0]} > 1", value, other), precision

def compare_expressions(
    name: str, inputs: Dict[str, type], expressions: Dict[str, str],
    vectors: Optional[list] = None, registers: Optional[Dict[str, Tuple[str, str]]] = None, first_vector: int = 0,
    support_enum: bool = False
) -> None:
    """
    Compares the values of expressions (as Python code, by the name of an output). Their inputs are the attributes of 's'. The type and
    the value of 'registers' are Python code as well. These are attributes of 's' too. Results before 'first_vector' are ignored.
    """
    registers = registers or {}
    def body(self):
        for register, (net_type, _) in registers.items():
            setattr(self, register, Wire(eval(net_type)))
        for output, expression in (*expressions.items(), *((register, value) for register, (_, value) in registers.items())):
            port = getattr(self, output)
            port <<= eval(expression, globals(), {"s": self})

    work_dir = OUTPUT_DIR / name
    work_dir.mkdir(parents=True, exist_ok=True)
    dut = make_dut(name, inputs, tuple(expressions), body)
    vectors = vectors or make_vectors(inputs)
    expected, widths = simulate_silicon(dut, inputs, tuple(expressions), vectors, work_dir)
    got, sv_file = simulate_verilog(dut, inputs, tuple(expressions), vectors, widths, work_dir, support_enum)

    assert len(got) == len(expected) == len(vectors)
    differences = []
    for output, expression in expressions.items():
        mask = (1 << widths[output]) - 1
        for idx, (vector, silicon_values, verilog_values) in enumerate(zip(vectors, expected, got)):
            if idx < first_vector:
                continue
            assert silicon_values[output] is not None, f"{output} = {expression} is X for {vector} (step {idx})"
            if silicon_values[output] & mask != verilog_values[output]:
                differences.append(f"{output} = {expression}\n    step {idx}, {vector}: Silicon {silicon_values[output] & mask}, Verilog {verilog_values[output]}")
                break
    types = ", ".join(f"{name}: {net_type.__name__}" for name, net_type in inputs.items())
    types += "".join(f"\n{register}: {net_type} = {value}" for register, (net_type, value) in registers.items())
    assert not differences, f"{len(differences)} expressions differ (see {sv_file}) with {types}:\n" + "\n".join(differences)

# These are for the combinations that nobody thinks of. If they find a difference, add the expression as a case above, so that it stays
# covered if these ones change.
@requires_iverilog
@pytest.mark.parametrize("seed", range(30))
def test_random_expressions(seed: int):
    generator = RandomExpressions(seed)
    expressions = {f"o{idx}": generator.get_expression(1 + idx % 3) for idx in range(30)}
    compare_expressions(f"random_expressions_{seed}", generator.inputs, expressions)

@requires_iverilog
@pytest.mark.parametrize("seed", range(30))
def test_random_fractional_expressions(seed: int):
    generator = RandomFractionalExpressions(seed)
    expressions = {f"o{idx}": generator.get_expression(1 + idx % 3)[0] for idx in range(30)}
    compare_expressions(f"random_fractional_expressions_{seed}", generator.inputs, expressions)

@requires_iverilog
@pytest.mark.parametrize("seed", range(30))
def test_random_composite_expressions(seed: int):
    generator = RandomCompositeExpressions(seed)
    expressions = {f"o{idx}": generator.get_expression(2 + idx % 2)[0] for idx in range(20)}
    compare_expressions(f"random_composite_expressions_{seed}", generator.inputs, expressions)

@requires_iverilog
@pytest.mark.parametrize("seed", range(30))
def test_random_sequential_expressions(seed: int):
    generator = RandomSequentialExpressions(seed)
    expressions = {f"o{idx}": generator.get_expression(2 + idx % 2)[0] for idx in range(20)}
    expressions.update({"o_p": "s.p", "o_q": "s.q"})
    warm_up_steps = generator.WARM_UP_CYCLES * 4
    compare_expressions(f"random_sequential_expressions_{seed}", generator.inputs, expressions, generator.get_vectors(), generator.registers, warm_up_steps)

@requires_iverilog
@pytest.mark.parametrize("seed", range(30))
def test_random_conversions(seed: int):
    generator = RandomConversions(seed)
    expressions = {f"o{idx}": generator.get_expression(2 + idx % 2)[0] for idx in range(20)}
    warm_up_steps = generator.WARM_UP_CYCLES * 4
    compare_expressions(
        f"random_conversions_{seed}", generator.inputs, expressions, generator.get_vectors(), generator.registers, warm_up_steps, support_enum=seed % 2 == 1
    )


@requires_iverilog
@pytest.mark.parametrize("precision", [0, 2, 3, 4])
def test_fractional_reset_value(precision):
    """The reset value of a register can have a different precision than the register itself"""
    value = 1.5 if precision > 0 else 1
    reset_type = Number(length=precision + 2, signed=False, precision=precision)

    class ResetTop(Module):
        clk = ClkPort()
        rst = RstPort()
        d = Input(F53)
        r = Input(reset_type)
        q = Output(F53)

        def body(self):
            self.q <<= Reg(self.d, reset_value_port=self.r)

    work_dir = OUTPUT_DIR / f"fractional_reset_value_{precision}"
    work_dir.mkdir(parents=True, exist_ok=True)

    silicon_results = []
    class SimTop(ResetTop):
        def simulate(self):
            for rst in (1, 0):
                self.clk <<= 0
                self.rst <<= rst
                self.d <<= 2.625
                self.r <<= value
                yield 10
                self.clk <<= 1
                yield 10
                silicon_results.append(raw_bits(self.q.sim_value, 3))

    with Netlist().elaborate() as netlist:
        SimTop()
    netlist.simulate(str(work_dir / "ResetTop.vcd"))

    sv_file = work_dir / "ResetTop.sv"
    with Netlist().elaborate() as netlist:
        ResetTop()
    netlist.generate(SystemVerilog(), file_names=str(sv_file))
    lines = ["module tb;", f"  logic clk, rst; logic [4:0] d, q; logic [{precision + 1}:0] r;"]
    lines += ["  ResetTop dut(.clk(clk), .rst(rst), .d(d), .r(r), .q(q));", "  initial begin"]
    for rst in (1, 0):
        lines.append(f"    clk = 0; rst = {rst}; d = 5'd21; r = {raw_bits(value, precision)}; #10; clk = 1; #10;")
        lines.append('    $display("%0d", q);')
    lines += ["  end", "endmodule"]
    tb_file = work_dir / "ResetTop_tb.sv"
    tb_file.write_text("\n".join(lines) + "\n")
    vvp_file = work_dir / "ResetTop.vvp"
    subprocess.run(["iverilog", "-g2012", "-o", str(vvp_file), str(tb_file), str(sv_file)], check=True)
    output = subprocess.run(["vvp", "-n", str(vvp_file)], capture_output=True, text=True, check=True).stdout

    expected = [raw_bits(value, 3), 21]
    assert silicon_results == expected
    assert [int(l) for l in output.split()] == expected


class DefaultWithoutZero(enum.Enum):
    second = 2
    first = 1
class DefaultNotZero(enum.Enum):
    one = 1
    zero = 0


@requires_iverilog
@pytest.mark.parametrize("kind", ("reg", "latch"))
@pytest.mark.parametrize("net_type, expected", (
    (U(4), 0),
    (S(4), 0),
    (Number(min_val=5, max_val=10), 5),
    (Number(min_val=-3, max_val=10), 0),
    (Number(min_val=-7, max_val=-2), -2),
    (Number(min_val=2, max_val=3, precision=2), 2),
    (Number(min_val=-3, max_val=-2, precision=2), -2),
    (EnumNet(DefaultWithoutZero), 2),
    (EnumNet(DefaultNotZero), 1),
), ids=lambda param: None if isinstance(param, int) else param.get_type_name())
def test_default_reset_value(kind: str, net_type, expected: int):
    """
    Without a reset value, registers and latches get reset to 0, or if their type can't represent that, to the value closest
    to it. For enums, it's the first member.
    """
    class ResetTop(Module):
        clk = ClkPort()
        rst = RstPort()
        d = Input(net_type)
        q = Output(net_type)

        def body(self):
            if kind == "reg":
                self.q <<= Reg(self.d)
            else:
                self.q <<= HighLatch(self.d, latch_port=self.clk)

    type_name = net_type.get_type_name().replace(":", "_")
    work_dir = OUTPUT_DIR / f"default_reset_value_{kind}_{type_name}"
    work_dir.mkdir(parents=True, exist_ok=True)

    silicon_results = []
    class SimTop(ResetTop):
        def simulate(self):
            self.clk <<= 0
            self.rst <<= 1
            yield 10
            self.clk <<= 1
            yield 10
            silicon_results.append(float(self.q.sim_value))

    with Netlist().elaborate() as netlist:
        SimTop()
    netlist.simulate(str(work_dir / "ResetTop.vcd"))

    sv_file = work_dir / "ResetTop.sv"
    with Netlist().elaborate() as netlist:
        ResetTop()
    netlist.generate(SystemVerilog(), file_names=str(sv_file))
    tb_file = work_dir / "ResetTop_tb.sv"
    tb_file.write_text(f"""module tb;
  logic clk, rst; logic [{net_type.length - 1}:0] d; wire {"signed" if net_type.signed else ""} [{net_type.length - 1}:0] q;
  ResetTop dut(.clk(clk), .rst(rst), .d(d), .q(q));
  initial begin
    clk = 0; rst = 1; #10; clk = 1; #10;
    $display("%0d", q);
  end
endmodule
""")
    vvp_file = work_dir / "ResetTop.vvp"
    subprocess.run(["iverilog", "-g2012", "-o", str(vvp_file), str(tb_file), str(sv_file)], check=True)
    output = subprocess.run(["vvp", "-n", str(vvp_file)], capture_output=True, text=True, check=True).stdout

    assert silicon_results == [expected]
    assert int(output) == expected << net_type.precision


@requires_iverilog
def test_latch_with_inverted_enable():
    """
    A latch whose enable is an expression ('~en'). It used to be generated as 'if ((~en) == 1)', which is never true:
    '==' evaluates '~en' at 32 bits.
    """
    class LatchTop(Module):
        d = Input(Unsigned(4))
        en = Input(logic)
        q = Output(Unsigned(4))

        def body(self):
            latch = HighLatch()
            latch.input_port <<= self.d
            latch.latch_port <<= ~self.en
            self.q <<= latch.output_port

    work_dir = OUTPUT_DIR / "latch_with_inverted_enable"
    work_dir.mkdir(parents=True, exist_ok=True)
    sv_file = work_dir / "LatchTop.sv"
    with Netlist().elaborate() as netlist:
        LatchTop()
    netlist.generate(SystemVerilog(), file_names=str(sv_file))

    # (d, en) -> expected q: transparent while en is low, holding while it's high
    steps = [(3, 0, 3), (5, 0, 5), (5, 1, 5), (9, 1, 5), (12, 1, 5), (12, 0, 12), (7, 0, 7), (7, 1, 7), (1, 1, 7)]
    lines = ["module tb;", "  logic [3:0] d; logic en; logic [3:0] q;", "  LatchTop dut(.d(d), .en(en), .q(q));", "  initial begin"]
    for d, en, _ in steps:
        lines += [f"    en = 1'b{en}; #1; d = 4'd{d}; #1;", '    $display("%0d", q);']
    lines += ["  end", "endmodule"]
    tb_file = work_dir / "LatchTop_tb.sv"
    tb_file.write_text("\n".join(lines) + "\n")
    vvp_file = work_dir / "LatchTop.vvp"
    result = subprocess.run(["iverilog", "-g2012", "-o", str(vvp_file), str(tb_file), str(sv_file)], capture_output=True, text=True)
    assert result.returncode == 0, result.stdout + result.stderr
    out = [l for l in subprocess.run(["vvp", "-n", str(vvp_file)], capture_output=True, text=True).stdout.splitlines() if l and not l.startswith("VCD")]
    assert [int(x) for x in out] == [q for _, _, q in steps]


@requires_iverilog
@pytest.mark.parametrize("reset_value", (None, 9))
def test_cdc_reg(reset_value):
    def body(s):
        s.sync = CdcReg(stages=3)
        s.sync.input_port <<= s.a
        if reset_value is not None:
            s.sync.reset_value_port <<= reset_value
        s.o <<= s.sync.output_port
    inputs = {"clk": logic, "rst": logic, "a": U(4)}
    rnd = random.Random(1)
    vectors = []
    for cycle in range(100):
        # Changing the data together with the clock would be a race
        values = {"rst": int(cycle < 4 or 40 <= cycle < 44), "a": rnd.randint(0, 15)}
        vectors += [{"clk": 0, **values}, {"clk": 1, **values}]
    name = f"cdc_reg_{reset_value}"
    work_dir = OUTPUT_DIR / name
    work_dir.mkdir(parents=True, exist_ok=True)
    dut = make_dut(name, inputs, ("o", ), body)
    silicon_results, widths = simulate_silicon(dut, inputs, ("o", ), vectors, work_dir)
    verilog_results, _ = simulate_verilog(dut, inputs, ("o", ), vectors, widths, work_dir)
    assert silicon_results[2:] == verilog_results[2:]
    assert len({row["o"] for row in silicon_results[2:]}) == 16

@requires_iverilog
@pytest.mark.parametrize("directions", (("increment", ), ("decrement", ), ("increment", "decrement")))
@pytest.mark.parametrize("length", (1, 2, 5))
def test_cdc_counter(length, directions):
    def body(s):
        counter = CdcCounter(length)
        counter.input_clock_port <<= s.clk_a
        counter.input_reset_port <<= s.rst
        counter.output_clock_port <<= s.clk_b
        counter.output_reset_port <<= s.rst
        for direction in directions:
            port = getattr(counter, direction)
            port <<= getattr(s, direction)
        s.input_count <<= counter.input_count
        s.next_input_count <<= counter.next_input_count
        s.output_count <<= counter.output_count
    inputs = {"clk_a": logic, "clk_b": logic, "rst": logic, **{direction: logic for direction in directions}}
    outputs = ("input_count", "next_input_count", "output_count")
    rnd = random.Random(1)
    values = {name: 0 for name in inputs}
    values["rst"] = 1
    vectors = [dict(values)]
    for idx in range(600):
        # The clocks change one at a time in a random order, and everything else in between
        clock = ("clk_a", "clk_b")[idx % 2] if idx < 12 else rnd.choice(("clk_a", "clk_b"))
        values[clock] ^= 1
        vectors.append(dict(values))
        if idx >= 12:
            values["rst"] = 0
            values.update({direction: int(rnd.random() < 0.7) for direction in directions})
            vectors.append(dict(values))
    name = f"cdc_counter_{length}_{'_'.join(directions)}"
    work_dir = OUTPUT_DIR / name
    work_dir.mkdir(parents=True, exist_ok=True)
    dut = make_dut(name, inputs, outputs, body)
    silicon_results, widths = simulate_silicon(dut, inputs, outputs, vectors, work_dir)
    verilog_results, _ = simulate_verilog(dut, inputs, outputs, vectors, widths, work_dir)
    assert silicon_results[12:] == verilog_results[12:]
    for output in outputs:
        values = {row[output] for row in silicon_results[12:]}
        assert None not in values and len(values) > 1

class _OptionalReset(Module):
    clk = ClkPort()
    rst = RstPort()
    i = Input(U(4))
    o = Output(U(4))
    def body(self):
        self.o <<= Reg(self.i)

@requires_iverilog
@pytest.mark.parametrize("with_reset_first", (True, False))
def test_optional_reset(with_reset_first: bool):
    """
    Only one of two instances has its reset connected
    """
    def body(s):
        s.first = _OptionalReset()
        s.second = _OptionalReset()
        s.first.i <<= s.a
        s.second.i <<= s.a
        if with_reset_first:
            s.first.rst <<= s.clear
        else:
            s.second.rst <<= s.clear
        s.o1 <<= s.first.o
        s.o2 <<= s.second.o
    inputs = {"clk": logic, "clear": logic, "a": U(4)}
    outputs = ("o1", "o2")
    vectors = []
    for cycle in range(20):
        values = {"clear": cycle // 3 % 2, "a": cycle % 15 + 1}
        vectors += [{"clk": 0, **values}, {"clk": 1, **values}]
    name = f"optional_reset_{with_reset_first}"
    work_dir = OUTPUT_DIR / name
    work_dir.mkdir(parents=True, exist_ok=True)
    dut = make_dut(name, inputs, outputs, body)
    silicon_results, widths = simulate_silicon(dut, inputs, outputs, vectors, work_dir)
    verilog_results, _ = simulate_verilog(dut, inputs, outputs, vectors, widths, work_dir)
    assert silicon_results[2:] == verilog_results[2:]
    zeros = {output: any(row[output] == 0 for row in silicon_results[2:]) for output in outputs}
    assert zeros == {"o1": with_reset_first, "o2": not with_reset_first}

class _OptionalPair(Struct):
    x = U(4)
    y = logic

class _OptionalLeaf(Module):
    i = Input(U(4))
    en = Input(logic, can_be_deleted=True)
    pair = Input(_OptionalPair, can_be_deleted=True)
    offset = Input(U(4), default_value=3)
    o = Output(U(4))
    def body(self):
        value = (self.i + self.offset)[3:0]
        if self.en.has_driver():
            value = Select(self.en, 0, value)
        if self.pair.has_driver():
            value = value ^ self.pair.x
        self.o <<= value

class _OptionalMiddle(Module):
    """
    Passes its optional inputs on to others, without looking if they are connected
    """
    clk = ClkPort()
    i = Input(U(4))
    reset = Input(logic, can_be_deleted=True) # The register finds this one by its name
    en = Input(logic, can_be_deleted=True)
    pair = Input(_OptionalPair, can_be_deleted=True)
    offset = Input(U(4), can_be_deleted=True) # This one goes to an input with a default value
    o = Output(U(4))
    def body(self):
        self.leaf = _OptionalLeaf()
        self.leaf.offset <<= self.offset
        self.leaf.i <<= self.i
        self.leaf.en <<= self.en
        self.leaf.pair <<= self.pair
        self.o <<= Reg(self.leaf.o)

class _OptionalOuter(Module):
    clk = ClkPort()
    i = Input(U(4))
    reset = Input(logic, can_be_deleted=True)
    en = Input(logic, can_be_deleted=True)
    pair = Input(_OptionalPair, can_be_deleted=True)
    offset = Input(U(4), can_be_deleted=True)
    o = Output(U(4))
    def body(self):
        self.middle = _OptionalMiddle()
        self.middle.offset <<= self.offset
        self.middle.i <<= self.i
        self.middle.reset <<= self.reset
        self.middle.en <<= self.en
        self.middle.pair <<= self.pair
        self.o <<= self.middle.o

@requires_iverilog
@pytest.mark.parametrize("module_class", (_OptionalMiddle, _OptionalOuter))
@pytest.mark.parametrize("connected", ((), ("reset", ), ("en", ), ("pair", ), ("offset", ), ("reset", "en", "pair", "offset")))
def test_optional_input_passed_on(connected, module_class):
    """
    An optional input that's connected to an unconnected optional input of the enclosing module isn't connected either
    """
    def body(s):
        s.dut = module_class()
        s.dut.i <<= s.a
        if "reset" in connected:
            s.dut.reset <<= s.clear
        if "en" in connected:
            s.dut.en <<= s.en
        if "pair" in connected:
            s.dut.pair.x <<= s.x
            s.dut.pair.y <<= s.en
        if "offset" in connected:
            s.dut.offset <<= s.x
        s.o <<= s.dut.o
    inputs = {"clk": logic, "clear": logic, "en": logic, "a": U(4), "x": U(4)}
    rnd = random.Random(1)
    vectors = []
    expected = []
    for cycle in range(60):
        values = {"clear": rnd.randint(0, 1), "en": rnd.randint(0, 1), "a": rnd.randint(0, 15), "x": rnd.randint(0, 15)}
        vectors += [{"clk": 0, **values}, {"clk": 1, **values}]
        value = (values["a"] + (values["x"] if "offset" in connected else 3)) % 16
        value = 0 if "en" in connected and not values["en"] else value
        value ^= values["x"] if "pair" in connected else 0
        expected.append(0 if "reset" in connected and values["clear"] else value)
    name = f"optional_{module_class.__name__}_{'_'.join(connected)}"
    work_dir = OUTPUT_DIR / name
    work_dir.mkdir(parents=True, exist_ok=True)
    dut = make_dut(name, inputs, ("o", ), body)
    silicon_results, widths = simulate_silicon(dut, inputs, ("o", ), vectors, work_dir)
    verilog_results, _ = simulate_verilog(dut, inputs, ("o", ), vectors, widths, work_dir)
    assert [row["o"] for row in silicon_results[1::2]] == expected
    assert [row["o"] for row in verilog_results[1::2]] == expected

class _ConfigurableData(ReadyValid):
    data = U(4)

class _Configurable(Module):
    """
    A module that gets configured by calling a method on it, the same way as FSM does
    """
    a = Input(U(4))
    b = Input(U(4))
    c = Input(U(4))
    o = Output(U(4))
    def construct(self):
        self._config = []
    def configure(self, value: str) -> Module:
        self._config.append(value)
        return self

class _SelectInput(_Configurable):
    def body(self):
        self.o <<= getattr(self, self._config[0]) ^ self.c

class _PassThrough(_Configurable):
    def body(self):
        self.o <<= getattr(self, self._config[0])

class _InternalWiring(_Configurable):
    def body(self):
        sums = {"a": (self.a + self.b)[3:0], "b": (self.a + self.c)[3:0]}
        first = sums.pop(self._config[0])
        self.o <<= first ^ (sums.popitem()[1] & self.b)

class _PartialAssignment(_Configurable):
    def body(self):
        value = Wire(U(4))
        value[1:0] <<= getattr(self, self._config[0])[1:0]
        value[3:2] <<= self.c[1:0]
        self.o <<= value

class _Interfaces(_Configurable):
    def body(self):
        self.streams = Wire(_ConfigurableData), Wire(_ConfigurableData)
        for stream, data in zip(self.streams, (self.a, self.b)):
            stream.valid <<= self.c[0]
            stream.data <<= data
        self.pass_on = _PassInterface()
        self.pass_on.first <<= self.streams[self._config[0] == "b"]
        self.pass_on.second <<= self.streams[self._config[0] == "a"]
        self.o <<= self.pass_on.o

class _PassInterface(Module):
    first = Input(_ConfigurableData)
    second = Input(_ConfigurableData)
    o = Output(U(4))
    def body(self):
        self.first.ready <<= self.second.valid
        self.second.ready <<= self.first.valid
        self.o <<= Select(self.first.valid, self.second.data, self.first.data)

@requires_iverilog
@pytest.mark.parametrize("module_class", (_SelectInput, _PassThrough, _InternalWiring, _PartialAssignment, _Interfaces))
def test_different_wiring(module_class):
    """
    Instances with the same parts can only share a module if these are connected in the same way
    """
    def body(s):
        s.first = module_class().configure("a")
        s.second = module_class().configure("b")
        s.third = module_class().configure("a")
        for name, output in (("first", "o1"), ("second", "o2"), ("third", "o3")):
            instance = getattr(s, name)
            for input in ("a", "b", "c"):
                port = getattr(instance, input)
                port <<= getattr(s, input)
            port = getattr(s, output)
            port <<= instance.o
            del instance
    inputs = {"a": U(4), "b": U(4), "c": U(4)}
    outputs = ("o1", "o2", "o3")
    rnd = random.Random(1)
    vectors = [{name: rnd.randint(0, 15) for name in inputs} for _ in range(50)]
    name = f"wiring{module_class.__name__}"
    work_dir = OUTPUT_DIR / name
    work_dir.mkdir(parents=True, exist_ok=True)
    dut = make_dut(name, inputs, outputs, body)
    silicon_results, widths = simulate_silicon(dut, inputs, outputs, vectors, work_dir)
    verilog_results, _ = simulate_verilog(dut, inputs, outputs, vectors, widths, work_dir)
    assert silicon_results == verilog_results
    assert all(row["o1"] == row["o3"] for row in silicon_results) and any(row["o1"] != row["o2"] for row in silicon_results)
    # The first and the last one still share theirs
    rtl = "\n".join(path.read_text() for path in work_dir.glob("*.sv"))
    assert len(re.findall(rf"^module {module_class.__name__}(_\d+)? \(", rtl, re.MULTILINE)) == 2

class _UnconnectedUser(Module):
    a = Input(U(4))
    word = Input(U(4), can_be_deleted=True)
    pair = Input(_OptionalPair, can_be_deleted=True)
    choice = RstPort()
    o1 = Output(U(4))
    o2 = Output(U(4))
    o3 = Output(U(4))
    o4 = Output(U(4))
    def body(self):
        self.o1 <<= self.a & self.word # 0 where 'a' is 0
        self.o2 <<= self.a ^ self.pair.x
        self.o3 <<= Select(self.choice, self.a, ~self.a) # Never the same, or that would be the result in Verilog
        self.o4 <<= self.a

@requires_iverilog
@pytest.mark.parametrize("connected", (True, False))
def test_unconnected_input_used(connected: bool):
    """
    Optional inputs that are used without a driver are X
    """
    def body(s):
        s.user = _UnconnectedUser()
        s.user.a <<= s.a
        if connected:
            s.user.word <<= s.b
            s.user.pair.x <<= s.b
            s.user.pair.y <<= 0
            s.user.choice <<= s.b[0]
        for output in ("o1", "o2", "o3", "o4"):
            port = getattr(s, output)
            port <<= getattr(s.user, output)
    inputs = {"a": U(4), "b": U(4)}
    outputs = ("o1", "o2", "o3", "o4")
    vectors = [{"a": a, "b": 15 - a // 2} for a in range(16)]
    name = f"unconnected_{connected}"
    work_dir = OUTPUT_DIR / name
    work_dir.mkdir(parents=True, exist_ok=True)
    dut = make_dut(name, inputs, outputs, body)
    silicon_results, widths = simulate_silicon(dut, inputs, outputs, vectors, work_dir)
    verilog_results, _ = simulate_verilog(dut, inputs, outputs, vectors, widths, work_dir)
    assert silicon_results == verilog_results
    for output in ("o1", "o2", "o3"):
        assert (silicon_results[5][output] is None) == (not connected)
    assert [row["o4"] for row in verilog_results] == list(range(16))

class _OpenInputs(Module):
    clk = ClkPort()
    rst = RstPort()
    a = Input(U(4))
    b = Input(U(4))
    pair = Input(_OptionalPair)
    o1 = Output(U(4))
    o2 = Output(U(4))
    def body(self):
        self.o1 <<= Reg(self.a)
        self.o2 <<= self.b ^ self.pair.x

class _OpenInputsOuter(Module):
    clk = ClkPort()
    a = Input(U(4))
    b = Input(U(4))
    o1 = Output(U(4))
    o2 = Output(U(4))
    def body(self):
        self.inner = _OpenInputs()
        self.inner.a <<= self.a
        self.inner.b <<= self.b
        self.o1 <<= self.inner.o1
        self.o2 <<= self.inner.o2

@requires_iverilog
def test_open_inputs():
    """
    Nets without a driver don't get any assignments, and those of inputs that aren't in the generated code don't exist
    """
    def body(s):
        s.first = _OpenInputs()
        s.first.a <<= s.a
        s.open_net = s.first.b # Gives another name to it
        s.second = _OpenInputsOuter()
        s.second.a <<= s.a
        s.o1 <<= s.first.o1
        s.o2 <<= s.first.o2
        s.o3 <<= s.second.o1
        s.o4 <<= s.second.o2
        s.o5 <<= s.open_net
    inputs = {"clk": logic, "a": U(4)}
    outputs = ("o1", "o2", "o3", "o4", "o5")
    vectors = [{"clk": idx % 2, "a": idx // 2} for idx in range(32)]
    work_dir = OUTPUT_DIR / "open_inputs"
    work_dir.mkdir(parents=True, exist_ok=True)
    dut = make_dut("open_inputs", inputs, outputs, body)
    silicon_results, widths = simulate_silicon(dut, inputs, outputs, vectors, work_dir)
    verilog_results, _ = simulate_verilog(dut, inputs, outputs, vectors, widths, work_dir)
    assert silicon_results[1:] == verilog_results[1:]
    for idx, row in enumerate(silicon_results[1:], 1):
        assert row == {"o1": (idx - 1) // 2, "o2": None, "o3": (idx - 1) // 2, "o4": None, "o5": None}
    rtl = (work_dir / "open_inputs.sv").read_text()
    assert "first_rst" not in rtl

class FifoData(ReadyValid):
    data = U(8)

@requires_iverilog
@pytest.mark.parametrize("flag_logic", FifoFlagLogic)
@pytest.mark.parametrize("fifo_class", (Fifo, ZeroDelayFifo))
@pytest.mark.parametrize("depth", (3, 8, 10))
def test_fifo_flags(depth: int, fifo_class, flag_logic):
    def body(s):
        fifo = fifo_class(depth, almost_full=2, almost_empty=1, flag_logic=flag_logic)
        s.fifo_in = Wire(FifoData)
        s.fifo_out = Wire(FifoData)
        s.fifo_in.valid <<= s.valid
        s.fifo_in.data <<= s.data
        s.fifo_out.ready <<= s.ready
        fifo.input_port <<= s.fifo_in
        fifo.clear <<= s.clear
        s.fifo_out <<= fifo.output_port
        s.in_ready <<= s.fifo_in.ready
        s.out_valid <<= s.fifo_out.valid
        s.out_data <<= Select(s.fifo_out.valid, 0, s.fifo_out.data)
        s.almost_full <<= fifo.almost_full
        s.almost_empty <<= fifo.almost_empty

    inputs = {"clk": logic, "rst": logic, "clear": logic, "valid": logic, "data": U(8), "ready": logic}
    outputs = ("in_ready", "out_valid", "out_data", "almost_full", "almost_empty")
    rnd = random.Random(depth)
    vectors = []
    for cycle in range(300):
        valid_chance, ready_chance = ((0.9, 0.2), (0.2, 0.9))[(cycle // 30) % 2]
        values = {
            "rst": int(cycle < 2), "clear": int(rnd.random() < 0.02), "valid": int(rnd.random() < valid_chance), "data": cycle % 256,
            "ready": int(rnd.random() < ready_chance)
        }
        vectors += [{"clk": 0, **values}, {"clk": 1, **values}]
    name = f"{fifo_class.__name__}_flags_{depth}_{flag_logic.name}"
    work_dir = OUTPUT_DIR / name
    work_dir.mkdir(parents=True, exist_ok=True)
    dut = make_dut(name, inputs, outputs, body)
    silicon_results, widths = simulate_silicon(dut, inputs, outputs, vectors, work_dir)
    verilog_results, _ = simulate_verilog(dut, inputs, outputs, vectors, widths, work_dir)
    assert silicon_results[4:] == verilog_results[4:]
    for output in outputs:
        assert len({row[output] for row in silicon_results[4:]}) > 1, f"{output} never changes"

@requires_iverilog
@pytest.mark.parametrize("depth, sync_stages", ((2, 2), (8, 2), (16, 3)))
@pytest.mark.parametrize("has_clear", (False, True))
def test_cdc_fifo(depth: int, sync_stages: int, has_clear: bool):
    def body(s):
        fifo = CdcFifo(depth, almost_full=1, almost_empty=1, sync_stages=sync_stages)
        fifo.input_clock_port <<= s.clk_a
        fifo.input_reset_port <<= s.rst
        fifo.output_clock_port <<= s.clk_b
        fifo.output_reset_port <<= s.rst
        if has_clear:
            fifo.clear <<= s.clear
        s.fifo_in = Wire(FifoData)
        s.fifo_out = Wire(FifoData)
        s.fifo_in.valid <<= s.valid
        s.fifo_in.data <<= s.data
        s.fifo_out.ready <<= s.ready
        fifo.input_port <<= s.fifo_in
        s.fifo_out <<= fifo.output_port
        s.in_ready <<= s.fifo_in.ready
        s.out_valid <<= s.fifo_out.valid
        s.out_data <<= Select(s.fifo_out.valid, 0, s.fifo_out.data)
        s.almost_full <<= fifo.almost_full
        s.almost_empty <<= fifo.almost_empty

    inputs = {"clk_a": logic, "clk_b": logic, "rst": logic, "valid": logic, "data": U(8), "ready": logic, "clear": logic}
    outputs = ("in_ready", "out_valid", "out_data", "almost_full", "almost_empty")
    rnd = random.Random(depth)
    values = {name: 0 for name in inputs}
    values["rst"] = 1
    vectors = [dict(values)]
    for idx in range(1600):
        # The clocks change one at a time in a random order, and everything else in between
        clock = ("clk_a", "clk_b")[idx % 2] if idx < 12 else rnd.choice(("clk_a", "clk_b"))
        values[clock] ^= 1
        vectors.append(dict(values))
        if idx >= 12:
            valid_chance, ready_chance = ((0.9, 0.2), (0.2, 0.9))[(idx // 200) % 2]
            values.update({"rst": 0, "valid": int(rnd.random() < valid_chance), "data": idx % 256, "ready": int(rnd.random() < ready_chance), "clear": int(rnd.random() < 0.01)})
            vectors.append(dict(values))
    name = f"cdc_fifo_{depth}_{sync_stages}_{has_clear}"
    work_dir = OUTPUT_DIR / name
    work_dir.mkdir(parents=True, exist_ok=True)
    dut = make_dut(name, inputs, outputs, body)
    silicon_results, widths = simulate_silicon(dut, inputs, outputs, vectors, work_dir)
    verilog_results, _ = simulate_verilog(dut, inputs, outputs, vectors, widths, work_dir)
    assert silicon_results[12:] == verilog_results[12:]
    for output in outputs:
        seen = {row[output] for row in silicon_results[12:]}
        assert None not in seen and len(seen) > 1, f"{output} is {seen}"


@requires_iverilog
@pytest.mark.parametrize("kind", ("number", "struct"))
def test_latch_reset_value_change(kind: str):
    """
    While reset is active, the output of a latch follows its reset value. Most steps change nothing else: a change
    of any other input would make the simulation look at the reset value as well.
    """
    def body(s):
        def cast(value):
            return value if kind == "number" else explicit_adapt(value, InnerStruct)
        s.o <<= explicit_adapt(HighLatch(cast(s.a), latch_port=s.en, reset_port=s.r, reset_value_port=cast(s.v)), U(7))
        s.p <<= explicit_adapt(LowLatch(cast(s.a), latch_port=s.en_n, reset_port=s.r, reset_value_port=cast(s.v)), U(7))

    # (en, r, a, v) -> expected output. Starts in reset: the 'initial' assignment of the reset value must not
    # overwrite the output at time 0
    steps = [
        (0, 1, 1, 2, 2), (0, 1, 1, 65, 65), (0, 1, 1, 127, 127), (0, 0, 1, 127, 127),
        (0, 0, 1, 30, 127), (1, 0, 1, 30, 1), (1, 0, 1, 31, 1), (1, 1, 1, 31, 31), (1, 1, 1, 90, 90), (1, 0, 1, 90, 1),
    ]
    inputs = {"en": logic, "en_n": logic, "r": logic, "a": U(7), "v": U(7)}
    outputs = ("o", "p")
    vectors = [{"en": en, "en_n": 1 - en, "r": r, "a": a, "v": v} for en, r, a, v, _ in steps]
    name = f"latch_reset_value_change_{kind}"
    work_dir = OUTPUT_DIR / name
    work_dir.mkdir(parents=True, exist_ok=True)
    dut = make_dut(name, inputs, outputs, body)
    silicon_results, widths = simulate_silicon(dut, inputs, outputs, vectors, work_dir)
    verilog_results, _ = simulate_verilog(dut, inputs, outputs, vectors, widths, work_dir)
    # Members of structs can be negative
    silicon_results = [{o: None if value is None else value & 127 for o, value in row.items()} for row in silicon_results]
    expected = [{"o": step[-1], "p": step[-1]} for step in steps]
    assert silicon_results == expected
    assert verilog_results == expected


@requires_iverilog
@pytest.mark.parametrize("data", ("number", "struct", "struct_from_number"))
@pytest.mark.parametrize("kind", ("reg", "latch_reg", "high_latch", "low_latch"))
def test_initial_value_without_reset(kind: str, data: str):
    """
    A reset connected to constant 0 never happens, but the reset value is still the initial value
    """
    def body(s):
        def cast(value):
            return value if data == "number" else explicit_adapt(value, InnerStruct)
        if data == "number":
            initial_value = 90
        elif data == "struct_from_number":
            initial_value = cast(U(7)(90))
        else:
            # The same bits: 1011 for 'f', 010 for 's'
            initial_value = Wire(InnerStruct)
            initial_value.s <<= 2
            initial_value.f <<= Number(length=4, signed=True, precision=2)(-1.25)
        ports = {"reset_port": 0, "reset_value_port": initial_value}
        if kind == "reg":
            q = Reg(cast(s.a), clock_port=s.clk, clock_en=s.en, **ports)
        elif kind == "latch_reg":
            q = LatchReg(cast(s.a), clock_port=s.clk, enable=s.en, **ports)
        elif kind == "high_latch":
            q = HighLatch(cast(s.a), latch_port=s.en, **ports)
        else:
            q = LowLatch(cast(s.a), latch_port=s.en_n, **ports)
        s.o <<= explicit_adapt(q, U(7))

    # (clk, en, a) -> expected output of registers, everything else
    steps = [
        (0, 0, 1, 90, 90), (1, 0, 1, 90, 90), (0, 0, 2, 90, 90), (0, 1, 2, 90, 2), (1, 1, 2, 2, 2), (0, 0, 2, 2, 2),
        (1, 0, 3, 2, 2),
    ]
    inputs = {"clk": logic, "en": logic, "en_n": logic, "a": U(7)}
    vectors = [{"clk": clk, "en": en, "en_n": 1 - en, "a": a} for clk, en, a, _, _ in steps]
    name = f"initial_value_without_reset_{kind}_{data}"
    work_dir = OUTPUT_DIR / name
    work_dir.mkdir(parents=True, exist_ok=True)

    dut = make_dut(name, inputs, ("o", ), body)
    silicon_results, widths = simulate_silicon(dut, inputs, ("o", ), vectors, work_dir)
    verilog_results, _ = simulate_verilog(dut, inputs, ("o", ), vectors, widths, work_dir)
    expected = [step[3 if kind == "reg" else 4] for step in steps]
    assert [None if row["o"] is None else row["o"] & 127 for row in silicon_results] == expected
    assert [row["o"] for row in verilog_results] == expected


MEMORY_SETTINGS = [(registered_input, registered_output) for registered_input in (False, True) for registered_output in (False, True)]

@requires_iverilog
@pytest.mark.parametrize("variant", ("plain", "clk_en", "two_clocks", "narrow_b", "narrow_a", "always_write"))
@pytest.mark.parametrize("b_settings", MEMORY_SETTINGS)
@pytest.mark.parametrize("a_settings", MEMORY_SETTINGS)
def test_memory(a_settings, b_settings, variant: str):
    """
    Compares two-port memories before and after each clock edge, with many reads and writes of the same address.
    In 'always_write', port 'a' has no write enable and port 'b' only reads.
    """
    addr_bits = {"a": 4 if variant == "narrow_a" else 3, "b": 4 if variant == "narrow_b" else 3}
    data_bits = {port: 8 if bits == 3 else 4 for port, bits in addr_bits.items()}
    always_write = variant == "always_write"
    clk_en = variant in ("clk_en", "always_write")

    inputs = {}
    for port in "ab":
        inputs.update({f"{port}_clk": logic, f"{port}_addr": U(addr_bits[port])})
        if port == "a" or not always_write:
            inputs[f"{port}_data_in"] = U(data_bits[port])
        if not always_write:
            inputs[f"{port}_write_en"] = logic
        if clk_en:
            inputs[f"{port}_clk_en"] = logic
    outputs = ("a_data_out", "b_data_out")

    def body(s):
        s.mem = Memory(MemoryConfig(tuple(
            MemoryPortConfig(U(addr_bits[port]), U(data_bits[port]), registered_input, registered_output, prefix=port)
            for port, (registered_input, registered_output) in (("a", a_settings), ("b", b_settings))
        )))
        for name in inputs:
            port = getattr(s.mem, name)
            port <<= getattr(s, name)
        for name in outputs:
            port = getattr(s, name)
            port <<= getattr(s.mem, name)

    rnd = random.Random(1)
    vectors = []
    def clock(values: dict, edges: str):
        low = {"a_clk": 0, "b_clk": 0}
        vectors.append({**values, **low})
        vectors.append({**values, **low, **{f"{port}_clk": 1 for port in edges}})

    def random_values() -> dict:
        return {name: rnd.randrange(1 << net_type.length) for name, net_type in inputs.items()}

    # Fill the memory and all registers, so that nothing is X afterwards
    for idx in range((1 << addr_bits["a"]) + 3):
        values = random_values()
        values.update({name: 1 for name in inputs if name.endswith("clk_en")})
        values.update({"a_addr": idx % (1 << addr_bits["a"]), "b_addr": 0})
        if not always_write:
            values.update({"a_write_en": 1, "b_write_en": 0})
        clock(values, "ab")
    fill_steps = len(vectors)

    collisions = 0
    for _ in range(80):
        values = random_values()
        if rnd.random() < 0.6:
            # Use the same word on both ports
            values["b_addr"] = (values["a_addr"] << addr_bits["b"] >> addr_bits["a"]) | (rnd.randrange(2) if variant == "narrow_b" else 0)
        same_word = values["a_addr"] << 4 >> addr_bits["a"] >> 1 == values["b_addr"] << 4 >> addr_bits["b"] >> 1
        if same_word and not always_write and values["a_write_en"] and values["b_write_en"]:
            # The result of two writes is undefined
            values[rnd.choice(("a_write_en", "b_write_en"))] = 0
        collisions += same_word
        clock(values, rnd.choice(("a", "b", "ab")) if variant == "two_clocks" else "ab")
    assert collisions > 30

    settings = "_".join("".join("t" if setting else "f" for setting in settings) for settings in (a_settings, b_settings))
    name = f"memory_{variant}_{settings}"
    work_dir = OUTPUT_DIR / name
    work_dir.mkdir(parents=True, exist_ok=True)
    dut = make_dut(name, inputs, outputs, body)
    silicon_results, widths = simulate_silicon(dut, inputs, outputs, vectors, work_dir)
    verilog_results, _ = simulate_verilog(dut, inputs, outputs, vectors, widths, work_dir)
    assert all(row[name] is not None for row in silicon_results[fill_steps:] for name in outputs)
    assert silicon_results[fill_steps:] == verilog_results[fill_steps:]


@requires_iverilog
@pytest.mark.parametrize("has_clk_en", (False, True))
@pytest.mark.parametrize("kind", ("single_port_ram", "single_port_rom", "dual_port_rom"))
@pytest.mark.parametrize("settings", MEMORY_SETTINGS)
def test_single_port_memory_and_rom(settings, kind: str, has_clk_en: bool):
    """
    Compares the memories that 'test_memory' doesn't have before and after each clock edge
    """
    is_rom = kind != "single_port_ram"
    prefixes = ("a", "b") if kind == "dual_port_rom" else ("a", )
    inputs = {"clk": logic}
    for prefix in prefixes:
        inputs[f"{prefix}_addr"] = U(3)
        if has_clk_en:
            inputs[f"{prefix}_clk_en"] = logic
    if not is_rom:
        inputs.update({"a_data_in": U(8), "a_write_en": logic})
    outputs = tuple(f"{prefix}_data_out" for prefix in prefixes)

    def body(s):
        s.mem = Memory(MemoryConfig(
            tuple(MemoryPortConfig(U(3), U(8), *settings, prefix=prefix) for prefix in prefixes),
            init_content=lambda width, depth: (value for value in range(10, 18))
        ))
        for name in inputs:
            for port_name in (f"{prefix}_clk" for prefix in prefixes) if name == "clk" else (name, ):
                port = getattr(s.mem, port_name)
                port <<= getattr(s, name)
        for name in outputs:
            port = getattr(s, name)
            port <<= getattr(s.mem, name)

    rnd = random.Random(1)
    vectors = []
    for idx in range(60):
        values = {name: rnd.randrange(1 << net_type.length) for name, net_type in inputs.items()}
        if idx < 3:
            # Fill all registers, so that nothing is X afterwards
            values.update({name: 1 for name in inputs if name.endswith("clk_en")})
        vectors += [{**values, "clk": 0}, {**values, "clk": 1}]

    name = f"{kind}_{'_'.join(str(setting) for setting in settings)}_{has_clk_en}"
    work_dir = OUTPUT_DIR / name
    work_dir.mkdir(parents=True, exist_ok=True)
    dut = make_dut(name, inputs, outputs, body)
    silicon_results, widths = simulate_silicon(dut, inputs, outputs, vectors, work_dir)
    verilog_results, _ = simulate_verilog(dut, inputs, outputs, vectors, widths, work_dir)
    assert all(row[name] is not None for row in silicon_results[6:] for name in outputs)
    assert silicon_results[6:] == verilog_results[6:]


@requires_iverilog
@pytest.mark.parametrize("registered_input", (False, True))
@pytest.mark.parametrize("unknown", ("write_en", "clk_en"))
def test_memory_unknown_enable(unknown: str, registered_input: bool):
    """
    Unknown enables (before a reset, for example) don't write, so they don't destroy the content of the memory either
    """
    inputs = {"clk": logic, "addr": U(2), "data_in": U(8), "write_en": logic, "clk_en": logic, "rd_addr": U(2)}
    def body(s):
        s.mem = Memory(MemoryConfig((
            MemoryPortConfig(U(2), U(8), registered_input, False, prefix="wr"),
            MemoryPortConfig(U(2), U(8), registered_input, False, prefix="rd")
        ), init_content=lambda width, depth: (value for value in range(10, 14))))
        for name in ("clk", "addr", "data_in", "write_en", "clk_en"):
            port = getattr(s.mem, f"wr_{name}")
            port <<= getattr(s, name)
        s.mem.rd_clk <<= s.clk
        s.mem.rd_addr <<= s.rd_addr
        s.o <<= s.mem.rd_data_out

    vectors = []
    for addr in range(8):
        # The second half writes
        values = {"addr": addr % 4, "data_in": 100 + addr, "write_en": 1, "clk_en": 1, "rd_addr": addr % 4}
        if addr < 4:
            values[unknown] = None
        vectors += [{**values, "clk": 0}, {**values, "clk": 1}]
    name = f"memory_unknown_{unknown}_{registered_input}"
    work_dir = OUTPUT_DIR / name
    work_dir.mkdir(parents=True, exist_ok=True)
    dut = make_dut(name, inputs, ("o", ), body)
    silicon_results, widths = simulate_silicon(dut, inputs, ("o", ), vectors, work_dir)
    verilog_results, _ = simulate_verilog(dut, inputs, ("o", ), vectors, widths, work_dir)
    assert [row["o"] for row in silicon_results[1::2]] == [10, 11, 12, 13, 104, 105, 106, 107]
    assert silicon_results[1:] == verilog_results[1:]


@pytest.mark.parametrize("registered_input", (False, True))
def test_memory_same_address(registered_input: bool):
    """
    Reading an address while it's written returns the new data on both ports if the address is registered. Otherwise
    the registered output captures the old data.
    """
    results = []
    class Top(Module):
        clk = ClkPort()
        addr = Input(U(3))
        data = Input(U(8))
        we = Input(logic)
        a_out = Output(U(8))
        b_out = Output(U(8))
        def body(self):
            self.mem = Memory(MemoryConfig(tuple(
                MemoryPortConfig(U(3), U(8), registered_input, not registered_input, prefix=port) for port in "ab"
            )))
            self.mem.a_addr <<= self.addr
            self.mem.b_addr <<= self.addr
            self.mem.a_data_in <<= self.data
            self.mem.a_write_en <<= self.we
            self.a_out <<= self.mem.a_data_out
            self.b_out <<= self.mem.b_data_out
        def simulate(self):
            self.clk <<= 0
            self.addr <<= 5
            self.we <<= 1
            for data in (10, 20, 30):
                self.data <<= data
                yield 5
                self.clk <<= 1
                yield 1
                results.append((self.a_out.sim_value, self.b_out.sim_value))
                yield 4
                self.clk <<= 0
    with Netlist().elaborate() as netlist:
        Top()
    netlist.simulate(os.devnull)
    assert results[1:] == ([(20, 20), (30, 30)] if registered_input else [(10, 10), (20, 20)])


class SignedPassThrough(Module):
    i = Input(S(8))
    o = Output(S(8))
    def body(self):
        self.o <<= self.i

class SignedMember(Struct):
    v = S(8)

class SignedMemberPassThrough(Module):
    i = Input(SignedMember)
    o = Output(SignedMember)
    def body(self):
        self.o <<= self.i

NARROW_SIGNED_EXPRESSIONS = {
    "name": lambda s: s.a,
    "shift": lambda s: s.a >> 1,
    "select": lambda s: Select(s.b > 0, s.a, s.b),
    "invert": lambda s: ~s.a,
    "add": lambda s: s.a + s.b,
    "cast": lambda s: S(3)(s.a),
    "cast_twice": lambda s: S(6)(S(3)(s.a)),
    "precision": lambda s: Number(length=6, signed=True, precision=2)(s.a),
}

@requires_iverilog
@pytest.mark.parametrize("is_member", (False, True))
@pytest.mark.parametrize("expression", list(NARROW_SIGNED_EXPRESSIONS))
def test_narrow_signed_port_connection(expression: str, is_member: bool):
    """
    Signed expressions get sign-extended if they are connected to a wider input. Icarus only does that for names, so they need their full width
    """
    inputs = {"a": S(4), "b": S(4)}
    def body(s):
        # Without a variable for the expression and with an explicit conversion: otherwise, it would be assigned to a wire first
        if is_member:
            s.sub = SignedMemberPassThrough()
            s.sub.i.v <<= S(8)(NARROW_SIGNED_EXPRESSIONS[expression](s))
            s.o <<= s.sub.o.v
        else:
            s.sub = SignedPassThrough()
            s.sub.i <<= S(8)(NARROW_SIGNED_EXPRESSIONS[expression](s))
            s.o <<= s.sub.o

    name = f"narrow_signed_port_{expression}_{is_member}"
    work_dir = OUTPUT_DIR / name
    work_dir.mkdir(parents=True, exist_ok=True)
    dut = make_dut(name, inputs, ("o", ), body)
    vectors = [{"a": a, "b": b} for a in range(-8, 8) for b in range(-8, 8)]
    silicon_results, widths = simulate_silicon(dut, inputs, ("o", ), vectors, work_dir)
    verilog_results, sv_file = simulate_verilog(dut, inputs, ("o", ), vectors, widths, work_dir)
    assert [row["o"] & 255 for row in silicon_results] == [row["o"] for row in verilog_results], sv_file
    assert any(row["o"] < 0 for row in silicon_results)


class NumberStruct(Struct):
    first = S(3)
    second = U(5)

@requires_iverilog
@pytest.mark.parametrize("width", (3, 8))
@pytest.mark.parametrize("implicit", (False, True))
@pytest.mark.parametrize("kind", ("output", "wire", "register", "expression", "invert"))
def test_number_to_struct(kind: str, implicit: bool, width: int):
    """
    Numbers can be assigned to a Struct with and without an explicit conversion
    """
    class StructOutput(Module):
        clk = ClkPort()
        i = Input(U(width))
        o = Output(NumberStruct)
        def body(self):
            value = {"expression": self.i ^ 5, "invert": ~self.i}.get(kind, self.i)
            if not implicit:
                value = explicit_adapt(value, NumberStruct)
            if kind == "wire":
                wire = Wire(NumberStruct)
                wire <<= value
                self.o <<= wire
            elif kind == "register":
                wire = Wire(NumberStruct)
                wire <<= value
                self.o <<= Reg(wire)
            else:
                self.o <<= value

    inputs = {"clk": logic, "a": U(width)}
    def body(s):
        s.sub = StructOutput()
        s.sub.i <<= s.a
        s.o <<= s.sub.o.first
        s.p <<= s.sub.o.second

    name = f"number_to_struct_{kind}_{implicit}_{width}"
    work_dir = OUTPUT_DIR / name
    work_dir.mkdir(parents=True, exist_ok=True)
    vectors = [{"clk": clk, "a": a} for a in range(1 << width) for clk in (0, 1)]
    dut = make_dut(name, inputs, ("o", "p"), body)
    silicon_results, widths = simulate_silicon(dut, inputs, ("o", "p"), vectors, work_dir)
    verilog_results, _ = simulate_verilog(dut, inputs, ("o", "p"), vectors, widths, work_dir)
    expected = [step["a"] ^ {"expression": 5, "invert": (1 << width) - 1}.get(kind, 0) for step in vectors]
    # Check after the clock edge: the register has the value by then
    assert [row["o"] & 7 | row["p"] << 3 for row in silicon_results[1::2]] == expected[1::2]
    assert [row["o"] | row["p"] << 3 for row in verilog_results[1::2]] == expected[1::2]


@pytest.mark.parametrize("implicit", (False, True))
def test_wide_number_to_struct(implicit: bool):
    class top(Module):
        i = Input(U(9))
        o = Output(NumberStruct)
        def body(self):
            self.o <<= self.i if implicit else explicit_adapt(self.i, NumberStruct)

    with pytest.raises(SyntaxErrorException) as error:
        with Netlist().elaborate():
            top()
    assert "Can't convert a Number of 9 bits into NumberStruct, which has only 8 bits" in " ".join(str(error.value).split())


class Color(enum.Enum):
    red = 0
    green = 1
    blue = 2
    pink = 3

class ColorStruct(Struct):
    color = EnumNet(Color)
    data = U(2)

class UnconnectedColor(Module):
    o = Output(EnumNet(Color))
    def body(self):
        unconnected = Wire(EnumNet(Color))
        self.o <<= unconnected

ENUM_CASES = {
    "reg": lambda s, a, b, c: Reg(a, reset_port=s.r),
    "reg_enable": lambda s, a, b, c: Reg(a, clock_en=s.en),
    "reg_reset_enable": lambda s, a, b, c: Reg(a, reset_port=s.r, clock_en=s.en),
    "reg_reset_value": lambda s, a, b, c: Reg(a, reset_port=s.r, reset_value_port=b, clock_en=s.en),
    "latch": lambda s, a, b, c: HighLatch(a, latch_port=s.en, reset_port=s.r),
    "latch_reset_value": lambda s, a, b, c: HighLatch(a, latch_port=s.en, reset_port=s.r, reset_value_port=b),
    "latch_reg": lambda s, a, b, c: LatchReg(a, enable=s.en, reset_port=s.r),
    "select_2": lambda s, a, b, c: Select(s.en, a, b),
    "select_3": lambda s, a, b, c: Select(Select(s.n == 3, s.n, 0), a, b, c),
    "select_4": lambda s, a, b, c: Select(s.n, a, b, c, a),
    "select_default": lambda s, a, b, c: Select(s.n, a, b, default_port=c),
    "select_one": lambda s, a, b, c: SelectOne(s.n == 0, a, s.n == 1, b, default_port=c),
    "select_first": lambda s, a, b, c: SelectFirst(s.n[0], a, s.en, b, default_port=c),
    "select_first_unknown": lambda s, a, b, c: SelectFirst(s.n[0], a, s.en, b),
    "select_none": lambda s, a, b, c: Select(s.en, a, None),
    "nested": lambda s, a, b, c: Select(s.en, Select(s.n[0], a, b), Reg(SelectFirst(s.n[1], b, default_port=c), reset_port=s.r)),
}

@requires_iverilog
@pytest.mark.parametrize("support_enum", (False, True))
@pytest.mark.parametrize("is_member", (False, True))
@pytest.mark.parametrize("name", list(ENUM_CASES))
def test_enum_assignments(name: str, is_member: bool, support_enum: bool):
    """
    Only values of its own type can be assigned to an enum in the generated code. Numbers, and the results of most operations need a cast.
    """
    inputs = {"clk": logic, "r": logic, "en": logic, "n": U(2), "a": U(2), "b": U(2), "c": U(2)}
    def body(s):
        values = []
        for port in (s.a, s.b, s.c):
            value = EnumNet(Color)(port)
            if is_member:
                member = Wire(ColorStruct)
                member.color <<= value
                member.data <<= ~port
                value = member
            values.append(value)
        result = Wire(ColorStruct if is_member else EnumNet(Color))
        result <<= ENUM_CASES[name](s, *values)
        s.o <<= U(2)(result.color) if is_member else U(2)(result)

    rnd = random.Random(1)
    vectors = []
    for idx in range(60):
        step = {port: rnd.randrange(1 << net_type.length) for port, net_type in inputs.items() if port != "clk"}
        if idx < 2:
            step.update({"r": 1, "en": 1})
        vectors += [{**step, "clk": 0}, {**step, "clk": 1}]
    dut_name = f"enum_{name}_{is_member}_{support_enum}"
    work_dir = OUTPUT_DIR / dut_name
    work_dir.mkdir(parents=True, exist_ok=True)
    dut = make_dut(dut_name, inputs, ("o", ), body)
    silicon_results, widths = simulate_silicon(dut, inputs, ("o", ), vectors, work_dir)
    verilog_results, _ = simulate_verilog(dut, inputs, ("o", ), vectors, widths, work_dir, support_enum)
    assert silicon_results[4:] == verilog_results[4:]
    assert len(set(row["o"] for row in silicon_results[4:])) >= 4


class SignedState(enum.Enum):
    zero = 0
    one = 1
    minus_two = -2
    minus_one = -1

@requires_iverilog
@pytest.mark.parametrize("support_enum", (False, True))
def test_signed_enum_register(support_enum: bool):
    """
    A reset must not make the value of a signed enum unsigned: '>>>' would shift in zeros
    """
    inputs = {"clk": logic, "r": logic, "a": Number(length=2, signed=True, precision=1)}
    def body(s):
        s.o <<= S(2)(Reg(EnumNet(SignedState)(S(2)(s.a)), reset_port=s.r))

    name = f"signed_enum_register_{support_enum}"
    work_dir = OUTPUT_DIR / name
    work_dir.mkdir(parents=True, exist_ok=True)
    vectors = [{"clk": clk, "r": r, "a": a / 2} for r in (1, 0) for a in range(-2, 2) for clk in (0, 1)]
    dut = make_dut(name, inputs, ("o", ), body)
    silicon_results, widths = simulate_silicon(dut, inputs, ("o", ), vectors, work_dir)
    verilog_results, _ = simulate_verilog(dut, inputs, ("o", ), vectors, widths, work_dir, support_enum)
    assert [row["o"] for row in silicon_results[1::2]] == [0] * 4 + [-1, -1, 0, 0]
    assert [row["o"] & 3 for row in silicon_results[1:]] == [row["o"] for row in verilog_results[1:]]


class ColorPassThrough(Module):
    i = Input(EnumNet(Color))
    o = Output(EnumNet(Color))
    def body(self):
        self.o <<= self.i

@requires_iverilog
@pytest.mark.parametrize("support_enum", (False, True))
def test_enum_port_connection(support_enum: bool):
    """
    An expression that's narrower than the port gets padded, but not if it's an enum: that would turn it into a number
    """
    inputs = {"a": logic, "b": logic}
    def body(s):
        s.sub = ColorPassThrough()
        s.sub.i <<= EnumNet(Color)(s.a ^ s.b)
        s.o <<= U(2)(s.sub.o)

    name = f"enum_port_connection_{support_enum}"
    work_dir = OUTPUT_DIR / name
    work_dir.mkdir(parents=True, exist_ok=True)
    vectors = [{"a": a, "b": b} for a in (0, 1) for b in (0, 1)]
    dut = make_dut(name, inputs, ("o", ), body)
    silicon_results, widths = simulate_silicon(dut, inputs, ("o", ), vectors, work_dir)
    verilog_results, _ = simulate_verilog(dut, inputs, ("o", ), vectors, widths, work_dir, support_enum)
    assert silicon_results == verilog_results == [{"o": 0}, {"o": 1}, {"o": 1}, {"o": 0}]


@requires_iverilog
@pytest.mark.parametrize("support_enum", (False, True))
def test_unconnected_enum(support_enum: bool):
    def body(s):
        s.sub = UnconnectedColor()
        s.o <<= Select(s.a, U(2)(s.sub.o), 3)

    name = f"unconnected_enum_{support_enum}"
    work_dir = OUTPUT_DIR / name
    work_dir.mkdir(parents=True, exist_ok=True)
    vectors = [{"a": 0}, {"a": 1}]
    dut = make_dut(name, {"a": logic}, ("o", ), body)
    silicon_results, widths = simulate_silicon(dut, {"a": logic}, ("o", ), vectors, work_dir)
    verilog_results, _ = simulate_verilog(dut, {"a": logic}, ("o", ), vectors, widths, work_dir, support_enum)
    assert silicon_results == verilog_results == [{"o": None}, {"o": 3}]


SIGNED_REG_EXPRESSIONS = {
    "add": lambda s: s.a + s.b,
    "negate": lambda s: -s.a,
    "multiply": lambda s: s.a * s.b,
    "wider": lambda s: S(8)(s.a),
    "wider_fraction": lambda s: Number(length=8, signed=True, precision=2)(s.a),
    "select": lambda s: Select(s.b > 0, s.a, s.a + s.b),
    "no_zero": lambda s: Number(min_val=-100, max_val=-3)(Select(s.a < -2, -3, s.a)), # The default reset value isn't 0
}

@requires_iverilog
@pytest.mark.parametrize("ports", ("reset", "reset_and_enable", "reset_value"))
@pytest.mark.parametrize("kind", ("Reg", "NegReg", "HighLatch"))
@pytest.mark.parametrize("expression", list(SIGNED_REG_EXPRESSIONS))
def test_signed_expression_in_register(expression: str, kind: str, ports: str):
    """
    A reset must not make the expression in front of the register unsigned: its operands would be extended with zeros
    """
    inputs = {"clk": logic, "r": logic, "en": logic, "a": S(4), "b": S(4)}
    def body(s):
        controls = {"reset_port": s.r}
        if ports == "reset_value": controls["reset_value_port"] = -5
        if kind == "HighLatch": controls["latch_port"] = s.clk
        elif ports == "reset_and_enable": controls["clock_en"] = s.en
        s.o <<= globals()[kind](SIGNED_REG_EXPRESSIONS[expression](s), **controls)

    rnd = random.Random(1)
    vectors = []
    for idx in range(60):
        step = {"r": int(idx < 2 or rnd.random() < 0.1), "en": int(idx < 2 or rnd.random() < 0.7), "a": rnd.randint(-8, 7), "b": rnd.randint(-8, 7)}
        # The data changes at the other edge of the clock
        first_clk = int(kind == "NegReg")
        vectors += [{**step, "clk": first_clk}, {**step, "clk": 1 - first_clk}]
    name = f"signed_register_{expression}_{kind}_{ports}"
    work_dir = OUTPUT_DIR / name
    work_dir.mkdir(parents=True, exist_ok=True)
    dut = make_dut(name, inputs, ("o", ), body)
    silicon_results, widths = simulate_silicon(dut, inputs, ("o", ), vectors, work_dir)
    verilog_results, _ = simulate_verilog(dut, inputs, ("o", ), vectors, widths, work_dir)
    mask = (1 << widths["o"]) - 1
    results = [row["o"] & mask for row in silicon_results[4:]]
    assert results == [row["o"] for row in verilog_results[4:]]
    assert any(result >> (widths["o"] - 1) for result in results) # There are negative values


@requires_iverilog
@pytest.mark.parametrize("has_reset_value", (False, True))
@pytest.mark.parametrize("ports", ("reset", "enable", "both"))
@pytest.mark.parametrize("kind", ("number", "struct"))
def test_register_unknown_controls(kind: str, ports: str, has_reset_value: bool):
    """
    If the reset or the enable of a register is X at the clock edge, the result is X as well, unless every value that
    could be loaded is the same.
    """
    has_reset, has_enable = ports != "enable", ports != "reset"
    if has_reset_value and not has_reset:
        pytest.skip("There's no reset value without a reset")
    inputs = {"clk": logic, "a": U(7)}
    if has_reset: inputs["rst"] = logic
    if has_enable: inputs["en"] = logic
    if has_reset_value: inputs["v"] = U(7)

    def body(s):
        def cast(value):
            return value if kind == "number" else explicit_adapt(value, InnerStruct)
        controls = {}
        if has_reset: controls["reset_port"] = s.rst
        if has_enable: controls["clock_en"] = s.en
        if has_reset_value: controls["reset_value_port"] = cast(s.v)
        q = Wire(U(7) if kind == "number" else InnerStruct)
        q <<= Reg(cast(s.a), clock_port=s.clk, **controls)
        if kind == "number":
            s.o <<= q
            s.p <<= q
        else:
            s.o <<= q.f[:]
            s.p <<= q.s[:]

    rnd = random.Random(1)
    vectors = []
    # Few values, so that the possible results are often the same. In 0 and 8, 's' is the same for the struct
    values = (0, 8, 90)
    for idx in range(200):
        step = {"clk": 0, "a": rnd.choice(values)}
        if has_reset: step["rst"] = 1 if idx == 0 else rnd.choice((None, None, 0, 0, 1))
        if has_enable: step["en"] = 1 if idx == 0 else rnd.choice((None, 0, 1, 1))
        if has_reset_value: step["v"] = rnd.choice(values)
        vectors += [step, {**step, "clk": 1}]
    name = f"register_unknown_controls_{kind}_{ports}_{has_reset_value}"
    work_dir = OUTPUT_DIR / name
    work_dir.mkdir(parents=True, exist_ok=True)
    dut = make_dut(name, inputs, ("o", "p"), body)
    silicon_results, widths = simulate_silicon(dut, inputs, ("o", "p"), vectors, work_dir)
    verilog_results, _ = simulate_verilog(dut, inputs, ("o", "p"), vectors, widths, work_dir)
    # Verilog decides bit by bit if the result is X, Silicon for the whole value. The harness converts both to None
    assert silicon_results[1:] == verilog_results[1:]
    after_edge = [row["o"] for row in silicon_results[1::2]]
    assert after_edge.count(None) > 10
    # A known result in spite of an unknown control
    assert any(o is not None and None in step.values() for o, step in zip(after_edge, vectors[1::2]))


class GenericInner(Struct):
    p = GenericMember
    q = U(2)

class GenericOuter(Struct):
    a = GenericMember
    b = U(4)

class NestedOuter(Struct):
    a = U(5)
    x = GenericMember

class FixedOuter(Struct):
    a = U(5)
    b = U(4)

class RegisteredPassThrough(Module):
    clk = ClkPort()
    i = Input()
    o = Output()
    def body(self):
        self.o <<= Reg(self.i)

def _two_instances(s, v):
    # These must not share the same module body if the types of the generic members are different
    s.r1 = RegisteredPassThrough()
    s.r2 = RegisteredPassThrough()
    s.r1.i <<= v[0]
    s.r2.i <<= v[1]
    return Select(s.sel[0], s.r1.o, s.r2.o)

STRUCT_CASES = {
    "reg": lambda s, v: Reg(v[0]),
    "reg_reset_enable": lambda s, v: Reg(v[0], reset_port=s.r, clock_en=s.en),
    "reg_reset_value": lambda s, v: Reg(v[0], reset_port=s.r, reset_value_port=v[1]),
    "latch": lambda s, v: HighLatch(v[0], latch_port=s.en, reset_port=s.r, reset_value_port=v[1]),
    "latch_reg": lambda s, v: LatchReg(v[0], enable=s.en, reset_port=s.r),
    "select_2": lambda s, v: Select(s.sel[0], v[0], v[1]),
    "select_4": lambda s, v: Select(s.sel, v[0], v[1], v[2], v[0]),
    "select_default": lambda s, v: Select(s.sel, v[0], v[1], default_port=v[2]),
    "select_one": lambda s, v: SelectOne(s.sel == 0, v[0], s.sel == 1, v[1], s.sel > 1, v[2]),
    "select_one_default": lambda s, v: SelectOne(s.sel == 0, v[0], s.sel == 1, v[1], default_port=v[2]),
    "select_first": lambda s, v: SelectFirst(s.sel[0], v[0], s.sel[1], v[1], default_port=v[2]),
    "reg_select": lambda s, v: Reg(Select(s.sel[0], v[0], v[1])),
    "two_instances": _two_instances,
}

@requires_iverilog
@pytest.mark.parametrize("struct_type, widths", ((FixedOuter, (5, 5, 5)), (GenericOuter, (5, 5, 5)), (GenericOuter, (3, 5, 2)), (NestedOuter, (3, 5, 2))))
@pytest.mark.parametrize("name", list(STRUCT_CASES))
def test_struct_types(name: str, struct_type, widths):
    """
    Registers, latches and selects pass the type of generic members on from their inputs to their output
    """
    inputs = {"clk": logic, "r": logic, "en": logic, "sel": U(2)}
    inputs.update({f"a{idx}": U(width) for idx, width in enumerate(widths)})
    inputs.update({f"b{idx}": U(4) for idx in range(3)})

    def body(s):
        values = []
        for idx in range(3):
            value = Wire(struct_type)
            a, b = getattr(s, f"a{idx}"), getattr(s, f"b{idx}")
            if struct_type is NestedOuter:
                inner = Wire(GenericInner)
                inner.p <<= a
                inner.q <<= b[1:0]
                value.a <<= concat(b[0], b)
                value.x <<= inner
            else:
                value.a <<= a
                value.b <<= b
            values.append(value)
        result = Wire(struct_type)
        result <<= STRUCT_CASES[name](s, values)
        if struct_type is NestedOuter:
            inner_result = Wire(GenericInner)
            inner_result <<= result.x
            s.o <<= inner_result.p
            s.p <<= concat(inner_result.q, result.a)
        else:
            s.o <<= result.a
            s.p <<= result.b

    rnd = random.Random(1)
    vectors = []
    for idx in range(40):
        step = {port: rnd.randrange(1 << net_type.length) for port, net_type in inputs.items() if port != "clk"}
        if idx < 2:
            step.update({"r": 1, "en": 1})
        vectors += [{**step, "clk": 0}, {**step, "clk": 1}]

    dut_name = f"struct_types_{name}_{struct_type.__name__}_{widths[0]}"
    work_dir = OUTPUT_DIR / dut_name
    work_dir.mkdir(parents=True, exist_ok=True)
    dut = make_dut(dut_name, inputs, ("o", "p"), body)
    silicon_results, result_widths = simulate_silicon(dut, inputs, ("o", "p"), vectors, work_dir)
    verilog_results, _ = simulate_verilog(dut, inputs, ("o", "p"), vectors, result_widths, work_dir)
    assert all(None not in row.values() for row in silicon_results[1:])
    assert silicon_results[1:] == verilog_results[1:]


NONE_CASES = {
    "wire": lambda s, v: None,
    "select_2": lambda s, v: Select(s.sel[0], v[0], None),
    "select_2_first": lambda s, v: Select(s.sel[0], None, v[0]),
    "select_3": lambda s, v: Select(Select(s.sel == 3, s.sel, 0), v[0], None, v[1]),
    "select_4": lambda s, v: Select(s.sel, v[0], None, v[1], v[0]),
    "select_default": lambda s, v: Select(s.sel, v[0], None, default_port=v[1]),
    "select_one": lambda s, v: SelectOne(s.sel == 0, v[0], s.sel == 1, None, s.sel > 1, v[1]),
    "select_first": lambda s, v: SelectFirst(s.sel[0], v[0], s.sel[1], None, default_port=v[1]),
    "select_first_default": lambda s, v: SelectFirst(s.sel[0], v[0], s.sel[1], v[1], default_port=None),
}

@requires_iverilog
@pytest.mark.parametrize("struct_type", (FixedOuter, GenericOuter))
@pytest.mark.parametrize("name", list(NONE_CASES))
def test_struct_none_value(name: str, struct_type):
    """
    None is a valid value for structs: all members are X
    """
    inputs = {"sel": U(2), "a0": U(5), "a1": U(5), "b0": U(4), "b1": U(4)}
    def body(s):
        values = []
        for a, b in ((s.a0, s.b0), (s.a1, s.b1)):
            value = Wire(struct_type)
            value.a <<= a
            value.b <<= b
            values.append(value)
        result = Wire(struct_type)
        result <<= NONE_CASES[name](s, values)
        # A generic member of None has no type of its own
        a, b = Wire(U(5)), Wire(U(4))
        a <<= result.a
        b <<= result.b
        s.o <<= a
        s.p <<= b

    rnd = random.Random(1)
    vectors = [{port: rnd.randrange(1 << net_type.length) for port, net_type in inputs.items()} for _ in range(40)]
    dut_name = f"struct_none_{name}_{struct_type.__name__}"
    work_dir = OUTPUT_DIR / dut_name
    work_dir.mkdir(parents=True, exist_ok=True)
    dut = make_dut(dut_name, inputs, ("o", "p"), body)
    silicon_results, widths = simulate_silicon(dut, inputs, ("o", "p"), vectors, work_dir)
    verilog_results, _ = simulate_verilog(dut, inputs, ("o", "p"), vectors, widths, work_dir)
    assert silicon_results == verilog_results
    unknown = [row["o"] is None for row in silicon_results]
    assert any(unknown) and (name == "wire" or not all(unknown))
    assert unknown == [row["p"] is None for row in silicon_results]


class RandomMemoryPort(object):
    """
    One of the ports of a RandomMemory. 'name' is the suffix of the inputs and the output that belong to it.
    """
    def __init__(self, rnd: random.Random, name: str, width: int, ratio: int, addr_bits: int, can_read: bool, can_write: bool):
        self.name = name
        self.width = width
        self.ratio = ratio # The number of the narrowest words in a word of this port
        self.addr_type = U(addr_bits)
        signed = rnd.random() < 0.4
        precision = rnd.randint(1, width) if rnd.random() < 0.3 else 0
        self.data_type = Number(length=width, signed=signed, precision=min(precision, width - 1 if signed else width))
        self.can_read = can_read
        self.can_write = can_write
        self.has_write_en = can_write and rnd.random() < 0.8
        self.has_clk_en = rnd.random() < 0.3
        self.registered_input = rnd.random() < 0.5
        self.registered_output = rnd.random() < 0.5
        # The memory can take these from the inputs
        self.has_config_addr_type = rnd.random() < 0.7
        self.has_config_data_type = not can_write or rnd.random() < 0.7

    def get_inputs(self) -> Dict[str, type]:
        inputs = {f"addr{self.name}": self.addr_type}
        if self.can_write: inputs[f"data{self.name}"] = self.data_type
        if self.has_write_en: inputs[f"we{self.name}"] = logic
        if self.has_clk_en: inputs[f"en{self.name}"] = logic
        return inputs

    def __str__(self) -> str:
        access = "/".join(name for name, enabled in (("read", self.can_read), ("write", self.can_write)) if enabled)
        registers = "+".join(name for name, enabled in (("input", self.registered_input), ("output", self.registered_output)) if enabled) or "none"
        options = "".join(f", {name}" for name, enabled in (("write_en", self.has_write_en), ("clk_en", self.has_clk_en)) if enabled)
        return f"port {self.name}: {self.data_type.__name__} at {self.addr_type.__name__}, {access}, registers: {registers}{options}"

class RandomMemory(object):
    """
    A memory with random settings and the accesses to test it. Many of these are for the same address at the same time.

    Two writes to the same address at the same time are the only combination without a defined result, so there are none of these.
    """
    def __init__(self, seed: int, work_dir: Path):
        self.rnd = rnd = random.Random(seed)
        port_cnt = rnd.choice((1, 2, 2, 2))
        ratios = [1] * port_cnt
        if port_cnt == 2 and rnd.random() < 0.5:
            ratios[rnd.randrange(2)] = rnd.choice((2, 4))
        width = rnd.randint(1, 5)
        # All the ports see the same number of bits, unless one of them can only reach a part of the memory
        addr_bits = rnd.randint(1, 3)
        while True:
            directions = [rnd.choice(((True, False), (False, True), (True, True))) for _ in ratios]
            if any(can_read for can_read, _ in directions):
                break
        self.ports = [
            RandomMemoryPort(
                rnd, str(idx + 1), width * ratio, ratio, addr_bits + (max(ratios) // ratio).bit_length() - 1 + (rnd.random() < 0.15), can_read, can_write
            ) for idx, (ratio, (can_read, can_write)) in enumerate(zip(ratios, directions))
        ]
        self.word_width, self.ratio = width, max(ratios)
        self.has_shared_clock = port_cnt == 1 or rnd.random() < 0.6
        self.init_kind = rnd.choice(("function", "bytes", "file") + (("none", ) * 3 if any(port.can_write for port in self.ports) else ()))
        self.init_content = self._get_init_content(work_dir)
        both_can_write = all(port.can_write for port in self.ports) and port_cnt == 2
        if both_can_write:
            self.ports[1].has_write_en = True # So that it's possible to avoid simultaneous writes
        self.inputs = {}
        for port in self.ports:
            self.inputs.update(port.get_inputs())
        self.inputs.update({name: logic for name in self.get_clocks()})
        self.outputs = tuple(f"o{port.name}" for port in self.ports if port.can_read)

    def get_clocks(self) -> Sequence[str]:
        return ("clk", ) if self.has_shared_clock else ("clk1", "clk2")

    def get_clock(self, port: RandomMemoryPort) -> str:
        return "clk" if self.has_shared_clock else f"clk{port.name}"

    def _get_init_content(self, work_dir: Path):
        size = max(port.ratio << port.addr_type.length for port in self.ports) # In words of the narrowest port
        word_cnt = self.rnd.choice((size, self.rnd.randint(1, size)))
        values = [self.rnd.randrange(1 << self.word_width) for _ in range(word_cnt)]
        if self.init_kind == "function":
            def get_content(data_bits, addr_range):
                assert data_bits == self.word_width and addr_range == size
                yield from values
            return get_content
        if self.init_kind == "bytes":
            return bytes(self.rnd.randrange(256) for _ in range((word_cnt * self.word_width + 7) // 8))
        if self.init_kind == "file":
            # Each value in the file is as wide as the widest port
            digits = (self.word_width * self.ratio + 3) // 4
            file_name = work_dir / "content.hex"
            file_name.write_text("\n".join(
                "x" * digits if self.rnd.random() < 0.1 else f"{self.rnd.randrange(1 << (self.word_width * self.ratio)):0{digits}x}"
                for _ in range(max(word_cnt // self.ratio, 1))
            ) + "\n")
            return str(file_name)
        return None

    def body(self, s: Module) -> None:
        s.memory = Memory(MemoryConfig(
            tuple(MemoryPortConfig(
                addr_type=port.addr_type if port.has_config_addr_type else None,
                data_type=port.data_type if port.has_config_data_type else None, prefix=f"p{port.name}",
                registered_input=port.registered_input, registered_output=port.registered_output
            ) for port in self.ports),
            init_content=self.init_content
        ))
        def connect(name: str, value) -> None:
            port = getattr(s.memory, name)
            port <<= value
        for port in self.ports:
            connect(f"p{port.name}_addr", getattr(s, f"addr{port.name}"))
            connect(f"p{port.name}_clk", getattr(s, self.get_clock(port)))
            if port.can_write: connect(f"p{port.name}_data_in", getattr(s, f"data{port.name}"))
            if port.has_write_en: connect(f"p{port.name}_write_en", getattr(s, f"we{port.name}"))
            if port.has_clk_en: connect(f"p{port.name}_clk_en", getattr(s, f"en{port.name}"))
            if port.can_read:
                output = getattr(s, f"o{port.name}")
                output <<= getattr(s.memory, f"p{port.name}_data_out")

    def _get_accesses(self) -> Dict[str, int]:
        """
        Returns new values for all inputs of all ports
        """
        values = {}
        # Both ports are at the same place most of the time
        place = self.rnd.randrange(max(port.ratio << port.addr_type.length for port in self.ports))
        ranges = []
        for port in self.ports:
            addr_range = 1 << port.addr_type.length
            addr = place // port.ratio % addr_range if self.rnd.random() < 0.7 else self.rnd.randrange(addr_range)
            ranges.append(range(addr * port.ratio, (addr + 1) * port.ratio))
            values[f"addr{port.name}"] = addr
            if port.can_write: values[f"data{port.name}"] = self.rnd.randint(port.data_type.min_sim_val, port.data_type.max_sim_val) / (1 << port.data_type.precision)
            if port.has_write_en: values[f"we{port.name}"] = int(self.rnd.random() < 0.5)
            if port.has_clk_en: values[f"en{port.name}"] = int(self.rnd.random() < 0.7)
        if len(self.ports) == 2 and all(port.can_write for port in self.ports) and set(ranges[0]) & set(ranges[1]):
            values["we2"] = 0
        return values

    def get_vectors(self, step_cnt: int = 150, unknown_rate: float = 0) -> list:
        """
        Returns the values of the inputs for each step. The clocks never change together with anything else. Each of the inputs is X with
        a probability of 'unknown_rate', except for the clocks: these are X less often.
        """
        def add_unknowns(values: Dict[str, int], rate: float) -> Dict[str, Optional[int]]:
            return {name: None if self.rnd.random() < rate else value for name, value in values.items()}

        step = {**self._get_accesses(), **{clock: 0 for clock in self.get_clocks()}}
        vectors = [step]
        for _ in range(step_cnt):
            if self.rnd.random() < 0.7:
                step = {**step, **add_unknowns(self._get_accesses(), unknown_rate)}
                vectors.append(step)
            clocks = self.get_clocks() if self.rnd.random() < 0.5 else (self.rnd.choice(self.get_clocks()), )
            step = {**step, **add_unknowns({clock: 0 if step[clock] == 1 else 1 for clock in clocks}, unknown_rate / 5)}
            vectors.append(step)
        return vectors

    def __str__(self) -> str:
        return "\n".join((*(str(port) for port in self.ports), f"clocks: {', '.join(self.get_clocks())}, initial content: {self.init_kind}"))

@requires_iverilog
@pytest.mark.parametrize("seed", range(30))
@pytest.mark.parametrize("has_unknown_inputs", (False, True))
def test_random_memories(has_unknown_inputs: bool, seed: int):
    name = f"random_memory_{'x_' if has_unknown_inputs else ''}{seed}"
    work_dir = OUTPUT_DIR / name
    work_dir.mkdir(parents=True, exist_ok=True)
    memory = RandomMemory(seed, work_dir)
    dut = make_dut(name, memory.inputs, memory.outputs, lambda s: memory.body(s))
    vectors = memory.get_vectors(unknown_rate=0.05 if has_unknown_inputs else 0)
    expected, widths = simulate_silicon(dut, memory.inputs, memory.outputs, vectors, work_dir)
    got, sv_file = simulate_verilog(dut, memory.inputs, memory.outputs, vectors, widths, work_dir)
    assert len(got) == len(expected) == len(vectors)
    for output in memory.outputs:
        mask = (1 << widths[output]) - 1
        for idx, (vector, silicon_values, verilog_values) in enumerate(zip(vectors, expected, got)):
            silicon_value = None if silicon_values[output] is None else silicon_values[output] & mask
            if silicon_value is None and has_unknown_inputs:
                continue # That's fine: Verilog sometimes has a value that depends on luck, 'if (x)' is the same as 'if (0)' for example
            assert silicon_value == verilog_values[output], f"{output} differs at step {idx} (see {sv_file}):\n{memory}\n{vector}"

if __name__ == "__main__":
    for case_name in CASES:
        test_verilog_matches_simulation(case_name)
    test_latch_with_inverted_enable()
