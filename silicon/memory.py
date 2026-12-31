# Memories have soooooo many variants, not even counting memory-compilers.
# What we support probably should support:
#
# MEMORY TYPE (both are supported)
# - ROM
# - RAM
# PORT CONFIGURATION (all supported)
# - Up to 2 ports
# - Read-only ports
# - Write-only ports
# - Read-write ports
# - Independent widths on each port
# READ PORTS (all supported)
# - 0-cycle latency (asynchronous access)
# - 1-cycle latency (registered data)
# - 2-cycle latency (registered address and data)
# WRITE PORTS
# - Byte-enables (or maybe section-enables?) <--- WE ONLY SUPPORT A SINGLE WRITE_ENABLE SIGNAL
# - 0-cycle latency
# - 1-cycle latency (registered address and data)
# READ-WRITE PORTS
# - All of the above, plus:
# - WRITE_FIRST (output data = write data during writes)        <--- WITH REGISTERED INPUTS
# - READ_FIRST (output data = old memory condent during writes) <--- WITH UNREGISTERED INPUTS AND REGISTERED OUTPUT
# - NO_CHANGE (output data = data from last read during writes) <--- I DON'T THINK WE SUPPORT THIS!!!
# PORT CONFLICTS (SYNC PORTS)
# - read  while write to same address: results in old memory content
# - read  while write to same address: results in data written (not supported by XILINX or ALTERA)
# - read  while read  to same address: as expected
# - write while write to same address: non-deterministic
# - read  while write to different address: as expected
# - read  while read  to different address: as expected
# - write while write to different address: as expected
# PORT CONFLICTS (ASYNC PORTS)
# - read  while write to same address: non-deterministic
# - read  while read  to same address: as expected
# - write while write to same address: non-deterministic
# - read  while write to different address: as expected
# - read  while read  to different address: as expected
# - write while write to different address: as expected
# ERROR-CORRECTION (only 'none' is supported)
# - None
# - Parity
# - ECC (might add extra latency)
# - ECC with auto-correct (needs read-modify-write cycles for failed reads)
# POWER MANAGEMENT (only 'none' is supported)
# - None
# - Clock-gating (retention)
# - Power-gating
# CONTENT MANAGEMENT (RAM) (only 'initial content' is supported)
# - Initial content
# - Reset to zero (sync/async)
# - Undefined on power-on
# CONTENT MANAGEMENT (ROM) (supported)
# - Initial content
# ALTERA SPECIALTIES:
# - Input and output registers can be independently clocked (that is different clock for read address and read data)
# - Address and data input can be independently registered or not (that is different latency for write address and write data)
# MISC:
# - Async memories (ASICs seem to have it)
# - External memories (let's not go there...)
# - JTAG support (ASIC only)
# - Line replacement (ASIC only)
# - Lots of technology parameters (ASIC only)
#
# Other notes:
# - It appears that no one (not even ASIC vendors) support more than 2 ports on SRAM arrays. So the two-port restriction seems prudent.
#    - That still leaves out register files, that can have many many ports. It might be worth breaking that application out though.
# - Memory compiler vendors:
#    - Synopsys
#    - ARM (Artisan)
#    - Essentially 'contact your foundry'
#    - There's a 'fake' memory generator, called 'OpenRAM' that can be used for experimentation
#    - There's another 'fake' memory generator, called CACTI (https://www.hpl.hp.com/research/cacti/)
#      that only generates size/power models but can still be useful potentially.

"""
For memories, you almost always want 'registered output' behavior. That
generates code similar to the inference patterns recommended by Xilinx:

always @ (posedge clk) begin
    if(we)
        mem[addr] <= din;
    memreg <= mem[addr];
end

NOTE: For write-first (or read-new-data) behavior Xilinx recommends this code:

always @ (posedge clk) begin
    if(we) begin
   	    mem[addr] <= din;
	    memreg <= din;
	end else begin
	    memreg <= mem[addr];
    end
end

which we never generate.
"""

from .module import GenericModule, has_port, Module, InlineBlock, InlineStatement
from .port import Input, Output, Wire, Port, EdgeType, Junction
from .auto_input import ClkPort
from .net_type import NetType, NetTypeFactory
from collections import OrderedDict
from dataclasses import dataclass
from .memory_style import MemoryStyle
from .composite import Struct
from .utils import str_block, is_power_of_two, first
from .sym_table import SymbolTable
from .netlist import Netlist
from .exceptions import SyntaxErrorException, InvalidPortError
from typing import Any, Optional, Sequence, Generator, Union, List, Dict, BinaryIO, TextIO, Callable, Tuple
from .number import logic, Unsigned
from .utils import TSimEvent, EdgeTrigger, explicit_adapt
from textwrap import indent
from .number import Unsigned, is_number
from .primitives import Reg, Select
from .sil_enum import is_enum
from io import BytesIO
import operator
from itertools import chain
import re

_HEX_FILE_BLOCK_SIZE = 4096
_HEX_FILE_TOKEN = re.compile(r"\s*(//|/\*|[^\s/]+|/)")

def _get_hex_file_tokens(f: TextIO) -> Generator[str, None, None]:
    """
    Returns the values and addresses in a text file, without the comments.

    The file is read in blocks, and only as far as needed: it can be much larger than the memory, or a single long line.
    """
    text = ""
    comment_end = None
    # The new-line at the end terminates the last token
    for block in chain(iter(lambda: f.read(_HEX_FILE_BLOCK_SIZE), ""), ("\n", )):
        text += block
        pos = 0
        while True:
            if comment_end is not None:
                end = text.find(comment_end, pos)
                if end == -1:
                    pos = max(pos, len(text) - 1) # The last character can be the first half of '*/'
                    break
                pos = end + len(comment_end)
                comment_end = None
            match = _HEX_FILE_TOKEN.match(text, pos)
            if match is None:
                pos = len(text)
                break
            if match.end() == len(text):
                break # It could continue in the next block
            pos = match.end()
            token = match.group(1)
            if token == "//":
                comment_end = "\n"
            elif token == "/*":
                comment_end = "*/"
            else:
                yield token
        text = text[pos:]

def _load_hex_file(file_name: str, content_depth: int) -> Dict[int, Optional[int]]:
    """
    Returns the content of a memory from a file in the format of $readmemh, which is what the generated code uses to load it.

    Values that don't fit into the memory are ignored. If the memory is full and there was no address in the file so far, the rest
    of it isn't even read. Values with unknown (x or z) digits are completely unknown.
    """
    content = {}
    addr = 0
    has_addresses = False
    with open(file_name, "rt") as f:
        for token in _get_hex_file_tokens(f):
            digits = token.replace("_", "")
            if token.startswith("@"):
                if re.fullmatch("@[0-9a-fA-F]+", digits) is None:
                    raise SyntaxErrorException(f"Invalid address '{token}' in memory content file {file_name}")
                addr = int(digits[1:], base=16)
                if addr >= content_depth:
                    raise SyntaxErrorException(f"Address '{token}' is outside of the memory of {content_depth} words in memory content file {file_name}")
                has_addresses = True
            elif addr < content_depth:
                if re.fullmatch("[0-9a-fA-FxXzZ]+", digits) is None:
                    raise SyntaxErrorException(f"Invalid value '{token}' in memory content file {file_name}")
                content[addr] = int(digits, base=16) if re.search("[xXzZ]", digits) is None else None
                addr += 1
            if addr >= content_depth and not has_addresses:
                break
    return content

def _get_content_word(value: Optional[int], addr: int, width: int) -> Optional[int]:
    """
    Returns the bits of a value in the content of a memory. Negative values are in two's complement, None is unknown.
    """
    if value is None:
        return None
    value = operator.index(value)
    if not -(1 << width) // 2 <= value < (1 << width):
        raise SyntaxErrorException(f"The initial value {value} for address {addr} doesn't fit into the {width} bits of the memory")
    return value & ((1 << width) - 1)

def init_mem(init_content, content_width, content_depth):
    """
    Returns the initial content of a memory as a dictionary of addresses and values. Addresses without a value are unknown.

    'init_content' can be one of these:
    - A string: the name of a file for $readmemh
    - bytes (or a bytearray): the bits of all the words without any gaps, starting with the lowest ones
    - A list (or anything else to loop over) with a value for each word
    - A function, which gets the width and the number of the words and returns something to loop over. Usually, it's a generator.

    Anything that doesn't fit into the memory is ignored.
    """
    leftover_bit_cnt = 0
    leftover_bits = 0
    def mask(bits) -> int: return (1 << bits) - 1
    def read_bits(f: BinaryIO, count: int) -> int:
        nonlocal leftover_bit_cnt, leftover_bits
        bytes_to_read = (count - leftover_bit_cnt + 7) // 8
        new_bytes = f.read(bytes_to_read)
        eof = len(new_bytes) < bytes_to_read
        if eof:
            count = len(new_bytes) * 8 + leftover_bit_cnt
        if count == 0 and len(new_bytes) == 0:
            raise EOFError()
        if count <= leftover_bit_cnt:
            ret_val = leftover_bits & mask(count)
            leftover_bit_cnt -= count
            leftover_bits >>= count
            return ret_val
        ret_val = leftover_bits
        count -= leftover_bit_cnt
        shift = leftover_bit_cnt
        idx = 0
        while count > 8:
            ret_val |= new_bytes[idx] << shift
            count -= 8
            idx += 1
            shift += 8
        ret_val |= (new_bytes[idx] & mask(count)) << shift
        leftover_bit_cnt = 8-count
        leftover_bits = new_bytes[idx] >> count
        return ret_val

    content = {}
    if init_content is not None:
        if isinstance(init_content, str):
            content = _load_hex_file(init_content, content_depth)
        elif not isinstance(init_content, (bytes, bytearray)):
            values = init_content(content_width, content_depth) if callable(init_content) else init_content
            # The values can be infinite, so the range has to be the first one
            for addr, value in zip(range(content_depth), values):
                content[addr] = _get_content_word(value, addr, content_width)
        else:
            f = BytesIO(init_content)
            with f:
                try:
                    for idx in range(content_depth):
                        content[idx] = read_bits(f, content_width)
                except EOFError:
                    pass
    return content

def get_word_count(addr_type: NetType) -> int:
    """
    Returns the number of words that an address of this type can reach
    """
    if is_number(addr_type) and addr_type.precision == 0:
        return addr_type.max_val + 1
    return 1 << addr_type.get_num_bits()

def get_memory_size(ports: Sequence[Tuple[int, int]]) -> int:
    """
    Returns the size of a memory in bits, from the number of words and their width for each of its ports: all of them can reach everything
    they can address. It always has complete words of the widest port.
    """
    max_width = max(width for _, width in ports)
    return max(-(-word_cnt * width // max_width) for word_cnt, width in ports) * max_width

"""
What happens if the same address is written and read in the same clock cycle?
The array itself is asynchronous for reads. Writes always happen at the clock
edge: registering the address, the data and the write-enable and then writing
an asynchronous array gives the same result. So, it only depends on the
settings of the *read* port, if it sees the new or the old data:

  registered_input  registered_output   the array is read         returns
      True              False           after the clock edge      new data
      True              True            after the clock edge      new data, a clock cycle later
      False             True            before the clock edge     old data
      False             False           continuously              old data before, new data after the edge

This is true for both reads on the same port and on the other one, and it is
what the generated RTL does as well.

_BasicMemory is the asynchronous array: it doesn't have any registers. If its
output is registered, that captures the old data.

NOTE: not all vendors support read-new-data behavior between different ports. If
they don't, the synthesis tool has to add bypass logic around the memory. Within
a single port, most (all?) vendors allow for configuring this.

Altera seems to *NOT* support read-new-data behavior on mixed-port setups, at
least in the MAX10 series:

https://cdrdv2-public.intel.com/667017/ug_m10_memory-683431-667017.pdf chapter 3.2.2.

Their Newer devices (Agilex 7) however seems to support read-new-data behavior
on mixed ports as well.

Xilins for their part (in 7 series) claims something similar:

https://docs.amd.com/v/u/en-US/ug473_7Series_Memory_Resources, Table 1-4.

This shows that the only reliable way of getting data out at all in this
scenario is to set *both* ports into read-first mode, in which case the
old data is returned on both ports.

"""
class _BasicMemory(GenericModule):
    class MemoryPort(object):
        def __init__(self):
            self.data_in = Input(default_value=None)
            self.write_en = Input(logic, default_value=0)
            self.write_clk = Input(logic, default_value=0)
            self.write_clk_en = Input(logic, default_value=1)
            self.addr = Input()
            self.data_out = Output()
            self.write_only = False # If set, data_out is not updated
            self.registered_write = False # If set, inputs changing together with write_clk are races, just like for registers

    def construct(self, port_cnt: int, init_content: Optional[Union[str, Callable]] = None):
        self.mem_ports: List[_BasicMemory.MemoryPort] = []
        self.do_log = False
        self.init_content = init_content
        for idx in range(port_cnt):
            port = _BasicMemory.MemoryPort()
            setattr(self, f"data_in_{idx}_port", port.data_in)
            setattr(self, f"write_en_{idx}_port", port.write_en)
            setattr(self, f"write_clk_{idx}_port", port.write_clk)
            setattr(self, f"write_clk_en_{idx}_port", port.write_clk_en)
            setattr(self, f"addr_{idx}_port", port.addr)
            setattr(self, f"data_out_{idx}_port", port.data_out)
            self.mem_ports.append(port)

    def set_port_type(self, port_idx: int, net_type: NetType):
        if port_idx > len(self.mem_ports):
            raise SyntaxErrorException(f"_BasicMemory {self} doesn't have a port {port_idx}")
        port = self.mem_ports[port_idx]
        if not is_number(net_type):
            raise SyntaxErrorException(f"_BasicMemory {self} only support Number-based interface types")
        port.data_out.set_net_type(net_type)
        port.data_in.set_net_type(net_type)

    def body(self):
        self.content_trigger = Wire(logic)

    def generate(self):
        raise SyntaxErrorException("BasicMem is a simulation model only. RTL generation is not supported.")

    def _setup(self):
        for idx, port in enumerate(self.mem_ports):
            try:
                try:
                    port.width = port.data_in.get_net_type().get_num_bits()
                    if not is_number(port.data_in.get_net_type()):
                        raise SyntaxErrorException(f"_BasicMemory {self} only support Number-based interface types")
                except AttributeError:
                    port.width = port.data_out.get_net_type().get_num_bits()
            except AttributeError:
                raise SyntaxErrorException(f"Memory port {idx} for {self} has neither its data input or output connected")

            try:
                port.depth = get_word_count(port.addr.get_net_type())
                if not is_number(port.addr.get_net_type()):
                    raise SyntaxErrorException(f"_BasicMemory {self} only support Number-based interface types")
            except AttributeError:
                raise SyntaxErrorException(f"Memory port {idx} for {self} has doesn't have its address port connected")
            port.has_read = not port.write_only and port.data_out.get_net_type() is not None # Not precise, but good enough: the only reason reads would fail if the output junction has no type

        max_width = max(port.width for port in self.mem_ports)
        for idx, port in enumerate(self.mem_ports):
            if max_width % port.width != 0:
                raise SyntaxErrorException(f"Memory width {max_width} is not divisible by width {port.width} of port {idx} for {self}.")



    def simulate(self, simulator: 'Simulator') -> TSimEvent:
        # We have some optional ports, but those would have drivers by this stage: a constant 'None' or '0' driver
        # We will simply trigger on all write clock and address ports, plus our own internal content_trigger
        self._setup()
        trigger_ports = []
        for port in self.mem_ports:
            # Nothing is written on the falling edge, so don't even wake up for that
            trigger_ports.append(EdgeTrigger(port.write_clk, EdgeType.Positive))
            if port.has_read:
                trigger_ports.append(port.addr)
        trigger_ports.append(self.content_trigger)
        trigger_ports = tuple(trigger_ports) # The simulator is faster if it knows that this can't change

        content_width = min(port.width for port in self.mem_ports)
        content_depth = get_memory_size(tuple((port.depth, port.width) for port in self.mem_ports)) // content_width
        if isinstance(self.init_content, str):
            # The generated code loads text files with $readmemh, so the values in it are as wide as the widest port
            ratio = max(port.width for port in self.mem_ports) // content_width
            content = {}
            for addr, value in init_mem(self.init_content, content_width * ratio, content_depth // ratio).items():
                for idx in range(ratio):
                    content[addr * ratio + idx] = value >> (idx * content_width) if value is not None else None # read_mem drops the upper bits
        else:
            content = init_mem(self.init_content, content_width, content_depth)


        def read_mem(addr: int, data_width: int) -> int:
            value = 0
            burst_size = data_width // content_width
            start_addr = addr * burst_size
            data_mask = (1 << content_width) - 1
            for burst_addr in range(start_addr + burst_size - 1, start_addr - 1, -1):
                try:
                    data_section = content[burst_addr]
                except KeyError:
                    return None
                if data_section is None:
                    return None
                value = (value << content_width) | (data_section & data_mask)
            return value

        def write_mem(addr:int, value: int, data_width: int):
            burst_size = data_width // content_width
            start_addr = addr * burst_size
            data_mask = (1 << content_width) - 1
            burst_value = value
            for burst_addr in range(start_addr, start_addr + burst_size):
                if burst_value is not None:
                    content[burst_addr] = burst_value & data_mask
                    burst_value >>= content_width
                else:
                    content[burst_addr] = None

        def sample(port: _BasicMemory.MemoryPort, input: Junction):
            # Same as in Reg: we don't know the value of an input that changes together with the clock
            if port.registered_write and input.get_sim_edge() != EdgeType.NoEdge:
                return None
            return input.sim_value

        def sample_write_en(port: _BasicMemory.MemoryPort) -> Optional[int]:
            enables = (sample(port, port.write_en), sample(port, port.write_clk_en))
            if any(enable == 0 for enable in enables): return 0
            return 1 if all(enable == 1 for enable in enables) else None

        while True:
            yield trigger_ports

            if self.do_log:
                simulator.log("Memory got triggered")
                if self.content_trigger.get_sim_edge() != EdgeType.NoEdge: simulator.log("CONTENT CHANGED TRIGGER")

            # This is an asynchronous memory with 'read-old-value' behavior.
            # However, if any writes are performed, that will trigger a 'content_trigger' change
            # So we will come back in the next delta step and do another read. This behavior
            # is good enough to capture the output in registers, if needed, but also properly
            # simulates the fact that this is an asynchronous array
            for idx, port in enumerate(self.mem_ports):
                # Read ports should only care about content and address changes
                if port.addr.get_sim_edge() == EdgeType.NoEdge and self.content_trigger.get_sim_edge() == EdgeType.NoEdge:
                    continue
                if not port.has_read:
                    continue
                try:
                    addr = int(port.addr.sim_value)
                except (TypeError, ValueError):
                    port.data_out <<= None
                    continue
                raw_value = read_mem(addr, port.width)
                if self.do_log: simulator.log(f"reading port {idx} addr {addr} returning value {raw_value}")
                port.data_out <<= raw_value

            content_changed = False
            for idx, port in enumerate(self.mem_ports):
                we_edge_type = port.write_clk.get_sim_edge()
                if we_edge_type == EdgeType.Undefined:
                    # We don't know if there was an edge: clear the whole memory
                    if simulator.now > 0 and sample_write_en(port) != 0:
                        content.clear()
                    content_changed = True
                    continue
                if we_edge_type == EdgeType.Positive:
                    # Nothing is written if the enables are unknown: that's what 'if (write_en)' does in the generated RTL
                    if sample_write_en(port) == 1:
                        try:
                            addr = int(sample(port, port.addr))
                        except (TypeError, ValueError):
                            # There was an edge, but we don't know which address was written: clear the whole memory
                            content.clear()
                            content_changed = True
                            continue
                        try:
                            raw_value = int(sample(port, port.data_in))
                        except (TypeError, ValueError):
                            raw_value = None

                        if self.do_log: simulator.log(f"writing port {idx} addr {addr} with value {raw_value}")
                        write_mem(addr, raw_value, port.width)

                        content_changed = True

                    if self.do_log: simulator.log(f"     content: {content}")

            if content_changed:
                self.content_trigger <<= 1 if self.content_trigger == 0 else 0


@dataclass
class MemoryPortConfig:
    """
    The settings of a memory port

    If there's no 'addr_type' or 'data_type', these are the types of the nets that are connected to 'addr' and 'data_in'. Ports that can
    only read need a 'data_type'.

    'registered_input' and 'registered_output' are for reads. Writes always happen at the clock edge, and the new value is in the array right
    after it. That's the same as registering the address, the data and the write-enable, and then writing to an asynchronous array.
    """
    addr_type: Optional[NetType] = None
    data_type: Optional[NetType] = None
    registered_input: bool = True
    registered_output: bool = False
    prefix: Optional[str] = None

@dataclass
class MemoryConfig:
    port_configs: Sequence[MemoryPortConfig]
    init_content: Optional[Union[str, bytes, Sequence[int], Callable]] = None # See 'init_mem'

# TODO:
# - Add read-enable port
# - Add reset option for registers
# - Add byte-enables
# NOTE:
# - The current implementation correctly identifies if the various port-clocks are sourced by the same clock source and will generate
#   the appropriate reference to a common clock port name. This is due to the behavior of XNets and the way we look up rhs-name for the clocks.
#   HOWEVER: that means that if we've used the same 'template' in a single-clock and in a dual-clock configuration, we'll have to make sure
#            that they don't compare equal and a different module body is generated (and referenced) for each. It is important to note that
#            there's nothing different between these objects! It's just that they are *used* differently, yet they generate different bodies.

class _Memory(GenericModule):
    INPUT = 1
    OUTPUT = 2
    def construct(self, config: MemoryConfig):
        from copy import deepcopy
        self.config = deepcopy(config)
        self.optional_ports = OrderedDict()
        self.primary_port_config = None
        self.secondary_port_configs = []
        self.mem_size = None
        self.mem_data_bits = None
        self.mem_max_data_bits = None
        self.mem_addr_range = None
        self.addr_reg_symbols = []
        for idx, port_config in enumerate(self.config.port_configs):
            port_prefix = f"port{idx+1}"
            if port_config is not None:
                if port_config.prefix is None:
                    if self.get_port_count() == 1:
                        port_config.real_prefix = ""
                    else:
                        port_config.real_prefix = port_prefix + "_"
                else:
                    port_config.real_prefix = port_config.prefix + "_"
        for port_config in self.config.port_configs:
            setattr(self, f"{port_config.real_prefix}addr", Input(port_config.addr_type))
            self.optional_ports[f"{port_config.real_prefix}data_in"] = (port_config.data_type, Memory.INPUT)
            self.optional_ports[f"{port_config.real_prefix}data_out"] = (port_config.data_type, Memory.OUTPUT)
            self.optional_ports[f"{port_config.real_prefix}write_en"] = (logic, Memory.INPUT)
            self.optional_ports[f"{port_config.real_prefix}clk_en"] = (logic, Memory.INPUT)
            setattr(
                self,
                f"{port_config.real_prefix}clk",
                ClkPort(
                    auto_port_names = (
                        f"{port_config.real_prefix}clk",
                        f"{port_config.real_prefix}clock",
                        "clk",
                        "clock",
                        f"{port_config.real_prefix}clk_port",
                        f"{port_config.real_prefix}clock_port",
                        "clk_port",
                        "clock_port"
                    )
                )
            )
            self.addr_reg_symbols.append(self._create_symbol(f"{port_config.real_prefix}addr_reg"))
        self.mem_symbol = self._create_symbol("mem")
        if len(self.addr_reg_symbols) == 0:
            self.addr_reg_symbols.append(self._create_symbol("addr_reg"))

    def create_named_port_callback(self, name: str, net_type: Optional['NetType'] = None) -> Optional[Port]:
        """
        Called from the framework when unknown ports are accessed. This allows for dynamic port creation, though the default is to do nothing.
        Port creation should be as restrictive as possible and for any non-supported name, return None.
        This allows for regular attribute creation for non-port attributes.
        NOTE: create_named_port_callback should return the created port object instead of directly adding it to self
        """
        if name in self.optional_ports:
            if net_type is not None and net_type is not self.optional_ports[name][0]:
                raise SyntaxErrorException("Net type '{net_type}' is not valid for optional port '{name}'")
            if self.optional_ports[name][1] == Memory.INPUT:
                return Input(self.optional_ports[name][0])
            elif self.optional_ports[name][1] == Memory.OUTPUT:
                return Output(self.optional_ports[name][0])
            else:
                assert False
        raise InvalidPortError()

    def get_port_count(self) -> int:
        return len(self.config.port_configs)

    def _get_port_ports(self, port_config) -> Sequence[Port]:
        data_in_port = getattr(self, f"{port_config.real_prefix}data_in", None)
        data_out_port = getattr(self, f"{port_config.real_prefix}data_out", None)
        write_en_port = getattr(self, f"{port_config.real_prefix}write_en", None)
        addr_port = getattr(self, f"{port_config.real_prefix}addr")
        clk_port = getattr(self, f"{port_config.real_prefix}clk", None)
        clk_en_port = getattr(self, f"{port_config.real_prefix}clk_en", None)
        return data_in_port, data_out_port, write_en_port, addr_port, clk_port, clk_en_port

    def _setup(self):
        has_data_in = False

        for port_config in self.config.port_configs:
            data_conf_bits = port_config.data_type.get_num_bits() if port_config.data_type is not None else None
            addr_conf_bits = port_config.addr_type.get_num_bits() if port_config.addr_type is not None else None

            data_in_port, data_out_port, write_en_port, addr_port, clk_port, clk_en_port = self._get_port_ports(port_config)

            has_data_in |= data_in_port is not None

            if data_in_port is None and data_out_port is None:
                raise SyntaxErrorException(f"Memory has neither its read nor its write data connected. That's not a valid use of a memory")
            if write_en_port is not None and data_in_port is None:
                raise SyntaxErrorException("If a memory has a write-enable, it must have a corresponding data")
            #if not port_config.registered_input and data_in_port is not None:
            #    raise SyntaxErrorException("Unregistered inputs are only supported for read ports on inferred memories")

            if data_in_port is not None:
                data_in_bits = data_in_port.get_net_type().get_num_bits()
                if data_conf_bits is not None and data_conf_bits < data_in_bits:
                    raise SyntaxErrorException(f"Memory was specified as {data_conf_bits} wide in config, yet data input port is {data_in_bits} wide")
            if data_out_port is not None:
                data_out_bits = data_out_port.get_net_type().get_num_bits()
                if data_conf_bits is not None and data_conf_bits < data_out_bits:
                    raise SyntaxErrorException(f"Memory was specified as {data_conf_bits} wide in config, yet data output port is {data_out_bits} wide")

            if data_conf_bits is not None:
                data_bits = data_conf_bits
            elif data_in_port is not None and data_out_port is not None:
                data_bits = max(data_in_bits, data_out_bits)
            elif data_in_port is not None:
                data_bits = data_in_bits
            elif data_out_port is not None:
                data_bits = data_out_bits
            else:
                assert False, "We should have caught this above"

            addr_bits = addr_port.get_net_type().get_num_bits()
            if addr_conf_bits is not None and addr_bits > addr_conf_bits:
                raise SyntaxErrorException(f"Memory was specified with address width of {addr_conf_bits} in config, yet address input port is {addr_bits} wide")
            if addr_conf_bits is not None:
                addr_bits = max(addr_conf_bits, addr_bits)
            port_config.addr_bits = addr_bits
            port_config.word_cnt = get_word_count(addr_port.get_net_type())
            port_config.data_bits = data_bits

        if not has_data_in and self.config.init_content is None:
            raise SyntaxErrorException(f"For ROMs, init_content must be specified")

        # Determine memory size
        self.mem_max_data_bits = 0
        self.mem_data_bits = None
        for port_config in self.config.port_configs:
            data_bits = port_config.data_bits
            self.mem_max_data_bits = max(data_bits, self.mem_max_data_bits)
            self.mem_data_bits = data_bits if self.mem_data_bits is None else min(data_bits, self.mem_data_bits)
        self.mem_size = get_memory_size(tuple((port_config.word_cnt, port_config.data_bits) for port_config in self.config.port_configs))
        self.mem_addr_range = self.mem_size // self.mem_data_bits

        # Finding primary and secondary ports, while checking for port compatibility
        for port_config in self.config.port_configs:
            data_bits = port_config.data_bits
            if self.mem_max_data_bits % data_bits != 0:
                raise SyntaxErrorException(f"For multi-port memories, data sizes on all ports must be integer multiples of one another")
            ratio = self.mem_max_data_bits // data_bits
            if not is_power_of_two(ratio):
                raise SyntaxErrorException(f"For multi-port memories, data size ratios must be powers of 2")

            port_config.mem_ratio = ratio
            if ratio == 1 and self.primary_port_config is None:
                self.primary_port_config = port_config
            else:
                self.secondary_port_configs.append(port_config)

        # Checking port interactions
        primary_data_in_port, primary_data_out_port, _, _, _, _ = self._get_port_ports(self.primary_port_config)

        has_data_in = primary_data_in_port is not None
        has_data_out = primary_data_out_port is not None
        for secondary_port_config in self.secondary_port_configs:
            secondary_data_in_port, secondary_data_out_port, _, _, _, _ = self._get_port_ports(secondary_port_config)
            has_data_in |= secondary_data_in_port is not None
            has_data_out |= secondary_data_out_port is not None

        if not has_data_in and not has_data_out:
            raise SyntaxErrorException(f"Memory has neither its read nor its write data connected. That's not a valid use of a memory")
        if not has_data_in and self.config.init_content is None:
            raise SyntaxErrorException(f"For ROMs, init_content must be specified")

    def body(self):
        self._setup()

        # Reads and writes use separate ports on the array, as only the address of the reads goes through a register:
        # the array writes at the clock edge, which already is the same as registering all inputs of an asynchronous write.
        port_ports = tuple(self._get_port_ports(port_config) for port_config in self.config.port_configs)
        inner_port_cnt = sum((data_in_port is not None) + (data_out_port is not None) for data_in_port, data_out_port, *_ in port_ports)
        inner_mem = _BasicMemory(inner_port_cnt, self.config.init_content)
        #inner_mem.do_log = True
        inner_ports = iter(enumerate(inner_mem.mem_ports))
        for port_config, (data_in_port, data_out_port, write_en_port, addr_port, clk_port, clk_en_port) in zip(self.config.port_configs, port_ports):
            data_type = Unsigned(port_config.data_bits)
            if data_in_port is not None:
                idx, inner_port = next(inner_ports)
                inner_mem.set_port_type(idx, data_type)
                inner_port.write_only = True
                inner_port.registered_write = port_config.registered_input
                inner_port.data_in <<= data_in_port
                inner_port.addr <<= addr_port
                inner_port.write_en <<= write_en_port if write_en_port is not None else 1
                inner_port.write_clk <<= clk_port
                if clk_en_port is not None:
                    inner_port.write_clk_en <<= clk_en_port
            if data_out_port is not None:
                idx, inner_port = next(inner_ports)
                inner_mem.set_port_type(idx, data_type)
                inner_port.addr <<= Reg(addr_port, clock_port=clk_port, clock_en=clk_en_port) if port_config.registered_input else addr_port
                data_out_port <<= Reg(inner_port.data_out, clock_port=clk_port, clock_en=clk_en_port) if port_config.registered_output else inner_port.data_out

    def generate_init_content(self, back_end: 'BackEnd', memory_name: str) -> str:
        rtl_body = ""
        if self.config.init_content is not None:
            rtl_body += f"initial begin\n"
            with back_end.indent_block():
                if isinstance(self.config.init_content, str):
                    # A literal backslash in a filename must not start a SystemVerilog escape.
                    filename = self.config.init_content.replace("\\", "\\\\").replace('"', '\\"')
                    rtl_body += back_end.indent(f'$readmemh("{filename}", mem);\n')
                else:
                    content = init_mem(self.config.init_content, self.mem_data_bits, self.mem_addr_range)
                    factor2d = self.mem_max_data_bits // self.mem_data_bits
                    for addr, data in content.items():
                        if data is None:
                            continue
                        if factor2d != 1:
                            outer_addr = addr // factor2d
                            inner_addr = addr % factor2d
                            rtl_body += back_end.indent(f"{memory_name}[{outer_addr}][{inner_addr}] <= {self.mem_data_bits}'h{data:x};\n")
                        else:
                            rtl_body += back_end.indent(f"{memory_name}[{addr}] <= {self.mem_data_bits}'h{data:x};\n")
            rtl_body += f"end\n"
            rtl_body += f"\n"

        return rtl_body

    def _generate_memory_attributes(self, back_end: 'BackEnd') -> str:
        """
        The attributes and marks of the 'Memory' are for the array: many tools ignore them anywhere else.
        """
        return back_end.generate_attributes(self._impl.parent._impl.get_instance_attributes(back_end))

    def _create_symbol(self, base_name: str) -> object:
        class Instance(object): pass
        instance = Instance()
        scope_table = self._impl.netlist.symbol_table[self]
        scope_table.add_soft_symbol(instance, base_name)
        return instance

    def _get_symbol_name(self, netlist: 'Netlist', obj: object) -> str:
        return first(netlist.symbol_table[self].get_names(obj))

    def generate_single_port_memory(self, netlist: 'Netlist', back_end: 'BackEnd', target_namespace: 'Module') -> str:
        # Sing-port memory
        port_config = self.config.port_configs[0]

        memory_name = self._get_symbol_name(netlist, self.mem_symbol)

        data_bits = port_config.data_bits
        addr_bits = port_config.addr_bits

        attributes = self._generate_memory_attributes(back_end)
        rtl_body =  f"{attributes}logic [{data_bits-1}:0] {memory_name} [0:{self.mem_addr_range-1}];\n"

        rtl_body += self.generate_init_content(back_end, memory_name)

        data_in_port, data_out_port, write_en_port, addr_port, clk_port, clk_en_port = self._get_port_ports(port_config)

        data_in, _ = data_in_port.get_rhs_expression(back_end, target_namespace) if data_in_port is not None else (None, None)
        data_out = data_out_port.get_lhs_name(back_end, target_namespace) if data_out_port is not None else None
        write_en, _ = write_en_port.get_rhs_expression(back_end, target_namespace) if write_en_port is not None else (None, None)
        addr, _ = addr_port.get_rhs_expression(back_end, target_namespace) if addr_port is not None else (None, None)
        clk, _ = clk_port.get_rhs_expression(back_end, target_namespace, None, back_end.get_operator_precedence("()")) if clk_port is not None else (None, None)
        clk_en, _ = clk_en_port.get_rhs_expression(back_end, target_namespace) if clk_en_port is not None else (None, None)

        if data_out_port is not None:
            if port_config.registered_input:
                addr_name = self._get_symbol_name(netlist, self.addr_reg_symbols[0])
                rtl_body += f"logic [{addr_bits-1}:0] {addr_name};\n"
            else:
                addr_name = addr
        if data_in_port is not None or (data_out_port is not None and (port_config.registered_input or port_config.registered_output)):
            rtl_body += f"always @(posedge {clk}) begin\n"
            with back_end.indent_block():
                if clk_en_port is not None:
                    rtl_body += back_end.indent(f"if ({clk_en}) begin\n")
                with back_end.indent_block(clk_en_port is not None):
                    if data_in_port is not None:
                        if write_en_port is not None:
                            rtl_body += back_end.indent(f"if ({write_en}) begin\n")
                            with back_end.indent_block():
                                rtl_body += back_end.indent(f"{memory_name}[{addr}] <= {data_in};\n")
                            rtl_body += back_end.indent(f"end\n")
                        else:
                            rtl_body += back_end.indent(f"{memory_name}[{addr}] <= {data_in};\n")
                    if data_out_port is not None and port_config.registered_input:
                        rtl_body += back_end.indent(f"{addr_name} <= {addr};\n")
                    if data_out_port is not None and port_config.registered_output:
                        rtl_body += back_end.indent(f"{data_out} <= {memory_name}[{addr_name}];\n")
                if clk_en_port is not None:
                    rtl_body += back_end.indent(f"end\n")
            rtl_body += f"end\n"
        if data_out_port is not None and not port_config.registered_output:
            rtl_body += f"assign {data_out} = {memory_name}[{addr_name}];\n"
        return rtl_body

    def generate_dual_port_memory(self, netlist: 'Netlist', back_end: 'BackEnd', target_namespace: 'Module') -> str:
        memory_name = self._get_symbol_name(netlist, self.mem_symbol)

        rtl_body = ""

        mixed_ratios = False
        for secondary_port_config in self.secondary_port_configs:
            if secondary_port_config.mem_ratio != 1:
                mixed_ratios = True
                break

        # It's really hard to generate proper RTL for more than two ports, not to mention that it won't synthesize anyway...
        assert len(self.secondary_port_configs) == 1
        mem_ratio = self.secondary_port_configs[0].mem_ratio

        attributes = self._generate_memory_attributes(back_end)
        if mixed_ratios:
            # Every element of the array is a word of the widest port, while mem_addr_range is in words of the narrowest one
            rtl_body =  f"{attributes}reg [{mem_ratio-1}:0] [{self.mem_data_bits-1}:0] {memory_name} [0:{self.mem_addr_range//mem_ratio-1}];\n"
        else:
            rtl_body =  f"{attributes}reg [{self.mem_data_bits-1}:0] {memory_name} [0:{self.mem_addr_range-1}];\n"
        rtl_body += f"\n"

        rtl_body += self.generate_init_content(back_end, memory_name)

        for idx, port_config in enumerate(self.config.port_configs):
            data_in_port, data_out_port, write_en_port, addr_port, clk_port, clk_en_port = self._get_port_ports(port_config)

            data_in, _ = data_in_port.get_rhs_expression(back_end, target_namespace) if data_in_port is not None else (None, None)
            data_out = data_out_port.get_lhs_name(back_end, target_namespace) if data_out_port is not None else None
            write_en, _ = write_en_port.get_rhs_expression(back_end, target_namespace) if write_en_port is not None else (None, None)
            addr, _ = addr_port.get_rhs_expression(back_end, target_namespace) if addr_port is not None else (None, None)
            clk, _ = clk_port.get_rhs_expression(back_end, target_namespace, None, back_end.get_operator_precedence("()")) if clk_port is not None else (None, None)
            clk_en, _ = clk_en_port.get_rhs_expression(back_end, target_namespace) if clk_en_port is not None else (None, None)

            if data_out_port is not None:
                if port_config.registered_input:
                    addr_name = self._get_symbol_name(netlist, self.addr_reg_symbols[idx])
                    rtl_body += f"logic [{port_config.addr_bits-1}:0] {addr_name};\n"
                else:
                    addr_name = addr
            # We have a ton of case to consider:
            #  data_in    data_out    reg_in   reg_out
            #    -            -          ?        ?     -> no RTL needed (4 cases)
            #    Yes          -          -        ?     -> not supported (2 cases)
            #    Yes          Yes        -        ?     -> not supported (2 cases)

            #    Yes          -          Yes      ?     -> first and second if statements (2 cases)
            #    Yes          Yes        Yes      ?     -> first and second if statements (2 cases)
            #    -            Yes        -        -     -> second if
            #    -            Yes        -        Yes
            #    -            Yes        Yes      -     -> first and second if statements (2 cases)
            #    -            Yes        Yes      Yes

            if data_in_port is not None or (data_out_port is not None and port_config.registered_input):
                rtl_body += back_end.indent(f"always @(posedge {clk}) begin\n")
                with back_end.indent_block():
                    if clk_en_port is not None:
                        rtl_body += back_end.indent(f"if ({clk_en}) begin\n")
                    with back_end.indent_block(clk_en_port is not None):
                        with back_end.indent_block(clk_en_port is not None):
                            if data_in_port is not None:
                                if write_en_port is not None:
                                    rtl_body += back_end.indent(f"if ({write_en}) begin\n")
                                with back_end.indent_block(write_en_port is not None):
                                    if port_config.mem_ratio == 1:
                                        rtl_body += back_end.indent(f"{memory_name}[{addr}] <= {data_in};\n")
                                    else:
                                        rtl_body += back_end.indent(f"{memory_name}[{addr} / {port_config.mem_ratio}][{addr} % {port_config.mem_ratio}] <= {data_in};\n")
                                if write_en_port is not None:
                                    rtl_body += back_end.indent(f"end\n")
                            if data_out_port is not None and port_config.registered_input:
                                rtl_body += back_end.indent(f"{addr_name} <= {addr};\n")
                            if data_out_port is not None and port_config.registered_output:
                                if port_config.mem_ratio == 1:
                                    rtl_body += back_end.indent(f"{data_out} <= {memory_name}[{addr_name}];\n")
                                else:
                                    rtl_body += back_end.indent(f"{data_out} <= {memory_name}[{addr_name} / {port_config.mem_ratio}][{addr_name} % {port_config.mem_ratio}];\n")
                        if clk_en_port is not None:
                            rtl_body += back_end.indent(f"end\n")
                rtl_body += f"end\n"

            if data_in_port is None and data_out_port is not None and not port_config.registered_input:
                if port_config.registered_output:
                    rtl_body += f"always @(posedge {clk}) begin\n"
                    with back_end.indent_block():
                        if clk_en_port is not None:
                            rtl_body += back_end.indent(f"if ({clk_en}) begin\n")
                        with back_end.indent_block(clk_en_port is not None):
                            if port_config.mem_ratio == 1:
                                rtl_body += back_end.indent(f"{data_out} <= {memory_name}[{addr_name}];\n")
                            else:
                                rtl_body += back_end.indent(f"{data_out} <= {memory_name}[{addr_name} / {port_config.mem_ratio}][{addr_name} % {port_config.mem_ratio}];\n")
                        if clk_en_port is not None:
                            rtl_body += back_end.indent(f"end\n")
                    rtl_body += f"end\n"

            if data_out_port is not None and not port_config.registered_output:
                if port_config.mem_ratio == 1:
                    rtl_body += f"assign {data_out} = {memory_name}[{addr_name}];\n"
                else:
                    rtl_body += f"assign {data_out} = {memory_name}[{addr_name} / {port_config.mem_ratio}][{addr_name} % {port_config.mem_ratio}];\n"
            rtl_body += f"\n"

        return rtl_body

    def get_inline_block(self, back_end: 'BackEnd', target_namespace: 'Module') -> Generator[InlineBlock, None, None]:
        yield InlineStatement(self.get_outputs().values(), self.generate_inline_statement(back_end, target_namespace))

    def generate_inline_statement(self, back_end: 'BackEnd', target_namespace: 'Module') -> str:
        #rtl_header = self._impl.generate_module_header(back_end)

        # Go through the ports again and make sure they're compatible with the geometry
        if self.get_port_count() == 0:
            raise SyntaxErrorException(f"All memory instances must have at least one port")
        if self.get_port_count() == 1:
            rtl_body = self.generate_single_port_memory(self._impl.netlist, back_end, target_namespace)
        elif self.get_port_count() == 2:
            rtl_body = self.generate_dual_port_memory(self._impl.netlist, back_end, target_namespace)
        else:
            raise SyntaxErrorException(f"No more than two ports are supported on memory instances")

        #ret_val = (
        #    str_block(rtl_header, "", "\n\n") +
        #    str_block(back_end.indent(rtl_body), "", "\n") +
        #    "endmodule"
        #)
        return rtl_body

    #def generate(self, netlist: 'Netlist', back_end: 'BackEnd') -> str:



class _Word(NetTypeFactory, net_type=Struct):
    """
    A Struct with a single member. The conversion between a Struct and an Unsigned keeps the bits of its members, whatever their type is.
    The one between two Numbers keeps the value, so that's not possible if one of the types can't represent it.
    """
    @classmethod
    def construct(cls, net_type: Optional[NetType], data_type: NetType):
        if net_type is not None:
            net_type.add_member("value", data_type)
        return f"Word_{data_type.__name__}", data_type

class Memory(GenericModule):
    INPUT = 1
    OUTPUT = 2
    def construct(self, config: MemoryConfig):
        from copy import deepcopy
        self.config = deepcopy(config)
        self.optional_ports = OrderedDict()
        for idx, port_config in enumerate(self.config.port_configs):
            port_prefix = f"port{idx+1}"
            if port_config is not None:
                if port_config.prefix is None:
                    if self.get_port_count() == 1:
                        port_config.real_prefix = ""
                    else:
                        port_config.real_prefix = port_prefix + "_"
                else:
                    port_config.real_prefix = port_config.prefix + "_"
        for port_config in self.config.port_configs:
            setattr(self, f"{port_config.real_prefix}addr", Input(port_config.addr_type))
            self.optional_ports[f"{port_config.real_prefix}data_in"] = (port_config.data_type, Memory.INPUT)
            self.optional_ports[f"{port_config.real_prefix}data_out"] = (port_config.data_type, Memory.OUTPUT)
            self.optional_ports[f"{port_config.real_prefix}write_en"] = (logic, Memory.INPUT)
            self.optional_ports[f"{port_config.real_prefix}clk_en"] = (logic, Memory.INPUT)
            setattr(
                self,
                f"{port_config.real_prefix}clk",
                ClkPort(
                    auto_port_names = (
                        f"{port_config.real_prefix}clk",
                        f"{port_config.real_prefix}clock",
                        "clk",
                        "clock",
                        f"{port_config.real_prefix}clk_port",
                        f"{port_config.real_prefix}clock_port",
                        "clk_port",
                        "clock_port"
                    )
                )
            )

    def create_named_port_callback(self, name: str, net_type: Optional['NetType'] = None) -> Optional[Port]:
        """
        Called from the framework when unknown ports are accessed. This allows for dynamic port creation, though the default is to do nothing.
        Port creation should be as restrictive as possible and for any non-supported name, return None.
        This allows for regular attribute creation for non-port attributes.
        NOTE: create_named_port_callback should return the created port object instead of directly adding it to self
        """
        if name in self.optional_ports:
            if net_type is not None and net_type is not self.optional_ports[name][0]:
                raise SyntaxErrorException("Net type '{net_type}' is not valid for optional port '{name}'")
            if self.optional_ports[name][1] == Memory.INPUT:
                return Input(self.optional_ports[name][0])
            elif self.optional_ports[name][1] == Memory.OUTPUT:
                return Output(self.optional_ports[name][0])
            else:
                assert False
        raise InvalidPortError()

    def get_port_count(self) -> int:
        return len(self.config.port_configs)

    def has_instance_attributes(self) -> bool:
        return False # They are for the array in the body

    def is_rom(self) -> bool:
        """
        Returns True if none of the ports can write
        """
        return not any(has_port(self, f"{port_config.real_prefix}data_in") for port_config in self.config.port_configs)

    def _get_read_port_configs(self) -> Sequence[MemoryPortConfig]:
        return tuple(port_config for port_config in self.config.port_configs if has_port(self, f"{port_config.real_prefix}data_out"))

    def has_registered_outputs(self) -> bool:
        """
        Returns True if all ports that can read have a registered output
        """
        return all(port_config.registered_output for port_config in self._get_read_port_configs())

    def _can_be_block_memory(self) -> bool:
        """
        Memory blocks have a register on the input or the output of all ports
        """
        return all(port_config.registered_input or port_config.registered_output for port_config in self._get_read_port_configs())

    def accepts_mark(self, mark: str) -> bool:
        return True

    def accepts_default_mark(self, mark: str, **arguments: Any) -> bool:
        # A default is for all the memories in a module, so it doesn't have to be possible for each one of them
        return mark == "mark_memory_style" and (arguments["style"] != MemoryStyle.block or self._can_be_block_memory())

    def _check_memory_style(self) -> None:
        """
        Checks the style that's set on the memory itself. That's not a default, so it has to be possible.
        """
        for arguments in self._impl.get_own_marks("mark_memory_style"):
            if not isinstance(arguments.get("style"), MemoryStyle):
                raise SyntaxErrorException(f"The memory style of {self} must be a MemoryStyle. It is {arguments.get('style')!r}")
            if arguments["style"] == MemoryStyle.block and not self._can_be_block_memory():
                raise SyntaxErrorException(f"{self} can't be a block RAM: it has a port that can read without a register on its input or output")

    def _check_addresses(self) -> None:
        for idx, port_config in enumerate(self.config.port_configs):
            addr_type = getattr(self, f"{port_config.real_prefix}addr").get_net_type()
            if is_number(addr_type) and addr_type.min_val < 0:
                raise SyntaxErrorException(
                    f"The address of memory port {idx + 1} can be negative: it's between {addr_type.min_val} and {addr_type.max_val}. "
                    "Use a type for it that starts at 0 or above, such as Unsigned"
                )

    def _set_missing_data_types(self, config: MemoryConfig) -> None:
        """
        Finds the data type of the ports that have none in their configuration. The data that's read has the type of the data that's written.
        """
        for idx, port_config in enumerate(config.port_configs):
            if port_config.data_type is not None:
                continue
            ports = self.get_ports()
            data_in_port = ports.get(f"{port_config.real_prefix}data_in")
            data_out_port = ports.get(f"{port_config.real_prefix}data_out")
            if data_in_port is not None:
                port_config.data_type = data_in_port.get_net_type()
                if data_out_port is not None:
                    data_out_port.set_net_type(port_config.data_type)
            elif data_out_port is not None:
                raise SyntaxErrorException(f"Memory port {idx + 1} can only read, so there's nothing to get its data type from. Set 'data_type' in its MemoryPortConfig")

    def body(self):
        from copy import deepcopy
        self._check_memory_style()
        self._check_addresses()
        # Replace all data types with their equivalent number types
        mem_config = deepcopy(self.config)
        self._set_missing_data_types(mem_config)
        for port_config in mem_config.port_configs:
            port_config.data_type = Unsigned(port_config.data_type.get_num_bits()) if port_config.data_type is not None else None
        real_mem = _Memory(mem_config)
        # Hook up all of our ports to the internal one
        def needs_word(data_type: NetType) -> bool:
            # Only these are different from an Unsigned with the same number of bits
            if not is_number(data_type) or data_type is Unsigned(data_type.get_num_bits()):
                return False
            return data_type.signed or not is_enum(data_type)

        for port_name, port in self.get_inputs().items():
            if port_name.endswith("data_in"):
                if needs_word(port.get_net_type()):
                    port = _Word(port.get_net_type())(value=port)
                port = explicit_adapt(port, Unsigned(length=port.get_num_bits()))
            mem_port = getattr(real_mem, port_name)
            mem_port <<= port
            #setattr(real_mem, port_name, port)
        for port_name, port in self.get_outputs().items():
            if port_name.endswith("data_out") and needs_word(port.get_net_type()):
                port <<= explicit_adapt(getattr(real_mem, port_name), _Word(port.get_net_type())).value
            elif port_name.endswith("data_out"):
                port <<= explicit_adapt(getattr(real_mem, port_name), port.get_net_type())
            else:
                port <<= getattr(real_mem, port_name)
        # clean up namespace
        del port
        del mem_port

class SimpleDualPortMemory(Memory):
    """
    A memory with one port for writes and another one for reads:

        self.ram = SimpleDualPortMemory()
        self.ram.write(self.write_addr, self.data_in, self.write_en)
        self.data_out <<= self.ram.read(self.read_addr)

    If there's no 'addr_type' or 'data_type', these are the types of the nets that are passed to 'write' and 'read'. The data that's read has
    the type of the data that's written.

    The signals of the ports have the prefixes 'write' and 'read', so the clocks for example are 'write_clk' and 'read_clk'.
    """
    def construct(
        self,
        addr_type: Optional[NetType] = None,
        data_type: Optional[NetType] = None,
        registered_input: bool = True,
        registered_output: bool = False,
        init_content: Optional[Union[str, bytes, Sequence[int], Callable]] = None
    ):
        super().construct(MemoryConfig(
            (
                MemoryPortConfig(addr_type, data_type, prefix="write"), # The other settings don't make a difference for writes
                MemoryPortConfig(addr_type, data_type, registered_input, registered_output, prefix="read")
            ),
            init_content
        ))

    def _connect(self, prefix: str, **signals: Any) -> None:
        if getattr(self, f"{prefix}_addr").has_source():
            raise SyntaxErrorException(f"{self} has a single port for each direction, so '{prefix}' can only be used once")
        for name, value in signals.items():
            if value is not None:
                signal = getattr(self, f"{prefix}_{name}")
                signal <<= value

    def write(self, addr: Junction, data: Junction, write_en: Optional[Junction] = None, *, clk: Optional[Junction] = None, clk_en: Optional[Junction] = None) -> None:
        """
        Connects the port for writes. Without 'write_en', there's a write in every clock cycle.
        """
        self._connect("write", addr=addr, data_in=data, write_en=write_en, clk=clk, clk_en=clk_en)

    def read(self, addr: Junction, *, clk: Optional[Junction] = None, clk_en: Optional[Junction] = None) -> Junction:
        """
        Connects the port for reads, and returns the data.
        """
        self._connect("read", addr=addr, clk=clk, clk_en=clk_en)
        return self.read_data_out

    def _set_missing_data_types(self, config: MemoryConfig) -> None:
        data_in = self.get_ports().get("write_data_in")
        data_out = self.get_ports().get("read_data_out")
        read_config = config.port_configs[1]
        if read_config.data_type is None and data_in is not None and data_out is not None:
            read_config.data_type = data_in.get_net_type()
            data_out.set_net_type(read_config.data_type)
        super()._set_missing_data_types(config)

"""

Altera describes the inter-port read-write behavior the best: https://www.intel.com/programmable/technical-pdfs/654378.pdf, page 42.
They claim that you either get the old data (and in that case you *must* use the same clock on both ports) or you don't care.
This means that new data between ports (see _BasicMemory) needs the bypass logic that Quartus adds around the memory.
With ADD_PASS_THROUGH_LOGIC_TO_INFERRED_RAMS set to OFF, it doesn't add that, and the result is 'don't care'.

Altera/Xilinx read-old-data inference:

    always @ (posedge clk) begin
        if (we)
            mem[write_address] <= d;
        q <= mem[read_address];
    end

Altera read-new-data inference:

    always @ (posedge clk) begin
        if (we)
            mem[write_address] = d;
        q = mem[read_address]; // q does get d in this clock cycle if we is high
    end

Xilinx read-new-data inference:
    always @(posedge clk) begin
        if (we) begin
            RAM[addr] <= di;
            dout <= di;
        end else
            dout <= RAM[addr];
        end
    end
    ------------------
    always @(posedge clkB) begin
        if (weB)
            RAM[addrB] = diB;
        readB = RAM[addrB] ;
    end

    always @(posedge clkA) begin : portA
        if (weA)
            RAM[addrA] = diA;
        readA = RAM[addrA];
    end

    assign doA = readA;
    assign doB = readB;

NOTE: difference is only in <= v.s. = operators.

Altera doesn't suggest this:

    reg [7:0] mem [127:0];
    reg [6:0] read_address_reg;

    always @ (posedge clk) begin
        if (we)
            mem[write_address] <= d;
        read_address_reg <= read_address;
    end
    assign q = mem[read_address_reg];

Says, this is not clear if data is old or new. Just for fun, this *is* what I generate. Synplify pro apparently likes this style for dual-port memories.

Synplify pro write-first example:

always @(posedge clk) begin
    if (en) begin
        if (we) begin
            RAM[addr] <= di;
            dou <= di;
        end else
            dou <= RAM[addr];
        end
    end

always @(posedge clk)
    if (en & we) RAM[addr] <= di;

Synplify pro read-first example:

always@(posedge clk)
    if(rst == 1)
        data_out <= 0;
    else begin
        if(en) begin
            data_out <= mem[addr];
        end
    end

always @(posedge clk)
    if (en & we) mem[addr] <= data_in;

================================================
Microchip (Lattice) has a relatively decent in-depth paper on memory timings:

https://ww1.microchip.com/downloads/aemDocuments/documents/FPGA/ProductDocuments/ProductBrief/AC374_Read-Write+Operations+in+Dual-Port+SRAM+for+Flash-Based+cSoCs+and+FPGAs.pdf

Here they say that reads happen on the rising edge of the clock and writes on the falling edge.
They also say though that the write-enable signals are asserted while clock is high, so it's possible that they refer to the latching
edge as opposed to the capture edge. This is in contrast though with their claim that the flow-through data doesn't change when the other
port writes. They are very clear though: even flow-through data is edge-captured.

So, what they seem to be saying is:
- If a port writes, the data on its read port will be the data written.



Xilinx has another decent description: https://docs.xilinx.com/r/en-US/am007-versal-memory/Read-Operation?tocId=E7AyV9qShOdfqivIFnq8hQ

Here they say that without pipeline registers:
- Read address is registered on the read port and data is loaded into the output latch
- Write address is registered and data is written to memory. Read data is 'holding' the previous value???

There's also a diagram about the pipeline registers a little further down. They claim, they can selectively register:
- ADDR, EN, BWE, RDb_WR on the input
- DIN on the input
- DOUT *twice* potentially on the output

There's a diagram showing that even with all pipeline registers off, the output is still one cycle delayed (that is, registered) inside
the array. This is for UltraRAMs BTW...

It also shows that cell content changes on the rising edge of clock (same with DOUT).

For BRAMs, they have some waveforms here: https://docs.xilinx.com/r/en-US/am007-versal-memory/WRITE_FIRST-or-Transparent-Mode

This shows the output *NOT* registered.

This link shows: https://docs.xilinx.com/r/en-US/am007-versal-memory/Address-Collision something interesting:
In case of a write-first write on port A, a simultaneous read on port B results in X-es. In other words the only way to guarantee
ordering between ports is if:
- Write port is read-first mode.
- Read port is in whatever mode.

They show the following block-diagram:
https://docs.xilinx.com/r/en-US/am007-versal-memory/Optional-Output-Registers?tocId=2emHhSSsphiR8E~JhZJhcg

According to that, they truly can generate either sequence of read-after-write or write-after-read strobes.
They always have input registers and have an optional output register.

For Altera, apparently memories differ. The underlying block sometimes uses different edges for reads and writes (MLAB, M512, M4k),
some sometimes the same edge (M9k and above, also MLABs for V-series). Even when different edges are used, write data is latched
on the rising edge, but written on the falling one. In their table, they also claim that the only way cross-port read-write collisions
result in reliable output is if old data output is requested.

For me, old data output means registered input...
In those cases, cross input reads indeed give old data back, so that's good.
In fact, the only case when I violate expectations is when both ports are in new data mode.

So, my model actually matches at least Xilinx and Altera expectations. It's unclear what Microchip is doing...

"""