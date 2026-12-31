#!/usr/bin/python3
import re
import sys
from pathlib import Path
sys.path.append(str(Path(__file__).parent / ".."))

from typing import *

from silicon import *
from silicon.back_end import StrStream
from silicon.memory import _BasicMemory, init_mem

from test_utils import *
import pytest

import inspect
import os

def test_single_port_ram_no_ports(mode: str = "rtl"):
    config = MemoryConfig(
        (MemoryPortConfig(
            addr_type = Unsigned(8),
            data_type = Unsigned(8),
            registered_input = True,
            registered_output = False
        ),),
        init_content = None
    )

    if mode == "rtl":
        with ExpectError(SyntaxErrorException):
            test.rtl_generation(Memory(config), inspect.currentframe().f_code.co_name)

def _test_single_port_ram(mode: str, registered_input: bool, registered_output: bool):

    class Top(Module):
        data_in = Input(Unsigned(8))
        data_out = Output(Unsigned(8))
        addr = Input(Unsigned(8))
        write_en = Input(logic)
        clk = ClkPort()

        def body(self):
            config = MemoryConfig(
                (MemoryPortConfig(
                    addr_type = self.addr.get_net_type(),
                    data_type = self.data_in.get_net_type(),
                    registered_input = registered_input,
                    registered_output = registered_output
                ),),
                init_content = None
            )
            mem = Memory(config)
            mem.data_in <<= self.data_in
            self.data_out <<= mem.data_out
            mem.addr <<= self.addr
            mem.write_en <<= self.write_en

        def simulate(self) -> TSimEvent:
            def clk() -> int:
                yield 10
                self.clk <<= ~self.clk
                yield 10
                self.clk <<= ~self.clk
                yield 0

            self.clk <<= 1
            self.write_en <<= 0
            yield 10
            for i in range(10):
                yield from clk()
            self.data_in <<= 0
            self.addr <<= 0
            self.write_en <<= 1
            yield from clk()
            self.addr <<= 1
            self.write_en <<= 0
            yield from clk()
            if registered_input:
                yield from clk()
            assert self.data_in.sim_value == 0
            yield from clk()
            self.write_en <<= 1
            self.data_in <<= 3
            yield from clk()
            if registered_input:
                yield from clk()
            assert self.data_in.sim_value == 3
            yield from clk()


    if mode == "rtl":
        test.rtl_generation(Top, inspect.currentframe().f_back.f_code.co_name)
    else:
        test.simulation(Top, "_test_single_port_ram")

def test_single_port_ram_ff(mode: str = "rtl"):
    _test_single_port_ram(mode, False, False)

def test_single_port_ram_ft(mode: str = "rtl"):
    _test_single_port_ram(mode, False, True)

def test_single_port_ram_tf(mode: str = "rtl"):
    _test_single_port_ram(mode, True, False)

def test_single_port_ram_tt(mode: str = "rtl"):
    _test_single_port_ram(mode, True, True)





def test_single_port_async_rom(mode: str = "rtl"):

    class Top(Module):
        data_out = Output(Unsigned(8))
        addr = Input(Unsigned(8))
        clk = ClkPort()

        def body(self):
            config = MemoryConfig(
                (MemoryPortConfig(
                    addr_type = self.addr.get_net_type(),
                    data_type = self.data_out.get_net_type(),
                    registered_input = False,
                    registered_output = False
                ),),
                init_content = "xxx.bin"
            )
            mem = Memory(config)
            self.data_out <<= mem.data_out
            mem.addr <<= self.addr

    if mode == "rtl":
        test.rtl_generation(Top, inspect.currentframe().f_code.co_name)

def test_single_port_rom(mode: str = "rtl"):

    class Top(Module):
        data_out = Output(Unsigned(8))
        addr = Input(Unsigned(8))
        clk = ClkPort()

        def body(self):
            config = MemoryConfig(
                (MemoryPortConfig(
                    addr_type = self.addr.get_net_type(),
                    data_type = self.data_out.get_net_type(),
                    registered_input = True,
                    registered_output = False
                ),),
                init_content = "xxx.bin"
            )
            mem = Memory(config)
            self.data_out <<= mem.data_out
            mem.addr <<= self.addr

    if mode == "rtl":
        test.rtl_generation(Top, inspect.currentframe().f_code.co_name)

def test_single_port_rom2(mode: str = "rtl"):

    class Top(Module):
        data_out = Output(Unsigned(8))
        addr = Input(Unsigned(8))
        clk = ClkPort()

        def body(self):
            def rom_content(data_bits, addr_bits):
                i = 0
                while True:
                    yield i
                    i += 1

            config = MemoryConfig(
                (MemoryPortConfig(
                    addr_type = self.addr.get_net_type(),
                    data_type = self.data_out.get_net_type(),
                    registered_input = True,
                    registered_output = False
                ),),
                init_content = rom_content
            )
            mem = Memory(config)
            self.data_out <<= mem.data_out
            mem.addr <<= self.addr

    if mode == "rtl":
        test.rtl_generation(Top, inspect.currentframe().f_code.co_name)

def test_single_port_rom3(mode: str = "rtl"):

    class Top(Module):
        data_out = Output(Unsigned(8))
        addr = Input(Unsigned(8))
        clk = ClkPort()

        def body(self):
            def rom_content(data_bits, addr_bits):
                i = 0
                for data in range(20):
                    yield i
                    i += 1

            config = MemoryConfig(
                (MemoryPortConfig(
                    addr_type = self.addr.get_net_type(),
                    data_type = self.data_out.get_net_type(),
                    registered_input = True,
                    registered_output = False
                ),),
                init_content = rom_content
            )
            mem = Memory(config)
            self.data_out <<= mem.data_out
            mem.addr <<= self.addr

    if mode == "rtl":
        test.rtl_generation(Top, inspect.currentframe().f_code.co_name)

def test_single_port_rom4(mode: str = "rtl"):

    class Top(Module):
        data_out = Output(Unsigned(8))
        addr = Input(Unsigned(8))
        clk = ClkPort()

        def body(self):
            def rom_content(data_bits, addr_bits):
                i = 0
                for data in range(20):
                    yield i
                    i += 1

            config = MemoryConfig(
                (MemoryPortConfig(
                    addr_type = self.addr.get_net_type(),
                    data_type = self.data_out.get_net_type(),
                    registered_input = True,
                    registered_output = True
                ),),
                init_content = rom_content
            )
            mem = Memory(config)
            self.data_out <<= mem.data_out
            mem.addr <<= self.addr

    if mode == "rtl":
        test.rtl_generation(Top, inspect.currentframe().f_code.co_name)

READ_WRITE = 3
READ = 1
WRITE = 2
def _test_simple_dual_port_ram(mode: str, registered_input_a: bool, registered_output_a: bool, registered_input_b: bool, registered_output_b: bool, port_a: int = READ_WRITE, port_b: int = READ_WRITE):

    class Top(Module):
        data_in_a = Input(Unsigned(14))
        data_out_a = Output(Unsigned(14))
        data_in_b = Input(Unsigned(14))
        data_out_b = Output(Unsigned(14))
        addr_a = Input(Unsigned(6))
        addr_b = Input(Unsigned(6))
        write_en_a = Input(logic)
        write_en_b = Input(logic)
        clk = ClkPort()

        def body(self):
            config = MemoryConfig(
                (MemoryPortConfig(
                    addr_type = self.addr_a.get_net_type(),
                    data_type = self.data_in_a.get_net_type(),
                    registered_input = registered_input_a,
                    registered_output = registered_output_a
                ),
                MemoryPortConfig(
                    addr_type = self.addr_b.get_net_type(),
                    data_type = self.data_in_b.get_net_type(),
                    registered_input = registered_input_b,
                    registered_output = registered_output_b
                ),),
                init_content = "config.bin"
            )
            mem = Memory(config)
            if port_a & READ != 0:
                self.data_out_a <<= mem.port1_data_out
            if port_a & WRITE != 0:
                mem.port1_data_in <<= self.data_in_a
                mem.port1_write_en <<= self.write_en_a
            mem.port1_addr <<= self.addr_a

            if port_b & READ != 0:
                self.data_out_b <<= mem.port2_data_out
            if port_b & WRITE != 0:
                mem.port2_data_in <<= self.data_in_b
                mem.port2_write_en <<= self.write_en_b
            mem.port2_addr <<= self.addr_b


        def simulate(self, simulator) -> TSimEvent:
            def clk() -> int:
                yield 10
                self.clk <<= ~self.clk
                yield 10
                self.clk <<= ~self.clk
                yield 0

            self.clk <<= 1
            self.write_en_a <<= 0
            self.write_en_b <<= 0
            for i in range(10):
                yield from clk()
            # Write from port a
            self.write_en_a <<= 1
            self.write_en_b <<= 0
            for i in range(10):
                self.data_in_a <<= i
                self.addr_a <<= i
                yield from clk()

            # Write from port b
            self.write_en_a <<= 0
            self.write_en_b <<= 1
            for i in range(10,20):
                self.data_in_b <<= i
                self.addr_b <<= i
                yield from clk()

            # Write from port a, read from port b
            self.write_en_a <<= 1
            self.write_en_b <<= 0
            for i in range(10):
                self.data_in_b <<= None
                data = i+0x100
                old_data = i
                self.data_in_a <<= data
                self.addr_a <<= i
                self.addr_b <<= i
                simulator.log(f"set addr to {i}")
                yield from clk()
                simulator.log(f"testing")
                # There's a one-cycle latency in getting the data back, so can't test the first loop in this simple manner
                #if i > 0:
                #    if read_new_data_a and read_new_data_b:
                #        assert self.data_out_a == new_data, f"{self.data_out_a} == {new_data} failed"
                #        assert self.data_out_b == new_old_data, f"{self.data_out_b} == {new_old_data} failed"
                #    elif not read_new_data_a and read_new_data_b:
                #        assert self.data_out_a == new_old_data, f"{self.data_out_a} == {new_data} failed"
                #        assert self.data_out_b == new_data, f"{self.data_out_b} == {new_old_data} failed"
                #    elif read_new_data_a and not read_new_data_b:
                #        assert self.data_out_a == new_data, f"{self.data_out_a} == {new_data} failed"
                #        assert self.data_out_b == new_old_data, f"{self.data_out_b} == {new_old_data} failed"
                #    else:
                #        assert self.data_out_a == new_old_data, f"{self.data_out_a} == {new_data} failed"
                #        assert self.data_out_b == new_old_data, f"{self.data_out_b} == {new_old_data} failed"
                new_data = data
                new_old_data = old_data

            self.write_en_a <<= 0
            self.write_en_b <<= 1
            for i in range(10):
                self.data_in_a <<= None
                data = i+0x200
                old_data = i+0x100
                self.data_in_b <<= data
                self.addr_a <<= i
                self.addr_b <<= i
                simulator.log(f"set addr to {i}")
                yield from clk()
                simulator.log(f"testing")
                #if i > 0:
                #    if read_new_data_a and read_new_data_b:
                #        assert self.data_out_a == new_old_data, f"{self.data_out_a} == {new_data} failed"
                #        assert self.data_out_b == new_data, f"{self.data_out_b} == {new_data} failed"
                #    elif not read_new_data_a and read_new_data_b:
                #        assert self.data_out_a == new_old_data, f"{self.data_out_a} == {new_data} failed"
                #        assert self.data_out_b == new_data, f"{self.data_out_b} == {new_data} failed"
                #    elif read_new_data_a and not read_new_data_b:
                #        assert self.data_out_a == new_data, f"{self.data_out_a} == {new_data} failed"
                #        assert self.data_out_b == new_old_data, f"{self.data_out_b} == {new_old_data} failed"
                #    else:
                #        assert self.data_out_a == new_old_data, f"{self.data_out_a} == {new_data} failed"
                #        assert self.data_out_b == new_old_data, f"{self.data_out_b} == {new_old_data} failed"
                new_data = data
                new_old_data = old_data

    if mode == "rtl":
        test.rtl_generation(Top, inspect.currentframe().f_back.f_code.co_name)
    else:
        test.simulation(Top, inspect.currentframe().f_back.f_code.co_name)


def test_simple_dual_port_ram_ffff(mode: str = "rtl"):
    _test_simple_dual_port_ram(mode, False, False, False, False)

def test_simple_dual_port_ram_ffft(mode: str = "rtl"):
    _test_simple_dual_port_ram(mode, False, False, False, True)

def test_simple_dual_port_ram_fftf(mode: str = "rtl"):
    _test_simple_dual_port_ram(mode, False, False, True, False)

def test_simple_dual_port_ram_fftt(mode: str = "rtl"):
    _test_simple_dual_port_ram(mode, False, False, True, True)

def test_simple_dual_port_ram_ftff(mode: str = "rtl"):
    _test_simple_dual_port_ram(mode, False, True, False, False)

def test_simple_dual_port_ram_ftft(mode: str = "rtl"):
    _test_simple_dual_port_ram(mode, False, True, False, True)

def test_simple_dual_port_ram_fttf(mode: str = "rtl"):
        _test_simple_dual_port_ram(mode, False, True, True, False)

def test_simple_dual_port_ram_fttt(mode: str = "rtl"):
    _test_simple_dual_port_ram(mode, False, True, True, True)

def test_simple_dual_port_ram_tfff(mode: str = "rtl"):
    _test_simple_dual_port_ram(mode, True, False, False, False)

def test_simple_dual_port_ram_tfft(mode: str = "rtl"):
    _test_simple_dual_port_ram(mode, True, False, False, True)

def test_simple_dual_port_ram_tftf(mode: str = "rtl"):
    _test_simple_dual_port_ram(mode, True, False, True, False)

def test_simple_dual_port_ram_tftt(mode: str = "rtl"):
    _test_simple_dual_port_ram(mode, True, False, True, True)

def test_simple_dual_port_ram_ttff(mode: str = "rtl"):
    _test_simple_dual_port_ram(mode, True, True, False, False)

def test_simple_dual_port_ram_ttft(mode: str = "rtl"):
    _test_simple_dual_port_ram(mode, True, True, False, True)

def test_simple_dual_port_ram_tttf(mode: str = "rtl"):
    _test_simple_dual_port_ram(mode, True, True, True, False)

def test_simple_dual_port_ram_tttt(mode: str = "rtl"):
    _test_simple_dual_port_ram(mode, True, True, True, True)

def test_simple_dual_port_ram_rw(mode: str = "rtl"):
    _test_simple_dual_port_ram(mode, True, False, True, False, READ, WRITE)






def test_simple_dual_port_ram_sim(mode = "sim", read_new_data_a = True, read_new_data_b = True):

    class Top(Module):
        data_in_a = Input(Unsigned(14))
        data_out_a = Output(Unsigned(14))
        data_in_b = Input(Unsigned(14))
        data_out_b = Output(Unsigned(14))
        addr_a = Input(Unsigned(6))
        addr_b = Input(Unsigned(6))
        write_en_a = Input(logic)
        write_en_b = Input(logic)
        clk = ClkPort()

        def body(self):
            # This config reads new data
            config = MemoryConfig(
                (MemoryPortConfig(
                    addr_type = self.addr_a.get_net_type(),
                    data_type = self.data_in_a.get_net_type(),
                    registered_input = read_new_data_a,
                    registered_output = not read_new_data_a
                ),
                MemoryPortConfig(
                    addr_type = self.addr_b.get_net_type(),
                    data_type = self.data_in_b.get_net_type(),
                    registered_input = read_new_data_b,
                    registered_output = not read_new_data_b
                ),),
                init_content = "config.bin"
            )
            mem = Memory(config)
            self.data_out_a <<= mem.port1_data_out
            mem.port1_data_in <<= self.data_in_a
            mem.port1_write_en <<= self.write_en_a
            mem.port1_addr <<= self.addr_a

            self.data_out_b <<= mem.port2_data_out
            mem.port2_data_in <<= self.data_in_b
            mem.port2_write_en <<= self.write_en_b
            mem.port2_addr <<= self.addr_b

        def simulate(self, simulator) -> TSimEvent:
            def clk() -> int:
                yield 10
                self.clk <<= ~self.clk
                yield 10
                self.clk <<= ~self.clk
                yield 0

            self.clk <<= 1
            self.write_en_a <<= 0
            self.write_en_b <<= 0
            for i in range(10):
                yield from clk()
            # Write from port a
            self.write_en_a <<= 1
            self.write_en_b <<= 0
            for i in range(10):
                self.data_in_a <<= i
                self.addr_a <<= i
                yield from clk()

            # Write from port b
            self.write_en_a <<= 0
            self.write_en_b <<= 1
            for i in range(10,20):
                self.data_in_b <<= i
                self.addr_b <<= i
                yield from clk()

            # Write from port a, read from port b
            self.write_en_a <<= 1
            self.write_en_b <<= 0
            for i in range(10):
                self.data_in_b <<= None
                data = i+0x100
                old_data = i
                self.data_in_a <<= data
                self.addr_a <<= i
                self.addr_b <<= i
                simulator.log(f"set addr to {i}")
                yield from clk()
                simulator.log(f"testing")
                # There's a one-cycle latency in getting the data back, so can't test the first loop in this simple manner
                if i > 0:
                    if read_new_data_a and read_new_data_b:
                        assert self.data_out_a == new_data, f"{self.data_out_a} == {new_data} failed"
                        assert self.data_out_b == new_data, f"{self.data_out_b} == {new_data} failed"
                    elif not read_new_data_a and read_new_data_b:
                        assert self.data_out_a == new_old_data, f"{self.data_out_a} == {new_data} failed"
                        assert self.data_out_b == new_data, f"{self.data_out_b} == {new_old_data} failed"
                    elif read_new_data_a and not read_new_data_b:
                        assert self.data_out_a == new_data, f"{self.data_out_a} == {new_data} failed"
                        assert self.data_out_b == new_old_data, f"{self.data_out_b} == {new_old_data} failed"
                    else:
                        assert self.data_out_a == new_old_data, f"{self.data_out_a} == {new_data} failed"
                        assert self.data_out_b == new_old_data, f"{self.data_out_b} == {new_old_data} failed"
                new_data = data
                new_old_data = old_data

            self.write_en_a <<= 0
            self.write_en_b <<= 1
            for i in range(10):
                self.data_in_a <<= None
                data = i+0x200
                old_data = i+0x100
                self.data_in_b <<= data
                self.addr_a <<= i
                self.addr_b <<= i
                simulator.log(f"set addr to {i}")
                yield from clk()
                simulator.log(f"testing")
                if i > 0:
                    if read_new_data_a and read_new_data_b:
                        assert self.data_out_a == new_data, f"{self.data_out_a} == {new_data} failed"
                        assert self.data_out_b == new_data, f"{self.data_out_b} == {new_data} failed"
                    elif not read_new_data_a and read_new_data_b:
                        assert self.data_out_a == new_old_data, f"{self.data_out_a} == {new_data} failed"
                        assert self.data_out_b == new_data, f"{self.data_out_b} == {new_data} failed"
                    elif read_new_data_a and not read_new_data_b:
                        assert self.data_out_a == new_data, f"{self.data_out_a} == {new_data} failed"
                        assert self.data_out_b == new_old_data, f"{self.data_out_b} == {new_old_data} failed"
                    else:
                        assert self.data_out_a == new_old_data, f"{self.data_out_a} == {new_data} failed"
                        assert self.data_out_b == new_old_data, f"{self.data_out_b} == {new_old_data} failed"
                new_data = data
                new_old_data = old_data

    if mode == "rtl":
        test.rtl_generation(Top, inspect.currentframe().f_code.co_name)
    else:
        test.simulation(Top, "test_simple_dual_port_ram_sim")

def test_simple_dual_port_ram_sim_TT(mode: str = "sim"):
    test_simple_dual_port_ram_sim(mode, read_new_data_a=True, read_new_data_b=True)

def test_simple_dual_port_ram_sim_TF(mode: str = "sim"):
    test_simple_dual_port_ram_sim(mode, read_new_data_a=True, read_new_data_b=False)

def test_simple_dual_port_ram_sim_FT(mode: str = "sim"):
    test_simple_dual_port_ram_sim(mode, read_new_data_a=False, read_new_data_b=True)

def test_simple_dual_port_ram_sim_FF(mode: str = "sim"):
    test_simple_dual_port_ram_sim(mode, read_new_data_a=False, read_new_data_b=False)

class Pixel(Struct):
    r = Unsigned(8)
    g = Unsigned(8)
    b = Unsigned(8)

def test_struct_ram(mode: str = "rtl", registered_input: bool = True, registered_output: bool = False):
    class Top(Module):
        data_in = Input(Pixel)
        data_out = Output(Pixel)
        addr = Input(Unsigned(8))
        write_en = Input(logic)
        clk = ClkPort()

        def body(self):
            config = MemoryConfig(
                (MemoryPortConfig(
                    addr_type = self.addr.get_net_type(),
                    data_type = self.data_in.get_net_type(),
                    registered_input = registered_input,
                    registered_output = registered_output
                ),),
                init_content = None
            )
            mem = Memory(config)
            mem.data_in <<= self.data_in
            self.data_out <<= mem.data_out
            mem.addr <<= self.addr
            mem.write_en <<= self.write_en

        def simulate(self) -> TSimEvent:
            def clk() -> int:
                yield 10
                self.clk <<= ~self.clk
                yield 10
                self.clk <<= ~self.clk
                yield 0

            self.clk <<= 1
            self.write_en <<= 0
            yield 10
            for i in range(10):
                yield from clk()
            self.data_in <<= 0
            self.addr <<= 0
            self.write_en <<= 1
            yield from clk()
            self.addr <<= 1
            self.write_en <<= 0
            yield from clk()
            if registered_input:
                yield from clk()
            assert self.data_in.sim_value == 0
            yield from clk()
            self.write_en <<= 1
            self.data_in <<= 3
            yield from clk()
            if registered_input:
                yield from clk()
            assert self.data_in.sim_value == 3
            yield from clk()


    if mode == "rtl":
        test.rtl_generation(Top, inspect.currentframe().f_code.co_name)
    else:
        test.simulation(Top, "_test_single_port_ram")




def test_basic_simple():
    class Top(Module):
        do_log = True

        def body(self):
            self.data_in = Wire(Unsigned(8))
            self.data_out = Wire(Unsigned(8))
            self.addr = Wire(Unsigned(7))
            self.write_en = Wire(logic)
            self.write_clk = Wire(logic)

            self.reg_data = Reg(self.data_out, clock_port=self.write_clk)
            mem = _BasicMemory(port_cnt=1)
            mem.do_log = True
            mem.set_port_type(0, Unsigned(8))
            mem.data_in_0_port <<= self.data_in
            self.data_out <<= mem.data_out_0_port
            mem.addr_0_port <<= self.addr
            mem.write_en_0_port <<= self.write_en
            mem.write_clk_0_port <<= self.write_clk

        def simulate(self, simulator):
            self.write_en <<= 1
            self.write_clk <<= 0
            yield 10
            for i in range(10):
                self.data_in <<= i
                self.addr <<= i
                self.write_clk <<= 1
                yield 5
                self.write_clk <<= 0
                yield 5
                assert self.data_out == i
            if self.do_log: simulator.log("================================")
            for i in range(10):
                self.data_in <<= i+100
                self.addr <<= i
                # We need two ordering delays here.
                # The first one lets the read happen, while the second one allows the input to Reg to settle before the clock-edge.
                # With only one, the data and the clock would change at the same time and the Reg would (rightly so) set its output to None.
                # NOTE: while read is asynchronous, it still takes time. The value update from the read happens, and *has to* happen
                #       one delta after the address change.
                yield 0
                yield 0
                self.write_clk <<= 1
                yield 5
                self.write_clk <<= 0
                yield 5
                assert self.data_out == i+100
                assert self.reg_data == i

    Build.simulation(Top, "test_simple.vcd", add_unnamed_scopes=True)


def test_basic_dual_port():
    class Top(Module):
        def body(self):
            self.data_in_1 = Wire(Unsigned(8))
            self.data_out_1 = Wire(Unsigned(8))
            self.addr_1 = Wire(Unsigned(7))
            self.write_en_1 = Wire(logic)
            self.write_clk_1 = Wire(logic)

            self.data_in_2 = Wire(Unsigned(8))
            self.data_out_2 = Wire(Unsigned(8))
            self.addr_2 = Wire(Unsigned(7))
            self.write_en_2 = Wire(logic)
            self.write_clk_2 = Wire(logic)

            self.reg_data_1 = Reg(self.data_out_1, clock_port=self.write_clk_2)
            self.reg_data_2 = Reg(self.data_out_2, clock_port=self.write_clk_2)

            mem = _BasicMemory(port_cnt=2)
            mem.do_log = True
            mem.set_port_type(0, Unsigned(8))
            mem.set_port_type(1, Unsigned(8))

            mem.data_in_0_port <<= self.data_in_1
            self.data_out_1 <<= mem.data_out_0_port
            mem.addr_0_port <<= self.addr_1
            mem.write_en_0_port <<= self.write_en_1
            mem.write_clk_0_port <<= self.write_clk_1

            mem.data_in_1_port <<= self.data_in_2
            self.data_out_2 <<= mem.data_out_1_port
            mem.addr_1_port <<= self.addr_2
            mem.write_en_1_port <<= self.write_en_2
            mem.write_clk_1_port <<= self.write_clk_2

        def simulate(self, simulator):
            self.write_en_1 <<= 1
            self.write_en_2 <<= 1
            self.write_clk_1 <<= 0
            self.write_clk_2 <<= 0
            yield 10
            for i in range(10):
                self.data_in_1 <<= i
                self.addr_1 <<= i
                self.addr_2 <<= i
                self.write_clk_1 <<= 1
                yield 5
                self.write_clk_1 <<= 0
                yield 5
                assert self.data_out_1 == i
                assert self.data_out_2 == i
            simulator.log("================================")
            for i in range(10):
                self.data_in_2 <<= i+100
                self.addr_1 <<= i
                self.addr_2 <<= i
                # We need two ordering delays here.
                # The first one lets the read happen, while the second one allows the input to Reg to settle before the clock-edge.
                # With only one, the data and the clock would change at the same time and the Reg would (rightly so) set its output to None.
                # NOTE: while read is asynchronous, it still takes time. The value update from the read happens, and *has to* happen
                #       one delta after the address change.
                yield 0
                yield 0
                self.write_clk_2 <<= 1
                yield 5
                self.write_clk_2 <<= 0
                yield 5
                assert self.data_out_1 == i+100
                assert self.reg_data_1 == i
                assert self.data_out_2 == i+100
                assert self.reg_data_2 == i

    #Build.simulation(Top, "test_dual_port.vcd", add_unnamed_scopes=True)
    test.simulation(Top, inspect.currentframe().f_code.co_name)


def test_basic_dual_size():
    class Top(Module):
        def body(self):
            self.data_in_1 = Wire(Unsigned(8))
            self.data_out_1 = Wire(Unsigned(8))
            self.addr_1 = Wire(Unsigned(7))
            self.write_en_1 = Wire(logic)
            self.write_clk_1 = Wire(logic)

            self.data_in_2 = Wire(Unsigned(16))
            self.data_out_2 = Wire(Unsigned(16))
            self.addr_2 = Wire(Unsigned(6))
            self.write_en_2 = Wire(logic)
            self.write_clk_2 = Wire(logic)

            mem = _BasicMemory(port_cnt=2)
            mem.set_port_type(0, Unsigned(8))
            mem.set_port_type(1, Unsigned(16))
            mem.do_log = True

            mem.data_in_0_port <<= self.data_in_1
            self.data_out_1 <<= mem.data_out_0_port
            mem.addr_0_port <<= self.addr_1
            mem.write_en_0_port <<= self.write_en_1
            mem.write_clk_0_port <<= self.write_clk_1

            mem.data_in_1_port <<= self.data_in_2
            self.data_out_2 <<= mem.data_out_1_port
            mem.addr_1_port <<= self.addr_2
            mem.write_en_1_port <<= self.write_en_2
            mem.write_clk_1_port <<= self.write_clk_2

        def simulate(self, simulator):
            self.write_en_1 <<= 1
            self.write_en_2 <<= 1
            self.write_clk_1 <<= 0
            self.write_clk_2 <<= 0
            yield 10
            # Write on narrow port
            for i in range(10):
                self.data_in_1 <<= i
                self.addr_1 <<= i
                self.addr_2 <<= i // 2
                self.write_clk_1 <<= 1
                yield 5
                self.write_clk_1 <<= 0
                yield 5
                assert self.data_out_1 == i
                if i % 2 == 1:
                    assert self.data_out_2 == i << 8 | (i - 1)

            simulator.log("==========================")
            # Write on wide port
            for i in range(10):
                self.addr_1 <<= i
                if i % 2 == 0:
                    self.data_in_2 <<= (i + 100) | ((i + 101) << 8)
                    self.addr_2 <<= i // 2
                    self.write_clk_2 <<= 1
                    yield 5
                    self.write_clk_2 <<= 0
                    yield 5
                else:
                    yield 10
                assert self.data_out_1 == i + 100
                if i % 2 == 1:
                    assert self.data_out_2 == (i + 100) << 8 | (i + 99)

    Build.simulation(Top, "test_dual_size.vcd", add_unnamed_scopes=True)


def test_basic_memory_wakes(capsys):
    """
    The memory has nothing to do on the falling edge of its write clock, but it has to notice if the clock changes from or to X
    """
    class Top(Module):
        def body(self):
            self.data_in = Wire(Unsigned(8))
            self.data_out = Wire(Unsigned(8))
            self.addr = Wire(Unsigned(4))
            self.write_en = Wire(logic)
            self.write_clk = Wire(logic)

            self.mem = _BasicMemory(port_cnt=1)
            self.mem.do_log = True
            self.mem.set_port_type(0, Unsigned(8))
            self.mem.data_in_0_port <<= self.data_in
            self.data_out <<= self.mem.data_out_0_port
            self.mem.addr_0_port <<= self.addr
            self.mem.write_en_0_port <<= self.write_en
            self.mem.write_clk_0_port <<= self.write_clk

        def simulate(self):
            self.values = []
            self.write_en <<= 1
            self.write_clk <<= 0
            self.addr <<= 3
            self.data_in <<= 42
            for clk in (1, 0, 1, 0, None, 0):
                yield 10
                self.write_clk <<= clk
                yield 5
                self.values.append(None if self.data_out.sim_value is None else int(self.data_out.sim_value))
                self.data_in <<= self.data_in + 1

    with Netlist().elaborate() as netlist:
        top = Top()
    netlist.simulate(os.devnull)
    # The clock changes at 10, 25, 40, 55, 70 and 85: it falls at 25 and 55
    wakes = [int(line.split(":")[0]) for line in capsys.readouterr().out.splitlines() if "Memory got triggered" in line]
    assert sorted(set(wakes)) == [0, 10, 40, 70, 85]
    # If we don't know if there was a write, we don't know the content either
    assert top.values == [42, 42, 44, 44, None, None]


def _shared_clock_memory_rtl(separate_clocks: bool, init_content: Optional[str] = None) -> str:
    """
    Generates a simple dual-port memory (read port 'rd', write port 'wr', both with registered inputs)
    and returns the SystemVerilog of the Memory module. The two port clocks come either from two
    different top-level clocks or both from the same one.
    """
    import re

    class Top(Module):
        clk_a = ClkPort()
        clk_b = ClkPort()
        rd_addr = Input(Unsigned(4))
        wr_addr = Input(Unsigned(4))
        wr_data = Input(Unsigned(8))
        wr_en = Input(logic)
        rd_data = Output(Unsigned(8))

        def body(self):
            config = MemoryConfig((
                MemoryPortConfig(addr_type=Unsigned(4), data_type=Unsigned(8), registered_input=True, registered_output=False, prefix="rd"),
                MemoryPortConfig(addr_type=Unsigned(4), data_type=Unsigned(8), registered_input=True, registered_output=False, prefix="wr"),
            ), init_content=init_content)
            mem = Memory(config)
            mem.rd_clk <<= self.clk_a
            mem.wr_clk <<= self.clk_b if separate_clocks else self.clk_a
            mem.rd_addr <<= self.rd_addr
            mem.wr_addr <<= self.wr_addr
            mem.wr_data_in <<= self.wr_data
            mem.wr_write_en <<= self.wr_en
            self.rd_data <<= mem.rd_data_out

    rtl = StrStream()
    with Netlist().elaborate() as netlist:
        Top()
    netlist.generate(SystemVerilog(rtl))
    match = re.search(r"^module Memory.*?^endmodule", str(rtl), re.MULTILINE | re.DOTALL)
    assert match is not None, "no Memory module in the generated RTL"
    return match.group(0)


class _States(Enum):
    idle = 0
    busy = -1
    done = -2

class _WordStruct(Struct):
    state = EnumNet(_States)
    value = Number(length=4, signed=True, precision=2)

@pytest.mark.parametrize("data_type, values", (
    (Unsigned(3), (0, 5, 7)),
    (Signed(3), (-4, -1, 3)),
    (Signed(1), (-1, 0)),
    (Number(min_val=2, max_val=5), (2, 5)),
    (Number(min_val=-3, max_val=2), (-3, 2)),
    (Number(length=4, signed=False, precision=2), (0, 1.25, 3.75)),
    (Number(length=4, signed=True, precision=2), (-2, -1.25, 1.75)),
    (EnumNet(_States), tuple(_States)),
), ids=str)
def test_data_types(data_type, values):
    """
    Memories return every value the way it was written
    """
    class top(Module):
        clk = ClkPort()
        addr = Input(Unsigned(2))
        data_in = Input(data_type)
        write_en = Input(logic)
        data_out = Output(data_type)
        struct_out = Output(data_type)
        def body(self):
            class Word(Struct):
                value = data_type
            config = lambda net_type: MemoryConfig((MemoryPortConfig(Unsigned(2), net_type, registered_input=True, registered_output=False), ))
            self.number_mem = Memory(config(data_type))
            self.struct_mem = Memory(config(Word))
            for memory in (self.number_mem, self.struct_mem):
                memory.addr <<= self.addr
                memory.write_en <<= self.write_en
            del memory
            self.number_mem.data_in <<= self.data_in
            self.struct_mem.data_in <<= Word(value=self.data_in)
            self.data_out <<= self.number_mem.data_out
            self.struct_out <<= self.struct_mem.data_out.value

        def simulate(self):
            self.clk <<= 0
            for write_en in (1, 0):
                self.write_en <<= write_en
                for addr, value in enumerate(values):
                    self.addr <<= addr
                    self.data_in <<= value if write_en else None
                    yield 5
                    self.clk <<= 1
                    yield 5
                    if not write_en:
                        expected = value.value if isinstance(value, Enum) else value
                        for output in (self.data_out, self.struct_out):
                            assert float(output.sim_value) == expected
                            checked.append(value)
                    self.clk <<= 0
                    yield 1

    checked = []
    with Netlist().elaborate() as netlist:
        top()
    netlist.simulate(False)
    assert len(checked) == 2 * len(values)

def test_array_data():
    """
    Memories can store Arrays. The first element has the lowest bits, just like the first member of a Struct
    """
    array = Array(Signed(4), 3)
    class top(Module):
        clk = ClkPort()
        addr = Input(Unsigned(1))
        data_in = Input(array)
        write_en = Input(logic)
        data_out = Output(array)
        def body(self):
            config = MemoryConfig((MemoryPortConfig(Unsigned(1), array, registered_input=True, registered_output=False), ), init_content=lambda width, depth: (value for value in (0xf21, 0x654)))
            self.memory = Memory(config)
            self.memory.addr <<= self.addr
            self.memory.data_in <<= self.data_in
            self.memory.write_en <<= self.write_en
            self.data_out <<= self.memory.data_out

        def simulate(self):
            def access(addr, write_en):
                self.addr <<= addr
                self.write_en <<= write_en
                yield 5
                self.clk <<= 1
                yield 5
                self.clk <<= 0
                yield 1
                results.append([self.data_out[idx].sim_value for idx in range(3)])
            self.clk <<= 0
            self.data_in <<= (-8, 7, -1)
            for addr, write_en in ((0, 0), (1, 1), (0, 0), (1, 0)):
                yield from access(addr, write_en)

    results = []
    with Netlist().elaborate() as netlist:
        top()
    netlist.simulate(False)
    assert results == [[1, 2, -1], [-8, 7, -1], [1, 2, -1], [-8, 7, -1]]

def _generate_with_config(port_configs, connect, data_type=Unsigned(3)):
    class top(Module):
        clk = ClkPort()
        addr = Input(Unsigned(2))
        data_in = Input(data_type)
        data_out = Output(data_type)
        def body(self):
            self.memory = Memory(MemoryConfig(port_configs))
            connect(self, self.memory)
    with Netlist().elaborate() as netlist:
        dut = top()
    rtl = StrStream()
    netlist.generate(SystemVerilog(rtl))
    return dut, str(rtl)

def _connect_read_write(s, memory):
    memory.addr <<= s.addr
    memory.data_in <<= s.data_in
    s.data_out <<= memory.data_out

def _connect_two_ports(s, memory):
    memory.port1_addr <<= s.addr
    memory.port1_data_in <<= s.data_in
    memory.port2_addr <<= s.addr
    s.data_out <<= memory.port2_data_out

@pytest.mark.parametrize("data_type", (Unsigned(3), Signed(3), Number(length=4, signed=True, precision=2), _WordStruct), ids=("U", "S", "fractional", "struct"))
def test_data_type_from_input(data_type):
    """
    The data that's read has the type of the data that's written, if there's none in the configuration
    """
    dut, text = _generate_with_config((MemoryPortConfig(), ), _connect_read_write, data_type)
    assert dut.memory.data_out.get_net_type() is data_type
    assert text == _generate_with_config((MemoryPortConfig(Unsigned(2), data_type), ), _connect_read_write, data_type)[1]

def test_missing_data_type():
    def connect_read(s, memory):
        memory.addr <<= s.addr
        s.data_out <<= memory.data_out

    for port_configs, connect, port in (
        ((MemoryPortConfig(Unsigned(2)), ), connect_read, 1),
        ((MemoryPortConfig(), MemoryPortConfig()), _connect_two_ports, 2),
        ((MemoryPortConfig(Unsigned(2), Unsigned(3)), MemoryPortConfig(Unsigned(2))), _connect_two_ports, 2),
    ):
        with pytest.raises(SyntaxErrorException) as exc_info:
            _generate_with_config(port_configs, connect)
        message = " ".join(str(exc_info.value).split())
        assert f"Memory port {port} can only read" in message and "Set 'data_type' in its MemoryPortConfig" in message
    # The type of the other one comes from its input
    _generate_with_config((MemoryPortConfig(), MemoryPortConfig(data_type=Unsigned(3))), _connect_two_ports)

def test_memories_with_signed_data_share_module():
    class top(Module):
        clk = ClkPort()
        addr = Input(Unsigned(2))
        data_in = Input(Signed(3))
        out_a = Output(Signed(3))
        out_b = Output(Signed(3))
        def body(self):
            config = MemoryConfig((MemoryPortConfig(Unsigned(2), Signed(3)), ))
            self.mem_a = Memory(config)
            self.mem_b = Memory(config)
            for memory in (self.mem_a, self.mem_b):
                memory.addr <<= self.addr
                memory.data_in <<= self.data_in
            del memory
            self.out_a <<= self.mem_a.data_out
            self.out_b <<= self.mem_b.data_out
    with Netlist().elaborate() as netlist:
        dut = top()
    assert netlist.get_module_class_name(dut.mem_a) == netlist.get_module_class_name(dut.mem_b)

def test_readmemh_filename():
    rtl = _shared_clock_memory_rtl(separate_clocks=False, init_content=r'C:\test\new folder\rom.hex')
    assert r'$readmemh("C:\\test\\new folder\\rom.hex", mem);' in rtl
    rtl = _shared_clock_memory_rtl(separate_clocks=True, init_content='rom "v2".hex')
    assert r'$readmemh("rom \"v2\".hex", mem);' in rtl


def _assert_each_port_clocked_by_own_clock(memory_rtl: str):
    import re
    # The read port's address register and the write port's write must each be clocked by that port's clock.
    assert re.search(r"always @\(posedge rd_clk\) begin\s*rd_addr_reg <= rd_addr;", memory_rtl), memory_rtl
    assert re.search(r"always @\(posedge wr_clk\) begin\s*if \(wr_write_en\)", memory_rtl), memory_rtl


def test_dual_port_ram_separate_clocks():
    _assert_each_port_clocked_by_own_clock(_shared_clock_memory_rtl(separate_clocks=True))


def test_dual_port_ram_shared_clock():
    _assert_each_port_clocked_by_own_clock(_shared_clock_memory_rtl(separate_clocks=False))


# TODO:
# - Test all 8 combinations of registered in/out
# - Test various address and data-types (structs for example)
# - Test dual-port memories
# - Test simulation

@pytest.mark.parametrize("width", tuple(range(1, 18)) + (24, 32))
def test_init_mem_from_bytes(width: int):
    """
    Binary content is a continuous stream of bits: words don't need to start at a byte boundary, the first one is in the lowest bits
    """
    data = bytes((0xb5, 0x6e, 0xd3, 0x01, 0xfe, 0x47, 0x9a, 0x2c, 0x80, 0x7f, 0x33, 0xc8))
    bits = int.from_bytes(data, "little")
    word_cnt = len(data) * 8 // width
    expected = {idx: (bits >> (idx * width)) & ((1 << width) - 1) for idx in range(word_cnt)}
    assert init_mem(data, width, word_cnt) == expected

    # If there are not enough bits for the last word, it gets the ones that are there
    if len(data) * 8 % width != 0:
        expected[word_cnt] = bits >> (word_cnt * width)
    assert init_mem(data, width, word_cnt + 10) == expected

def _addr(max_val: int) -> NetType:
    return Number(min_val=0, max_val=max_val)

@pytest.mark.parametrize("ports, expected, content_size", (
    (((_addr(9), 8), ), "[0:9]", (8, 10)),
    (((Unsigned(4), 8), ), "[0:15]", (8, 16)),
    (((Number(min_val=5, max_val=9), 8), ), "[0:9]", (8, 10)),
    (((_addr(0), 8), ), "[0:0]", (8, 1)),
    # Both ports can reach everything that they can address
    (((_addr(9), 8), (_addr(12), 8)), "[0:12]", (8, 13)),
    (((_addr(12), 8), (_addr(9), 8)), "[0:12]", (8, 13)),
    (((_addr(9), 32), (_addr(39), 8)), "[0:9]", (8, 40)),
    # 17 bytes need five words
    (((_addr(2), 32), (_addr(16), 8)), "[0:4]", (8, 20)),
    (((_addr(16), 8), (_addr(2), 32)), "[0:4]", (8, 20)),
))
def test_memory_size(ports, expected: str, content_size):
    """The memory has exactly as many words as the ports can address, even if that's not a power of two"""
    content_sizes = set()
    def content(width, depth):
        content_sizes.add((width, depth))
        return range(100, 100 + depth)

    class top(Module):
        clk = ClkPort()
        addr = Input(ports[0][0])
        data_out = Output(Unsigned(ports[0][1]))
        def body(self):
            self.rom = Memory(MemoryConfig([MemoryPortConfig(addr_type, Unsigned(width), prefix=f"p{idx}") for idx, (addr_type, width) in enumerate(ports)], content))
            self.rom.p0_addr <<= self.addr
            self.data_out <<= self.rom.p0_data_out
            if len(ports) > 1:
                self.rom.p1_addr <<= 0
                self.unused = Wire(Unsigned(ports[1][1]))
                self.unused <<= self.rom.p1_data_out
        def simulate(self):
            self.clk <<= 0
            for addr in range(ports[0][0].min_val, ports[0][0].max_val + 1):
                self.addr <<= addr
                yield 5
                self.clk <<= 1
                yield 5
                self.clk <<= 0
                ratio = ports[0][1] // 8
                assert self.data_out.sim_value == sum((100 + addr * ratio + idx) << (8 * idx) for idx in range(ratio))

    with Netlist().elaborate() as netlist:
        top()
    rtl = StrStream()
    netlist.generate(SystemVerilog(rtl))
    assert f" mem {expected};" in str(rtl)
    Build.simulation(top, False)
    assert content_sizes == {content_size}

@pytest.mark.parametrize("addr_type", (Signed(4), Number(min_val=-1, max_val=9)))
@pytest.mark.parametrize("is_configured", (True, False))
@pytest.mark.parametrize("port_idx", (0, 1))
def test_negative_address(addr_type: NetType, is_configured: bool, port_idx: int):
    class top(Module):
        clk = ClkPort()
        good_addr = Input(Unsigned(4))
        bad_addr = Input(addr_type)
        data_out = Output(Unsigned(8))
        def body(self):
            configs = [MemoryPortConfig(data_type=Unsigned(8), prefix="a"), MemoryPortConfig(data_type=Unsigned(8), prefix="b")]
            if is_configured:
                configs[port_idx].addr_type = addr_type
            self.rom = Memory(MemoryConfig(configs, init_content=range(10)))
            self.rom.a_addr <<= self.bad_addr if port_idx == 0 else self.good_addr
            self.rom.b_addr <<= self.bad_addr if port_idx == 1 else self.good_addr
            self.data_out <<= self.rom.a_data_out ^ self.rom.b_data_out
    with pytest.raises(SyntaxErrorException) as error:
        with Netlist().elaborate():
            top()
    message = " ".join(str(error.value).split())
    assert f"The address of memory port {port_idx + 1} can be negative: it's between {addr_type.min_val} and {addr_type.max_val}." in message

def _get_simple_dual_port_rtl(create_memory, data_type: NetType) -> str:
    class top(Module):
        clk = ClkPort()
        other_clk = Input(logic)
        write_addr = Input(_addr(9))
        read_addr = Input(_addr(9))
        data_in = Input(data_type)
        write_en = Input(logic)
        data_out = Output()
        def body(self):
            create_memory(self)
    with Netlist().elaborate() as netlist:
        top()
    rtl = StrStream()
    netlist.generate(SystemVerilog(rtl))
    return str(rtl)

@pytest.mark.parametrize("read_first", (False, True))
@pytest.mark.parametrize("registered_input", (False, True))
@pytest.mark.parametrize("registered_output", (False, True))
@pytest.mark.parametrize("data_type", (Unsigned(8), Signed(8), Pixel), ids=("unsigned", "signed", "struct"))
def test_simple_dual_port_memory(read_first: bool, registered_input: bool, registered_output: bool, data_type: NetType):
    """It's the same as a Memory with two ports. The types come from the connections, no matter which one is made first."""
    def simple(top):
        top.ram = SimpleDualPortMemory(registered_input=registered_input, registered_output=registered_output)
        if read_first:
            top.data_out <<= top.ram.read(top.read_addr)
        top.ram.write(top.write_addr, top.data_in, top.write_en)
        if not read_first:
            top.data_out <<= top.ram.read(top.read_addr)
    def full(top):
        top.ram = Memory(MemoryConfig([
            MemoryPortConfig(prefix="write"),
            MemoryPortConfig(data_type=data_type, registered_input=registered_input, registered_output=registered_output, prefix="read")
        ]))
        def write():
            top.ram.write_addr <<= top.write_addr
            top.ram.write_data_in <<= top.data_in
            top.ram.write_write_en <<= top.write_en
        def read():
            top.ram.read_addr <<= top.read_addr
            top.data_out <<= top.ram.read_data_out
        # The order of the ports depends on the order of the connections
        for connect in (read, write) if read_first else (write, read):
            connect()
    rtl = _get_simple_dual_port_rtl(simple, data_type)
    assert "module SimpleDualPortMemory (" in rtl and " mem [0:9];" in rtl
    assert rtl.replace("SimpleDualPortMemory", "Memory") == _get_simple_dual_port_rtl(full, data_type)

def test_simple_dual_port_memory_options():
    def create(top):
        top.ram = SimpleDualPortMemory(Unsigned(5), Unsigned(16), init_content=[1, 2, 3])
        top.ram.write(top.write_addr, top.data_in, clk_en=top.write_en)
        top.data_out <<= top.ram.read(top.read_addr, clk=top.other_clk, clk_en=top.write_en)
    rtl = _get_simple_dual_port_rtl(create, Unsigned(8))
    for expected in ("reg [15:0] mem [0:31];", "mem[2] <= 16'h3;", ".read_clk(other_clk)", ".write_clk(clk)", ".write_clk_en(", ".read_clk_en("):
        assert expected in rtl
    assert "write_write_en" not in rtl

def test_simple_dual_port_memory_sim():
    class top(Module):
        clk = ClkPort()
        write_addr = Input(Unsigned(3))
        read_addr = Input(Unsigned(3))
        data_in = Input(Unsigned(8))
        write_en = Input(logic)
        data_out = Output(Unsigned(8))
        def body(self):
            self.ram = SimpleDualPortMemory()
            self.ram.write(self.write_addr, self.data_in, self.write_en)
            self.data_out <<= self.ram.read(self.read_addr)
        def simulate(self):
            self.clk <<= 0
            content = {}
            for write_addr, read_addr, data, write_en in ((1, 1, 10, 1), (2, 1, 20, 1), (3, 2, 30, 0), (1, 1, 40, 1), (4, 3, 50, 1), (5, 4, 60, 0)):
                self.write_addr <<= write_addr
                self.read_addr <<= read_addr
                self.data_in <<= data
                self.write_en <<= write_en
                yield 5
                self.clk <<= 1
                if write_en:
                    content[write_addr] = data
                yield 5
                assert self.data_out.sim_value == content.get(read_addr)
                self.clk <<= 0
    Build.simulation(top, False)

@pytest.mark.parametrize("name", ("read", "write"))
def test_simple_dual_port_memory_used_twice(name: str):
    def create(top):
        top.ram = SimpleDualPortMemory()
        for _ in range(2 if name == "write" else 1):
            top.ram.write(top.write_addr, top.data_in)
        for _ in range(2 if name == "read" else 1):
            top.data_out <<= top.ram.read(top.read_addr)
    with pytest.raises(SyntaxErrorException) as error:
        _get_simple_dual_port_rtl(create, Unsigned(8))
    assert f"'{name}' can only be used once" in " ".join(str(error.value).split())

def _endless_content(width, depth):
    assert (width, depth) == (8, 4)
    value = -2
    while True:
        yield value
        value += 1

@pytest.mark.parametrize("content, expected", (
    ([1, 2, 3], {0: 1, 1: 2, 2: 3}),
    ((1, 2, 3, 4, 5), {0: 1, 1: 2, 2: 3, 3: 4}),
    (range(10, 13), {0: 10, 1: 11, 2: 12}),
    ([-1, -128, 255, 0], {0: 0xff, 1: 0x80, 2: 0xff, 3: 0}),
    ([1, None, True], {0: 1, 1: None, 2: 1}),
    ([], {}),
    (_endless_content, {0: 0xfe, 1: 0xff, 2: 0, 3: 1}),
    (lambda width, depth: [width, depth], {0: 8, 1: 4}),
    (lambda width, depth: (addr * addr for addr in range(depth)), {0: 0, 1: 1, 2: 4, 3: 9}),
), ids=("list", "too_long", "range", "negative", "unknown", "empty", "generator", "function", "generator_expression"))
def test_init_mem_from_values(content, expected):
    """The content can be anything that has one value for each word, or a function that returns that"""
    assert init_mem(content, 8, 4) == expected

@pytest.mark.parametrize("value", (256, -129))
def test_init_mem_value_too_large(value: int):
    with pytest.raises(SyntaxErrorException) as error:
        init_mem([0, value], 8, 4)
    assert f"The initial value {value} for address 1 doesn't fit into the 8 bits of the memory" in " ".join(str(error.value).split())

@pytest.mark.parametrize("separator", (" ", "\n", " \n\n"), ids=("one_line", "lines", "empty_lines"))
@pytest.mark.parametrize("word_cnt", (0, 3, 4, 5, 10))
def test_init_mem_from_text(tmp_path, word_cnt: int, separator: str):
    """
    Text content is a list of hexadecimal numbers. The ones that don't fit into the memory are ignored.
    """
    values = tuple(0xf0 + idx for idx in range(word_cnt))
    content_file = tmp_path / "content.mem"
    content_file.write_text(separator.join(f"{value:x}" for value in values))
    assert init_mem(str(content_file), 8, 4) == dict(enumerate(values[:4]))

_HEX_FILES = {
    "line_comment": ("1 // one 9 /* 9\n2//\n3\n// 9", {0: 1, 1: 2, 2: 3}),
    "block_comment": ("/* 9 */1/* 9\n 9 // */ 2 /**/ 3 /***/ 4 /*/ 9 */", {0: 1, 1: 2, 2: 3, 3: 4}),
    "address": ("@2 7 8 @0 5 @1 6", {0: 5, 1: 6, 2: 7, 3: 8}),
    "address_with_gap": ("1 @00_3 4", {0: 1, 3: 4}),
    "address_overwrites": ("@0 1 2 3 4 @1 a", {0: 1, 1: 0xa, 2: 3, 3: 4}),
    "underscore": ("0_1 1__2 3_", {0: 1, 1: 0x12, 2: 3}),
    "unknown": ("1 xx 3 Z4", {0: 1, 1: None, 2: 3, 3: None}),
    "case": ("aB Cd", {0: 0xab, 1: 0xcd}),
    "empty": (" // nothing", {}),
}

@pytest.mark.parametrize("block_size", (1, 2, 3, 5, 4096))
@pytest.mark.parametrize("name", _HEX_FILES.keys())
def test_init_mem_from_readmemh_format(tmp_path, monkeypatch, name: str, block_size: int):
    """
    The generated code loads text files with $readmemh, so the simulation has to understand everything that does.

    The file is read in blocks: it can't make a difference where those end.
    """
    monkeypatch.setattr("silicon.memory._HEX_FILE_BLOCK_SIZE", block_size)
    text, expected = _HEX_FILES[name]
    content_file = tmp_path / "content.mem"
    content_file.write_text(text)
    assert init_mem(str(content_file), 8, 4) == expected

@pytest.mark.parametrize("text, message", (
    ("1 2g 3", "Invalid value '2g'"),
    ("1 / 2", "Invalid value '/'"),
    ("1 @x", "Invalid address '@x'"),
    ("1 @ 2", "Invalid address '@'"),
    ("1 @4 5", "Address '@4' is outside of the memory"),
))
def test_init_mem_from_invalid_text(tmp_path, text: str, message: str):
    content_file = tmp_path / "content.mem"
    content_file.write_text(text)
    with pytest.raises(SyntaxErrorException) as error:
        init_mem(str(content_file), 8, 4)
    assert message in " ".join(str(error.value).split())

def test_init_mem_from_text_stops_early(tmp_path):
    """
    Once the memory is full, the rest of the file isn't processed, even if it's all in a single line
    """
    content_file = tmp_path / "content.mem"
    content_file.write_text("1 2 3 4 " + "5 " * 10000 + "not a number")
    assert init_mem(str(content_file), 8, 4) == {0: 1, 1: 2, 2: 3, 3: 4}

@pytest.mark.parametrize("wide_first", (True, False))
@pytest.mark.parametrize("wide_port, narrow_port, words", (
    ((3, 16), (5, 4), 8),
    ((3, 16), (4, 8), 8),
    ((3, 16), (3, 8), 8), # The narrow port can't reach the upper half
    ((3, 16), (6, 8), 32), # The wide port can't reach most of it
    ((3, 16), (3, 16), 8),
))
def test_mixed_width_memory_size(wide_port, narrow_port, words: int, wide_first: bool):
    """
    The memory has to have exactly as many bits as the ports can address
    """
    class top(Module):
        clk = ClkPort()
        wide_addr = Input(Unsigned(wide_port[0]))
        narrow_addr = Input(Unsigned(narrow_port[0]))
        data_in = Input(Unsigned(wide_port[1]))
        write_en = Input(logic)
        data_out = Output(Unsigned(narrow_port[1]))
        def body(self):
            wide_config = MemoryPortConfig(addr_type=Unsigned(wide_port[0]), data_type=Unsigned(wide_port[1]), prefix="wide")
            narrow_config = MemoryPortConfig(addr_type=Unsigned(narrow_port[0]), data_type=Unsigned(narrow_port[1]), prefix="narrow")
            memory = Memory(MemoryConfig((wide_config, narrow_config) if wide_first else (narrow_config, wide_config)))
            memory.wide_addr <<= self.wide_addr
            memory.wide_data_in <<= self.data_in
            memory.wide_write_en <<= self.write_en
            memory.narrow_addr <<= self.narrow_addr
            self.data_out <<= memory.narrow_data_out
    rtl = StrStream()
    with Netlist().elaborate() as netlist:
        top()
    netlist.generate(SystemVerilog(rtl))
    declarations = re.findall(r"^\s*reg ((?:\[\d+:0\] ?)+)mem \[0:(\d+)\];", str(rtl), re.MULTILINE)
    assert len(declarations) == 1, str(rtl)
    word_dimensions, last_word = declarations[0]
    word_bits = 1
    for msb in re.findall(r"\[(\d+):0\]", word_dimensions):
        word_bits *= int(msb) + 1
    assert (word_bits, int(last_word) + 1) == (wide_port[1], words), str(rtl)

if __name__ == "__main__":
    #test_single_port_ram_ff("rtl")
    #test_single_port_ram_ft("rtl")
    #test_single_port_ram_tf("rtl")
    #test_single_port_ram_tt("rtl")
    #test_single_port_rom("rtl")
    #test_single_port_rom2("rtl")
    #test_single_port_rom3("rtl")
    #test_single_port_rom4("rtl")
    #test_simple_dual_port_ram_tftf("sim")
    test_simple_dual_port_ram_ftft("sim")
    #_test_simple_dual_port_ram("rtl", False, True, True, False, READ, WRITE)
    #test_simple_dual_port_ram_ffff("rtl")
    #test_simple_dual_port_ram_tftt("rtl")
    #test_simple_dual_port_ram_tttf("rtl")
    #test_simple_dual_port_ram_tttt("rtl")
    #test_single_port_async_rom("rtl")
    #test_simple_dual_port_ram_rw("rtl")
    #test_simple_dual_port_ram_sim()
    #test_single_port_ram_tt("sim")
    #test_struct_ram("rtl")
    #test_simple_dual_port_ram_tftf()
    #test_simple_dual_port_ram_sim("sim", read_new_data_a=True, read_new_data_b=False)
    #test_simple_dual_port_ram_sim("rtl", read_new_data_b=True)
    #test_basic_dual_port()
    #test_simple_dual_port_ram_sim_TT("sim")