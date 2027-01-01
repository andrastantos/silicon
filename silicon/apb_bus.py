# Contains a simple generic definition for the APB bus.
#     https://developer.arm.com/documentation/ihi0024/latest/

from dataclasses import dataclass
from collections import OrderedDict
from enum import Enum as PyEnum
from typing import Dict

from .composite import Interface, Reverse, GenericMember
from .number import logic
from .net_type import NetType
from .module import GenericModule
from .auto_input import ClkPort, RstPort
from .port import Input, Output, Junction, Wire
from .exceptions import SyntaxErrorException
from .number import Unsigned
from .primitives import Reg, SelectOne
from .gates import or_gate

class ApbBaseIf(Interface):

    #APB signalling
    #
    #            <-- read -->      <-- write ->
    #    CLK     \__/^^\__/^^\__/^^\__/^^\__/^^\__/^^\__/
    #    psel    ___/^^^^^^^^^^^\_____/^^^^^^^^^^^\______
    #    penable _________/^^^^^\___________/^^^^^\______
    #    pready  ---------/^^^^^\-----------/^^^^^\------
    #    pwrite  ---/^^^^^^^^^^^\-----\___________/------
    #    paddr   ---<===========>-----<===========>------
    #    prdata  ---------<=====>------------------------
    #    pwdata  ---------------------<===========>------

    pwrite = logic
    psel = logic
    penable = logic
    pready = Reverse(logic)



_apb_if_cache = {}

def ApbIf(data_type: NetType, addr_type: NetType = None) -> type:
    """Creates and returns an APB interface type for the specified datatype.

    :param data_type: The NetType for the prdata and pwdata members of the APB interface

    :return: Returns an ApbBaseIf sub-class with the properly typed prdata and pwdata members.
    """

    key = (data_type, addr_type)
    if key in _apb_if_cache:
        return _apb_if_cache[key]
    type_name = f"ApbIf_D[{data_type.get_type_name()}]" if addr_type is None else f"ApbIf_D[{data_type.get_type_name()}]_A[{addr_type.get_type_name()}]"
    ApbIfType = type(type_name, (ApbBaseIf,), {})
    ApbIfType.add_member("pwdata", data_type)
    ApbIfType.add_member("prdata", Reverse(data_type))
    if addr_type is not None:
        ApbIfType.add_member("paddr", addr_type)
    else:
        ApbIfType.add_member("paddr", GenericMember)
    _apb_if_cache[key] = ApbIfType
    return ApbIfType


class ApbReg(GenericModule):
    clk = ClkPort()
    rst = RstPort()

    write_strobe = Output(logic)
    read_strobe = Output(logic)

    apb_bus = Input()

    def construct(self, address=None):
        self.address = address
        self.fields: Dict[str, 'ApbReg.FieldDesc'] = OrderedDict()
        self.bitmask = []
        #self.in_add_field = False

    class Kind(PyEnum):
        ctrl = 0,
        stat = 1,
        both = 2

    @dataclass
    class FieldDesc(object):
        high_bit: int
        low_bit: int
        ctrl_port: Junction = None
        stat_port: Junction = None

    def add_field(self, name, high_bit, low_bit, kind: 'ApbReg.Kind', net_type: NetType = None):
        if name in self.fields:
            raise SyntaxErrorException(f"Field name {name} is already used")
        if high_bit < low_bit:
            raise SyntaxErrorException(f"Bit-range higher ({high_bit}) end must higher then the lower end ({low_bit})")

        desc = ApbReg.FieldDesc(high_bit, low_bit)
        while len(self.bitmask) <= high_bit:
            self.bitmask.append(0)

        width = high_bit - low_bit + 1
        for ibit in range(low_bit, high_bit+1):
            if self.bitmask[ibit] == 1:
                raise SyntaxErrorException(f"Bit {ibit} is already used")
            self.bitmask[ibit] = 1
        #with ScopedAttr(self, "in_add_field", True):
        if net_type is None:
            net_type = Unsigned(width)
        if kind == ApbReg.Kind.stat or kind == ApbReg.Kind.both:
            stat_port = self.create_named_port(f"{name}_stat", port_type=Input, net_type=net_type)
            desc.stat_port = stat_port
        if kind == ApbReg.Kind.ctrl or kind == ApbReg.Kind.both:
            ctrl_port = self.create_named_port(f"{name}_ctrl", port_type=Output, net_type=net_type)
            desc.ctrl_port = ctrl_port
        self.fields[name] = desc
        return desc

    def body(self):
        if self.address is not None:
            reg_decode = self.apb_bus.paddr == self.address
        else:
            reg_decode = 1

        write_strobe = self.apb_bus.psel & self.apb_bus.pwrite & self.apb_bus.penable & reg_decode
        self.write_strobe <<= write_strobe
        read_strobe = self.apb_bus.psel & ~self.apb_bus.pwrite & self.apb_bus.penable & reg_decode
        self.read_strobe <<= read_strobe

        self.apb_bus.pready <<= 1

        read_value = Wire(self.apb_bus.prdata.get_net_type())
        for field in self.fields.values():
            for fbit, rbit in enumerate(range(field.low_bit, field.high_bit+1)):
                read_value[rbit] <<= field.stat_port[fbit] if field.stat_port is not None else field.ctrl_port[fbit]
            if field.ctrl_port is not None:
                field.ctrl_port <<= Reg(self.apb_bus.pwdata[field.high_bit:field.low_bit], clock_en=write_strobe)
        for rbit, used in enumerate(self.bitmask):
            if used == 0:
                read_value[rbit] <<= 0
        for idx in range(len(self.bitmask), self.apb_bus.prdata.get_net_type().get_num_bits()):
            read_value[idx] <<= 0
        self.apb_bus.prdata <<= read_value


class ApbDecoder(GenericModule):
    """
    Connects several blocks to an APB bus. Each of them has its own range of addresses:

        decoder = ApbDecoder()
        decoder.input_port <<= self.apb
        uart.apb <<= decoder.add_block("uart", base=0x00, size=0x10)
        timer.apb <<= decoder.add_block("timer", base=0x10, size=0x10)

    Accesses to any other address end right away: writes are ignored and reads return 0. 'decode_error' is 1 for a clock cycle, at the
    end of such an access.

    There are no registers in this module, so accesses don't take any longer.
    """
    input_port = Input()
    decode_error = Output(logic)

    @dataclass
    class BlockDesc(object):
        base: int
        size: int
        port: Junction

    def construct(self):
        self.blocks: Dict[str, 'ApbDecoder.BlockDesc'] = OrderedDict()

    def add_block(self, name: str, base: int, size: int, bus_type: NetType = None) -> Junction:
        """
        Creates the port for a block that has the addresses from 'base' to 'base + size - 1', and returns it

        'size' must be a power of two, and 'base' a multiple of it. The block gets the whole address, including the bits that select it.

        If the block was made for shorter addresses, 'bus_type' is the type of its bus. It gets the lower bits in that case.
        """
        if name in self.get_ports():
            raise SyntaxErrorException(f"The decoder already has a port called '{name}'")
        if size < 1 or size & (size - 1) != 0:
            raise SyntaxErrorException(f"The size of block '{name}' must be a power of two. It is {size}")
        if base < 0 or base % size != 0:
            raise SyntaxErrorException(f"The base address of block '{name}' must be a multiple of its size, 0x{size:x}. It is 0x{base:x}")
        for other_name, other in self.blocks.items():
            if base < other.base + other.size and other.base < base + size:
                raise SyntaxErrorException(f"The addresses of block '{name}' overlap with the ones of block '{other_name}'")
        port = self.create_named_port(name, port_type=Output, net_type=bus_type)
        self.blocks[name] = ApbDecoder.BlockDesc(base, size, port)
        return port

    def body(self):
        if len(self.blocks) == 0:
            raise SyntaxErrorException("The decoder has no blocks. Use 'add_block' to add them")
        bus = self.input_port
        addr_bits = bus.paddr.get_num_bits()
        read_data = []
        ready = []
        selects = []
        for name, block in self.blocks.items():
            if block.base + block.size > 1 << addr_bits:
                raise SyntaxErrorException(f"The addresses of block '{name}' don't fit into the {addr_bits} address bits of the bus")
            port = block.port
            if not port.is_specialized():
                port.set_net_type(bus.get_net_type())
            offset_bits = block.size.bit_length() - 1
            select = bus.paddr[addr_bits-1:offset_bits] == block.base >> offset_bits if offset_bits < addr_bits else 1
            port_addr_bits = port.paddr.get_num_bits()
            if port_addr_bits < offset_bits:
                raise SyntaxErrorException(f"Block '{name}' has 0x{block.size:x} addresses, but its bus only has {port_addr_bits} address bits")
            port.psel <<= bus.psel & select
            port.penable <<= bus.penable
            port.pwrite <<= bus.pwrite
            port.paddr <<= bus.paddr[port_addr_bits-1:0] if port_addr_bits < addr_bits else bus.paddr
            port.pwdata <<= bus.pwdata
            selects.append(select)
            read_data += (select, port.prdata)
            ready += (select, port.pready)
        # The ranges don't overlap, so there's never more than one block selected
        bus.prdata <<= SelectOne(*read_data, default_port=0)
        bus.pready <<= SelectOne(*ready, default_port=1)
        self.decode_error <<= bus.psel & bus.penable & ~or_gate(*selects)
        del bus, port, select # These would be additional names for the ports in the generated code
