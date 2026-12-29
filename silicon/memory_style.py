from enum import Enum

class MemoryStyle(Enum):
    """
    The kinds of memories in an FPGA (see 'Module.mark_memory_style')
    """
    auto = 0        # The tool decides
    block = 1       # Dedicated memory blocks
    distributed = 2 # Memory in the logic cells: LUT RAM, MLAB or SSRAM
    registers = 3   # Registers. For ROMs, it's logic
