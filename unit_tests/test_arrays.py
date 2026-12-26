#!/usr/bin/python3
import sys
from pathlib import Path
sys.path.append(str(Path(__file__).parent / ".."))

from typing import *

from silicon import *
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


@pytest.mark.skip(reason="This test is broken at the moment: we'll have to fix it as we get to rework Composites in general and Arrays in particular")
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


if __name__ == "__main__":
    test_array_assign()
    #test_array_slice1()
