#!/usr/bin/python3
import sys
from pathlib import Path
sys.path.append(str(Path(__file__).parent / ".."))

from typing import *

from silicon import *
from silicon.back_end import StrStream
from test_utils import *

import inspect

MyArray = Array(Unsigned(8), 4)

def test_array_assign():
    class top(Module):
        out_port = Output(MyArray)
        in1 = Input(MyArray)

        def body(self):
            self.out_port <<= self.in1

    test.rtl_generation(top, inspect.currentframe().f_code.co_name)


def test_array_slice1():
    class top(Module):
        out_port1 = Output(Unsigned(8))
        #out_port2 = Output(Unsigned(8))
        #out_port3 = Output(Unsigned(8))
        #out_port4 = Output(Unsigned(8))
        in1 = Input(MyArray)

        def body(self):
            self.out_port1 <<= self.in1[0]

    test.rtl_generation(top, inspect.currentframe().f_code.co_name)


class _ArrPixel(Struct):
    valid = logic
    value = Unsigned(3)


def test_array_read_sim():
    """Elements and slices of arrays, with elements that are numbers, structs and arrays"""
    size = 12 # More than 10: element_10 must not come before element_2
    class top(Module):
        numbers = Input(Array(Signed(8), size))
        pixels = Input(Array(_ArrPixel, 3))
        nested = Input(Array(Array(Unsigned(4), 2), 3))
        number_out = Output(Array(Signed(8), size))
        slice_out = Output(Array(Signed(8), 3))
        slice_element_out = Output(Signed(8))
        bits_out = Output(Unsigned(2))
        pixel_out = Output(_ArrPixel)
        nested_out = Output(Unsigned(4))

        def body(self):
            for idx in range(size):
                element = getattr(self.number_out, f"element_{idx}")
                element <<= self.numbers[idx]
            self.slice_out <<= self.numbers[4:2]
            self.slice_element_out <<= self.numbers[4:2][1]
            self.bits_out <<= self.numbers[1][2:1]
            self.pixel_out <<= self.pixels[1]
            self.nested_out <<= self.nested[2][1]

        def simulate(self) -> TSimEvent:
            self.numbers <<= tuple(10 * idx - 50 for idx in range(size))
            for idx in range(3):
                pixel = getattr(self.pixels, f"element_{idx}")
                pixel.valid <<= idx & 1
                pixel.value <<= idx + 4
                getattr(self.nested, f"element_{idx}").__ilshift__((idx, idx + 8))
            yield 10
            for idx in range(size):
                assert getattr(self.number_out, f"element_{idx}").sim_value == 10 * idx - 50
                assert self.numbers[idx].sim_value == 10 * idx - 50 # The same, but within the simulation
            assert [self.slice_out[idx].sim_value for idx in range(3)] == [-30, -20, -10]
            assert self.slice_element_out.sim_value == -20
            assert self.bits_out.sim_value == (-40 >> 1) & 3
            assert (self.pixel_out.valid.sim_value, self.pixel_out.value.sim_value) == (1, 5)
            assert self.nested_out.sim_value == 10
            numbers = getattr(self.numbers, "element_3")
            numbers <<= None
            yield 10
            assert self.slice_out[1].sim_value is None
            assert self.slice_out[2].sim_value == -10

    test.simulation(top, "test_array_read_sim")


@pytest.mark.parametrize("key", (4, -1, slice(4, 2), slice(1, -1)), ids=str)
def test_array_read_out_of_bounds(key):
    class top(Module):
        out_port = Output()
        in1 = Input(MyArray)

        def body(self):
            self.out_port <<= self.in1[key]

    with pytest.raises(SyntaxErrorException) as error:
        with Netlist().elaborate():
            top()
    assert "is out of bounds for an Array of 4 elements" in " ".join(str(error.value).split())


def test_array_of_struct_sub_instance():
    # An Array of Structs on a sub-instance's port: the instance binds only the leaf members
    # (the element structs aren't ports in the SystemVerilog)
    class inner(Module):
        in1 = Input(Unsigned(3))
        out_port = Output(Array(_ArrPixel, 2))

        def body(self):
            for idx in range(2):
                element = getattr(self.out_port, f"element_{idx}")
                element.valid <<= self.in1[idx]
                element.value <<= self.in1 ^ idx

    class top(Module):
        in1 = Input(Unsigned(3))
        out_port = Output(Array(_ArrPixel, 2))

        def body(self):
            self.u = inner()
            self.u.in1 <<= self.in1
            self.out_port <<= self.u.out_port

    test.rtl_generation(top, inspect.currentframe().f_code.co_name)


def test_array_element_assign_sim():
    """Elements are assigned through their index, with elements that are numbers, structs and arrays"""
    size = 12 # More than 10: element_10 must not be taken for element_2
    class inner(Module):
        in1 = Input(Array(Unsigned(8), 2))
        out_port = Output(Unsigned(8))
        def body(self):
            self.out_port <<= self.in1.element_0 ^ self.in1.element_1

    class top(Module):
        in1 = Input(Unsigned(8))
        pixel = Input(_ArrPixel)
        pair = Input(Array(Unsigned(8), 2))
        numbers = Output(Array(Unsigned(8), size))
        bits = Output(Array(Unsigned(8), 2))
        pixels = Output(Array(_ArrPixel, 2))
        nested = Output(Array(Array(Unsigned(8), 2), 2))
        ranges = Output(Array(Unsigned(8), 5))
        late = Output()
        inner_out = Output(Unsigned(8))

        def body(self):
            for idx in range(size):
                self.numbers[idx] <<= self.in1 ^ idx
            self.bits[0][7:4] <<= self.in1[3:0]
            self.bits[0][3:0] <<= self.in1[7:4]
            self.bits[1] <<= 42
            self.pixels[1] <<= self.pixel
            untyped = Wire() # Gets its type after it's used
            self.pixels[0] <<= untyped
            untyped <<= self.pixel
            self.nested[0] <<= self.pair
            self.nested[1][0] <<= self.in1
            self.nested[1][1] <<= self.pair.element_0
            self.ranges[2:1] <<= self.pair
            self.ranges[4:3][1] <<= self.in1
            self.ranges[4:3][0] <<= 3
            self.ranges[0] <<= 0
            self.late[0] <<= self.in1
            self.late[1] <<= 1
            self.late.set_net_type(Array(Unsigned(8), 2))
            self.u = inner()
            self.u.in1[1] <<= 1
            self.u.in1[0] <<= self.in1
            self.inner_out <<= self.u.out_port

        def simulate(self) -> TSimEvent:
            def values(array):
                return [member.sim_value for member, _ in array.get_member_junctions().values()]
            for value in (0xa5, 0x3c):
                self.in1 <<= value
                self.pixel.valid <<= value & 1
                self.pixel.value <<= value & 7
                self.pair <<= (value + 1, value + 2)
                yield 10
                assert values(self.numbers) == [value ^ idx for idx in range(size)]
                assert values(self.bits) == [value >> 4 | (value & 15) << 4, 42]
                for pixel, _ in self.pixels.get_member_junctions().values():
                    assert (pixel.valid.sim_value, pixel.value.sim_value) == (value & 1, value & 7)
                assert values(self.nested.element_0) == [value + 1, value + 2]
                assert values(self.nested.element_1) == [value, value + 1]
                assert values(self.ranges) == [0, value + 1, value + 2, 3, value]
                assert values(self.late) == [value, 1]
                assert self.inner_out.sim_value == value ^ 1

    test.simulation(top, "test_array_element_assign_sim")


class _ArrReq(ReadyValid):
    data = Unsigned(4)

def test_array_element_members_sim():
    """
    An element picked by a constant index is the element itself, so its members can be read and assigned,
    reversed ones too, on inputs, outputs and sub-instance ports, and 'array[idx] <<= x' works in simulation
    """
    size = 3
    class inner(Module):
        reqs = Input(Array(_ArrReq, size))
        rsps = Output(Array(_ArrReq, size))
        def body(self):
            for idx in range(size):
                self.rsps[idx].valid <<= self.reqs[idx].valid
                self.rsps[idx].data <<= (self.reqs[idx].data + idx)[3:0]
                self.reqs[idx].ready <<= self.rsps[idx].ready

    class top(Module):
        reqs = Input(Array(_ArrReq, size))
        rsps = Output(Array(_ArrReq, size))
        sel = Input(Unsigned(2))
        picked = Output(Unsigned(4))
        def body(self):
            self.u = inner()
            for idx in range(size):
                self.u.reqs[idx] <<= self.reqs[idx]
            self.rsps <<= self.u.rsps
            # A variable index still goes through the slicer
            self.picked <<= Select(self.sel, self.reqs[0].data, self.reqs[1].data, self.reqs[2].data)

        def simulate(self) -> TSimEvent:
            for value in (3, 9):
                for idx in range(size):
                    self.reqs[idx].valid <<= (value + idx) & 1
                    self.reqs[idx].data <<= value
                    self.rsps[idx].ready <<= idx & 1
                self.sel <<= value & 1
                yield 10
                for idx in range(size):
                    assert self.rsps[idx].valid.sim_value == (value + idx) & 1
                    assert self.rsps[idx].data.sim_value == (value + idx) & 15
                    assert self.reqs[idx].ready.sim_value == idx & 1
                assert self.picked.sim_value == value

    test.simulation(top, "test_array_element_members_sim")


def test_array_element_members_rtl():
    class top(Module):
        reqs = Input(Array(_ArrReq, 2))
        rsp = Output(_ArrReq)
        def body(self):
            self.rsp.valid <<= self.reqs[0].valid | self.reqs[1].valid
            self.rsp.data <<= Select(self.reqs[0].valid, self.reqs[1].data, self.reqs[0].data)
            self.reqs[0].ready <<= self.rsp.ready
            self.reqs[1].ready <<= self.rsp.ready & ~self.reqs[0].valid

    test.rtl_generation(top, inspect.currentframe().f_code.co_name)


class _HoldArray(Module):
    clk = ClkPort()
    load = Input(logic)
    in_array = Input(MyArray)
    out_port = Output(MyArray)
    def body(self):
        state = Wire(MyArray)
        state <<= Reg(Select(self.load, state, self.in_array))
        self.out_port <<= state

def test_array_select_reg_rtl():
    test.rtl_generation(_HoldArray, inspect.currentframe().f_code.co_name)

def test_array_select_reg_sim():
    class top(_HoldArray):
        def simulate(self) -> TSimEvent:
            expected = None
            self.clk <<= 0
            for cycle, load in enumerate((1, 0, 0, 1, 1, 0)):
                values = tuple(cycle * 10 + idx for idx in range(4))
                self.load <<= load
                for idx in range(4):
                    self.in_array[idx] <<= values[idx]
                yield 5
                self.clk <<= 1
                yield 5
                if load:
                    expected = values
                assert tuple(self.out_port[idx].sim_value for idx in range(4)) == expected
                self.clk <<= 0

    test.simulation(top, inspect.currentframe().f_code.co_name)

@pytest.mark.parametrize("first, second, message", (
    (MyArray, Array(Unsigned(8), 5), "only supported on Arrays of the same type"),
    (MyArray, Array(Signed(8), 4), "only supported on Arrays of the same type"),
    (Array(_ArrReq, 2), Array(_ArrReq, 2), "not supported on Arrays of interfaces with reversed members"),
))
def test_invalid_array_select(first, second, message):
    class top(Module):
        a = Input(first)
        b = Input(second)
        sel = Input(logic)
        out_port = Output(first)
        def body(self):
            self.out_port <<= Select(self.sel, self.a, self.b)

    with pytest.raises(SyntaxErrorException) as error:
        with Netlist().elaborate():
            top()
    assert message in " ".join(str(error.value).split())


class _StructOfInterface(Struct):
    index = Unsigned(2)
    req = _ArrReq

class _StructOfInterfaces(Struct):
    reqs = Array(_ArrReq, 2)

@pytest.mark.parametrize("select", (
    lambda sel, a, b: Select(sel, a, b),
    lambda sel, a, b: SelectOne(sel, a, default_port=b),
    lambda sel, a, b: SelectFirst(sel, a, default_port=b),
), ids=("Select", "SelectOne", "SelectFirst"))
@pytest.mark.parametrize("net_type", (_StructOfInterface, _StructOfInterfaces), ids=lambda net_type: net_type.__name__)
def test_invalid_struct_select(net_type, select):
    """The reversed members would be driven in the wrong direction"""
    class top(Module):
        a = Input(net_type)
        b = Input(net_type)
        sel = Input(logic)
        out_port = Output(net_type)
        def body(self):
            self.out_port <<= select(self.sel, self.a, self.b)

    with pytest.raises(SyntaxErrorException) as error:
        with Netlist().elaborate():
            top()
    assert "not supported on structs that contain interfaces with reversed members" in " ".join(str(error.value).split())


def test_invalid_interface_in_generic_reg():
    """The type of the struct doesn't tell that it has an interface in it"""
    class generic_struct(Struct):
        index = Unsigned(2)
        data = GenericMember

    class top(Module):
        clk = ClkPort()
        index = Input(Unsigned(2))
        req = Input(_ArrReq)
        out_index = Output(Unsigned(2))
        def body(self):
            value, stored = Wire(generic_struct), Wire(generic_struct)
            value.index <<= self.index
            value.data <<= self.req
            stored <<= Reg(value)
            self.out_index <<= stored.index

    with pytest.raises(SyntaxErrorException) as error:
        with Netlist().elaborate():
            top()
    assert "A register can't store" in " ".join(str(error.value).split())

@pytest.mark.parametrize("store, message", (
    (lambda s, value: Reg(value), "A register can't store"),
    (lambda s, value: NegReg(value, clock_en=s.en), "A register can't store"),
    (lambda s, value: LatchReg(value, enable=s.en), "A register can't store"),
    (lambda s, value: CdcReg()(value), "A register can't store"),
    (lambda s, value: HighLatch(value, latch_port=s.en), "A latch can't store"),
    (lambda s, value: LowLatch(value, latch_port=s.en), "A latch can't store"),
), ids=("Reg", "NegReg", "LatchReg", "CdcReg", "HighLatch", "LowLatch"))
@pytest.mark.parametrize("net_type", (_ArrReq, _StructOfInterface, _StructOfInterfaces, Array(_ArrReq, 2)), ids=lambda net_type: net_type.__name__)
def test_invalid_interface_reg(net_type, store, message):
    """The reversed members would be driven in the wrong direction"""
    class top(Module):
        clk = ClkPort()
        en = Input(logic)
        in_port = Input(net_type)
        out_port = Output(net_type)
        def body(self):
            self.out_port <<= store(self, self.in_port)

    with pytest.raises(SyntaxErrorException) as error:
        with Netlist().elaborate():
            top()
    assert message in " ".join(str(error.value).split())


class _Handshake(Interface):
    data = Unsigned(3)
    ready = Reverse(logic)

class _NoHandshake(Interface):
    data = Unsigned(3)
    valid = logic

def _convert(input_type, output_type, convert):
    class top(Module):
        in1 = Input(input_type)
        out1 = Output(output_type)
        def body(self):
            self.out1 <<= convert(self.in1)
    with Netlist().elaborate() as netlist:
        top()
    rtl = StrStream()
    netlist.generate(SystemVerilog(rtl))
    return str(rtl)

def test_array_number_conversion_sim():
    """
    Every element is where a slice with its index is. The same goes for Arrays in Structs, which start with their first member.
    """
    class WithArray(Struct):
        flags = Array(logic, 3)
        numbers = Array(Signed(4), 2)
        last = Unsigned(2)
    class top(Module):
        in1 = Input(Unsigned(13))
        bits = Output(Array(logic, 13))
        members = Output(WithArray)
        back = Output(Unsigned(13))
        def body(self):
            self.bits <<= explicit_adapt(self.in1, Array(logic, 13))
            self.members <<= explicit_adapt(self.in1, WithArray)
            self.back <<= explicit_adapt(self.members, Unsigned(13))
        def simulate(self):
            for value in (0, 1, 0x1234, 0x0f0f, 0x1fff, 0x0aa9):
                self.in1 <<= value
                yield 10
                signed = lambda bits: bits - 16 if bits > 7 else bits
                assert [self.bits[idx].sim_value for idx in range(13)] == [value >> idx & 1 for idx in range(13)]
                assert [self.members.flags[idx].sim_value for idx in range(3)] == [value >> idx & 1 for idx in range(3)]
                assert [self.members.numbers[idx].sim_value for idx in range(2)] == [signed(value >> 3 & 15), signed(value >> 7 & 15)]
                assert self.members.last.sim_value == value >> 11
                assert self.back.sim_value == value
                checked.append(value)
    checked = []
    with Netlist().elaborate() as netlist:
        top()
    netlist.simulate(False)
    assert len(checked) == 6

def test_array_number_conversion():
    """
    Arrays are converted the same way as a Struct with the same members
    """
    array, number = Array(Signed(4), 3), Unsigned(12)
    to_number = "assign out1 = {in1_element_2, in1_element_1, in1_element_0};"
    from_number = "assign {out1_element_2, out1_element_1, out1_element_0} = in1;"
    assert to_number in _convert(array, number, lambda value: explicit_adapt(value, number))
    assert to_number in _convert(array, number, number)
    assert from_number in _convert(number, array, lambda value: explicit_adapt(value, array))
    assert from_number in _convert(number, array, array)
    assert from_number in _convert(number, array, lambda value: value)
    # Interfaces are fine as long as every member goes the same way
    assert "{in1_element_1_valid, in1_element_1_data, in1_element_0_valid, in1_element_0_data}" in _convert(Array(_NoHandshake, 2), Unsigned(8), Unsigned(8))

@pytest.mark.parametrize("input_type, output_type, convert, message", (
    (Array(Unsigned(4), 2), Unsigned(8), lambda value: value, "Can't generate adaptor"),
    (Array(Unsigned(4), 2), Array(Unsigned(2), 4), lambda value: value, "Can't generate adaptor"),
    (Unsigned(9), Array(Unsigned(4), 2), Array(Unsigned(4), 2), "Can't convert a Number of 9 bits into Array_Unsigned(4)[2], which has only 8 bits"),
    (Unsigned(8), Array(_Handshake, 2), Array(_Handshake, 2), "Can't generate adaptor"),
    (Array(_Handshake, 2), Unsigned(8), Unsigned(8), "Can't generate adaptor"),
), ids=("implicit", "implicit_array", "too_wide", "to_reversed", "from_reversed"))
def test_invalid_array_number_conversion(input_type, output_type, convert, message):
    with pytest.raises(SyntaxErrorException) as error:
        _convert(input_type, output_type, convert)
    assert message in " ".join(str(error.value).split())

def _assign_out_of_range(self): self.out_port[4] <<= self.in1
def _assign_negative(self): self.out_port[-1] <<= self.in1
def _assign_element_twice(self):
    self.out_port[1] <<= self.in1
    self.out_port[1] <<= self.in1
def _assign_index_and_member(self):
    self.out_port.element_1 <<= self.in1
    self.out_port[1] <<= self.in1
def _assign_array_then_element(self):
    self.out_port <<= self.in_array
    self.out_port[1] <<= self.in1
def _assign_element_then_array(self):
    self.out_port[1] <<= self.in1
    self.out_port <<= self.in_array
def _assign_range_size(self): self.out_port[2:0] <<= self.in_array
def _assign_range_number(self): self.out_port[2:0] <<= self.in1
def _assign_struct_index(self): self.out_struct[0] <<= self.in1

@pytest.mark.parametrize("body, message", (
    (_assign_out_of_range, "Slice [4] is out of bounds for an Array of 4 elements"),
    (_assign_negative, "Slice [-1] is out of bounds for an Array of 4 elements"),
    (_assign_element_twice, "is already bound to"),
    (_assign_index_and_member, "is already bound to"),
    (_assign_array_then_element, "is already bound to"),
    (_assign_element_then_array, "is already bound to"),
    (_assign_range_size, "Only an Array of 3 elements can be assigned to this slice"),
    (_assign_range_number, "Only an Array of 3 elements can be assigned to this slice"),
    (_assign_struct_index, "can't be assigned through an index"),
), ids=lambda param: param.__name__ if callable(param) else "")
def test_invalid_array_element_assign(body, message):
    """None of these should be silently ignored"""
    top = type("top", (Module, ), {
        "in1": Input(Unsigned(8)), "in_array": Input(MyArray), "out_port": Output(MyArray), "out_struct": Output(_ArrPixel), "body": body
    })
    with pytest.raises(SyntaxErrorException) as error:
        with Netlist().elaborate():
            top()
    assert message in " ".join(str(error.value).split())

def test_array_iterate():
    """Going through the elements works as it does for the bits of a number: on both sides of an assignment, and in simulation"""
    class top(Module):
        numbers = Input(MyArray)
        pixels = Input(Array(_ArrPixel, 3))
        sel = Input(Unsigned(2))
        selected = Output(Unsigned(8))
        reversed_out = Output(MyArray)
        any_valid = Output(logic)
        size = Output(Unsigned(4))

        def body(self):
            self.selected <<= Select(self.sel, *self.numbers)
            for target, source in zip(self.reversed_out, reversed(tuple(self.numbers))):
                target <<= source
            self.any_valid <<= or_gate(*(pixel.valid for pixel in self.pixels))
            self.size <<= len(self.numbers) + len(self.pixels)

        def simulate(self):
            for idx, element in enumerate(self.numbers):
                element <<= 10 + idx
            for valid_idx in range(4):
                for idx, pixel in enumerate(self.pixels):
                    pixel.valid <<= idx == valid_idx
                self.sel <<= valid_idx
                yield 10
                assert self.selected.sim_value == 10 + valid_idx
                assert self.any_valid.sim_value == (valid_idx < 3)
                assert [element.sim_value for element in self.reversed_out] == [13, 12, 11, 10]
                assert self.size.sim_value == 7

    test.simulation(top, inspect.currentframe().f_code.co_name)


if __name__ == "__main__":
    test_array_assign()
    test_array_slice1()
