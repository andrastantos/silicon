#!/usr/bin/python3
from random import randint, random
import sys
from pathlib import Path
sys.path.append(str(Path(__file__).parent / ".."))

from typing import *

from silicon import *
from test_utils import *

import inspect
from dataclasses import dataclass
from copy import copy

Apb8Bus = ApbIf(Unsigned(8), Unsigned(8))

@dataclass
class TransferDesc(object):
    is_write: bool
    addr: int
    data: int



# APB signalling
#
#             <-- read -->      <-- write ->
#     CLK     \__/^^\__/^^\__/^^\__/^^\__/^^\__/^^\__/
#     psel    ___/^^^^^^^^^^^\_____/^^^^^^^^^^^\______
#     penable _________/^^^^^\___________/^^^^^\______
#     pready  ---------/^^^^^\-----------/^^^^^\------
#     pwrite  ---/^^^^^^^^^^^\-----\___________/------
#     paddr   ---<===========>-----<===========>------
#     prdata  ---------<=====>------------------------
#     pwdata  ---------------------<===========>------

class ApbGenerator(GenericModule):
    clk = ClkPort()
    rst = RstPort()

    apb: ApbBaseIf = Output()
    def construct(self, transfer_queue, if_type):
        self.transfer_queue = transfer_queue
        self.apb.set_net_type(if_type)

    def simulate(self, simulator):
        def clk() -> TSimEvent:
            yield (self.clk, )
            edge_type = self.clk.get_sim_edge()
            while edge_type != EdgeType.Positive:
                yield (self.clk, )
                edge_type = self.clk.get_sim_edge()
            simulator.log(f"returning from clk()")

        def issue_write(addr, data):
            self.apb.psel <<= 1
            self.apb.penable <<= 0

            self.apb.pwrite <<= 1
            self.apb.paddr <<= addr
            self.apb.pwdata <<= data
            yield from clk()
            self.apb.penable <<= 1
            self.transfer_queue.append(TransferDesc(is_write=True, addr=addr, data=data))
            yield from clk()
            while self.apb.pready == 0: yield from clk()
            self.apb.pwrite <<= None
            self.apb.pwdata <<= None
            self.apb.psel <<= 0
            self.apb.penable <<= 0

        def issue_read(addr):
            self.apb.psel <<= 1
            self.apb.penable <<= 0

            self.apb.pwrite <<= 0
            self.apb.paddr <<= addr
            self.apb.pwdata <<= None
            yield from clk()
            self.apb.penable <<= 1
            self.transfer_queue.append(TransferDesc(is_write=False, addr=addr, data=None))
            yield from clk()
            while self.apb.pready == 0: yield from clk()
            self.apb.pwrite <<= None
            self.apb.pwdata <<= None
            self.apb.psel <<= 0
            self.apb.penable <<= 0

            return copy(self.apb.prdata.sim_value)

        yield from clk()
        while self.rst == 1:
            yield from clk()
        for _ in range(5):
            yield from clk()

        yield from issue_write(0x00, 0x01)
        yield from issue_write(0x01, 0xff)
        yield from issue_write(0x00, 0x00)
        yield from issue_write(0x00, 0xf0)
        read_val = yield from issue_read(0x00)
        simulator.sim_assert(read_val == 0xf9)


@pytest.mark.parametrize("mode", ("sim","rtl"))
def test_apb_reg(mode: str):

    class top(Module):
        clk = ClkPort()
        rst = RstPort()
        apb = Input(Apb8Bus)
        bit0 = Output(logic)
        stat3 = Input(logic)

        def body(self):
            reg = ApbReg(address=0)
            self.high_nibble = reg.add_field(name="HighNibble", high_bit=7, low_bit=4, kind=ApbReg.Kind.ctrl).ctrl_port
            lsb = reg.add_field(name="lsb", high_bit=0, low_bit=0, kind=ApbReg.Kind.both)
            lsb.stat_port <<= self.high_nibble[0]
            self.bit0 <<= lsb.ctrl_port
            reg.add_field(name="bit3", high_bit=3, low_bit=3, kind=ApbReg.Kind.stat).stat_port <<= self.stat3
            reg.apb_bus <<= self.apb

    def create_arbiter():
        return GenericRVArbiter(request_if=Request, response_if=Response, max_outstanding_responses=10, arbitration_algorithm=arbitration_algorithm)
    class sim_top(Module):
        clk = ClkPort()
        rst = RstPort()

        def body(self):
            self.transfers = []

            apb_generator = ApbGenerator(self.transfers, Apb8Bus)

            dut = top()
            dut.apb <<= apb_generator.apb
            dut.stat3 <<= 1

        def simulate(self) -> TSimEvent:
            def clk() -> TSimEvent:
                yield 10
                self.clk <<= ~self.clk & self.clk
                yield 10
                self.clk <<= ~self.clk
                yield 0

            print("Simulation started")

            self.rst <<= 1
            self.clk <<= 1
            yield 10
            for i in range(5):
                yield from clk()
            self.rst <<= 0
            for i in range(50):
                yield from clk()
            now = yield 10
            print(f"Done at {now}")

    test_name = f"{inspect.currentframe().f_code.co_name.lower()}"
    if mode == "rtl":
        test.rtl_generation(top, test_name=test_name)
    else:
        test.simulation(sim_top, test_name=test_name)

class _DecodedBlock(GenericModule):
    """
    A block with a register for each of its addresses. It can take a few cycles to answer.
    """
    clk = ClkPort()
    rst = RstPort()
    apb = Input()

    def construct(self, size, wait_states):
        self.size = size
        self.wait_states = wait_states

    def simulate(self):
        content = [0] * self.size
        waited = 0
        self.apb.pready <<= 0
        self.apb.prdata <<= None
        while True:
            yield self.clk
            if self.clk.get_sim_edge() is not EdgeType.Positive:
                continue
            if self.rst.sim_value != 0 or not self.apb.psel:
                continue
            address = self.apb.paddr.sim_value % self.size
            if self.apb.penable and self.apb.pready:
                if self.apb.pwrite:
                    content[address] = self.apb.pwdata.sim_value
                self.apb.pready <<= 0
                waited = 0
            elif waited == self.wait_states:
                self.apb.pready <<= 1
                self.apb.prdata <<= content[address]
            else:
                waited += 1

@pytest.mark.parametrize("narrow", (False, True))
def test_apb_decoder(narrow):
    """Compares random accesses with a model. Each block has different wait states, and there are addresses without a block"""
    import random
    blocks = {"main": (0x40, 0x40, 2), "timer": (0x08, 0x08, 0), "single": (0x21, 1, 1)}

    class top(Module):
        clk = ClkPort()
        rst = RstPort()
        apb = Input(Apb8Bus)
        decode_error = Output(logic)

        def body(self):
            self.decoder = ApbDecoder()
            self.decoder.input_port <<= self.apb
            self.decode_error <<= self.decoder.decode_error
            for name, (base, size, wait_states) in blocks.items():
                block = _DecodedBlock(size, wait_states)
                bus_type = ApbIf(Unsigned(8), Unsigned(6)) if narrow else None
                block.apb <<= self.decoder.add_block(name, base=base, size=size, bus_type=bus_type)
            del block

        def simulate(self):
            def clock_cycle():
                yield 5
                self.clk <<= 1
                yield 5
                self.clk <<= 0
                yield 1

            rnd = random.Random(1)
            self.clk <<= 0
            self.rst <<= 1
            self.apb.psel <<= 0
            self.apb.penable <<= 0
            yield from clock_cycle()
            self.rst <<= 0
            content = {}
            mapped = [address for base, size, _ in blocks.values() for address in range(base, base + size)]
            edges = [address for base, size, _ in blocks.values() for address in (base - 1, base, base + size - 1, base + size)]
            for _ in range(600):
                address = rnd.choice((rnd.choice(mapped), rnd.choice(edges), rnd.randrange(256)))
                is_write = rnd.random() < 0.5
                data = rnd.randrange(256)
                self.apb.psel <<= 1
                self.apb.penable <<= 0
                self.apb.pwrite <<= is_write
                self.apb.paddr <<= address
                self.apb.pwdata <<= data if is_write else None
                yield 1
                assert self.decode_error == 0
                yield from clock_cycle()
                self.apb.penable <<= 1
                yield 1
                cycles = 1
                while self.apb.pready == 0:
                    assert self.decode_error == 0
                    yield from clock_cycle()
                    cycles += 1
                assert self.apb.pready == 1
                wait_states = [wait_states for base, size, wait_states in blocks.values() if base <= address < base + size]
                assert self.decode_error == (len(wait_states) == 0)
                assert cycles == (wait_states[0] + 1 if wait_states else 1)
                if is_write:
                    if wait_states:
                        content[address] = data
                else:
                    assert self.apb.prdata == content.get(address, 0)
                yield from clock_cycle()
                self.apb.psel <<= 0
                self.apb.penable <<= 0
                yield 1
                assert self.decode_error == 0
                if rnd.random() < 0.5:
                    yield from clock_cycle()

    Build.simulation(top, False)

def test_apb_decoder_whole_bus():
    """If a single block has all the addresses, there's nothing to decode"""
    class top(Module):
        apb = Input(Apb8Bus)
        main = Output(Apb8Bus)
        decode_error = Output(logic)

        def body(self):
            self.decoder = ApbDecoder()
            self.decoder.input_port <<= self.apb
            self.main <<= self.decoder.add_block("everything", base=0, size=256)
            self.decode_error <<= self.decoder.decode_error

        def simulate(self):
            self.apb.psel <<= 1
            self.apb.penable <<= 1
            self.apb.paddr <<= 255
            self.main.prdata <<= 12
            for ready in (0, 1):
                self.main.pready <<= ready
                yield 1
                assert (self.main.psel.sim_value, self.main.paddr.sim_value, self.decode_error.sim_value) == (1, 255, 0)
                assert (self.apb.prdata.sim_value, self.apb.pready.sim_value) == (12, ready)

    Build.simulation(top, False)

def test_apb_decoder_rtl():
    class top(Module):
        apb = Input(Apb8Bus)
        first = Output(Apb8Bus)
        second = Output(ApbIf(Unsigned(8), Unsigned(4)))
        decode_error = Output(logic)

        def body(self):
            self.decoder = ApbDecoder()
            self.decoder.input_port <<= self.apb
            self.first <<= self.decoder.add_block("first", base=0x00, size=0x40)
            self.second <<= self.decoder.add_block("second", base=0x50, size=0x10, bus_type=ApbIf(Unsigned(8), Unsigned(4)))
            self.decode_error <<= self.decoder.decode_error

    test.rtl_generation(top, inspect.currentframe().f_code.co_name)

@pytest.mark.parametrize("blocks, message", (
    ((), "has no blocks"),
    ((("a", 0, 16), ("a", 16, 16)), "already has a port called 'a'"),
    ((("input_port", 0, 16), ), "already has a port called 'input_port'"),
    ((("decode_error", 0, 16), ), "already has a port called 'decode_error'"),
    ((("a", 0, 12), ), "must be a power of two. It is 12"),
    ((("a", 0, 0), ), "must be a power of two. It is 0"),
    ((("a", 8, 16), ), "must be a multiple of its size, 0x10. It is 0x8"),
    ((("a", -16, 16), ), "must be a multiple of its size"),
    ((("a", 0, 64), ("b", 16, 16)), "The addresses of block 'b' overlap with the ones of block 'a'"),
    ((("b", 16, 16), ("a", 0, 64)), "The addresses of block 'a' overlap with the ones of block 'b'"),
    ((("a", 256, 16), ), "don't fit into the 8 address bits"),
    ((("a", 0, 32, ApbIf(Unsigned(8), Unsigned(4))), ), "has 0x20 addresses, but its bus only has 4 address bits"),
))
def test_apb_decoder_errors(blocks, message):
    class top(Module):
        apb = Input(Apb8Bus)
        decode_error = Output(logic)

        def body(self):
            self.decoder = ApbDecoder()
            self.decoder.input_port <<= self.apb
            for block in blocks:
                self.decoder.add_block(*block)
            self.decode_error <<= self.decoder.decode_error

    with pytest.raises(SyntaxErrorException) as exception:
        with Netlist().elaborate():
            top()
    assert message in " ".join(str(exception.value).split())

if __name__ == "__main__":
    test_apb_reg("sim")
