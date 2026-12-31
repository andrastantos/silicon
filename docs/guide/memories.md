# Memories

A register is great for a few bits. If you need a few thousand of them, it's not: every bit would be a flip-flop, with a huge multiplexer behind them to find the right one. FPGAs have dedicated memory blocks for this, and ASIC tools have memory compilers.

In Verilog, there's no memory as such. You describe an array with a clocked process around it in just the right way, and hope that the synthesis tool recognizes the pattern. In Silicon, memories are modules like any other, and it's Silicon's job to generate the pattern.

# A simple RAM

```python
class Scratchpad(si.Module):
    clk = si.ClkPort()
    addr = si.Input(si.Unsigned(8))
    data_in = si.Input(si.Unsigned(16))
    write_en = si.Input(si.logic)
    data_out = si.Output(si.Unsigned(16))

    def body(self):
        self.ram = si.Memory(si.MemoryConfig([si.MemoryPortConfig()]))
        self.ram.addr <<= self.addr
        self.ram.data_in <<= self.data_in
        self.ram.write_en <<= self.write_en
        self.data_out <<= self.ram.data_out
```

```verilog
	logic [15:0] mem [0:255];
	logic [7:0] addr_reg;
	always @(posedge clk) begin
		if (write_en) begin
			mem[addr] <= data_in;
		end
		addr_reg <= addr;
	end
	assign data_out = mem[addr_reg];
```

`Memory` is a [generic module](generics.md), and its parameter is a `MemoryConfig`. `MemoryConfig` in turn has a list of configurations for each port. We only have a single port here, and we're happy with the default settings, so there's not much in it.

You might wonder where the size of the memory is. There isn't one: the address has 8 bits, so there are 256 words, and they are 16 bits wide, because `data_in` is. The number of words doesn't have to be a power of two: if your address is a `Number` between 0 and 9, there are exactly 10 of them. Memory blocks only come in certain sizes, so the synthesis tool might round that up again, but that's its business.

The first word is always at address 0. There's nothing below that, so it's an error if the type of your address allows negative values, as `Signed(8)` does.

A word about words, before we go on. In the world of memories, a *port* is a whole group of nets: everything you need to access one address at a time. That's not the same as the ports of a module, which are its individual inputs and outputs. In this chapter, a port is always the port of a memory. We'll call the nets that belong to it its *signals*.

All the signals of a port are optional, except for the address:

| Signal     |                                                                                  |
|------------|----------------------------------------------------------------------------------|
| `addr`     | The address, for both reads and writes                                           |
| `data_in`  | The data to write. Without it, the port can only read                            |
| `write_en` | Writes only happen if it's 1. If you don't connect it, there's a write in every clock cycle by default  |
| `data_out` | The data that's read. Without it, the port can only write                        |
| `clk_en`   | If it's 0, the port ignores the clock: it doesn't write and its registers don't change. If you don't connect it, the memory is enabled all the time. |
| `clk`      | The clock. It's connected automatically, just like the one of a `Reg`            |

There's no reset. A memory can't clear all of its words at once, so until you write something to an address, its content is unknown.

# When does the data arrive?

Memory blocks have registers, and it's up to you where you want them. There are two settings for this in the `MemoryPortConfig`: `registered_input` is for the address of a read, and `registered_output` is for the data that comes back. This one has both:

```python
class SlowScratchpad(si.Module):
    clk = si.ClkPort()
    addr = si.Input(si.Unsigned(8))
    data_in = si.Input(si.Unsigned(16))
    write_en = si.Input(si.logic)
    data_out = si.Output(si.Unsigned(16))

    def body(self):
        port = si.MemoryPortConfig(registered_input=True, registered_output=True)
        self.ram = si.Memory(si.MemoryConfig([port]))
        self.ram.addr <<= self.addr
        self.ram.data_in <<= self.data_in
        self.ram.write_en <<= self.write_en
        self.data_out <<= self.ram.data_out
```

These settings decide how many clock cycles a read takes. They also decide what you get if you read an address at the same time as it's written:

| `registered_input` | `registered_output` | A read takes  | Read during a write            |
|--------------------|---------------------|---------------|--------------------------------|
| `True` (default)   | `False` (default)   | 1 clock cycle | The new data                   |
| `False`            | `True`              | 1 clock cycle | The old data                   |
| `True`             | `True`              | 2 clock cycles| The new data                   |
| `False`            | `False`             | No time at all| The old data until the clock edge, then the new |

Why would you want to wait for two cycles? Because it's faster! That sounds like a contradiction, but memory blocks are relatively slow. With a register on both sides, nothing else has to happen in the same clock cycle, so your clock can run at a higher frequency.

The last line is the odd one out. A read like that is purely combinational, and most memory blocks can't do that. The synthesis tool has to build the memory from logic cells instead, or even from flip-flops. That's fine for something small, such as the registers of a CPU, but not for a large memory.

Writes are simpler. The address, the data and the write enable are always captured at the clock edge, whatever the settings are, and the new value is in the memory right after it. There's no extra delay, not even with `registered_input`.

This also explains the last column of the table. It's all about *when* the memory is read:

- With `registered_input`, the address is captured at the same clock edge as the write. The read happens after that, when the new data is already there.
- With only `registered_output`, the read happens before the clock edge, and it's the result that's captured. The write comes too late for that.

# ROMs

If nothing is connected to `data_in`, the memory is a ROM. A ROM without any content would be rather pointless, so you have to provide one with `init_content`. It can be a simple list, with a value for each word:

```python
class SevenSegment(si.Module):
    clk = si.ClkPort()
    digit = si.Input(si.Number(min_val=0, max_val=9))
    segments = si.Output(si.Unsigned(7))

    def body(self):
        digits = [0x3f, 0x06, 0x5b, 0x4f, 0x66, 0x6d, 0x7d, 0x07, 0x7f, 0x6f]
        port = si.MemoryPortConfig(data_type=si.Unsigned(7))
        self.rom = si.Memory(si.MemoryConfig([port], init_content=digits))
        self.rom.addr <<= self.digit
        self.segments <<= self.rom.data_out
```

There's something new in the port configuration: `data_type`. For a RAM, Silicon knows the type of the data from what you write to it. Nobody writes to a ROM, so you have to say it.

There are ten digits, so the memory has ten words, and that's how many values we've put into the list. If there are fewer values than words, the rest of the memory is unknown. If there are too many, the rest of the values is ignored.

RAMs can have an `init_content` too. That works on FPGAs, but usually not on ASICs, where a RAM wakes up with random data.

## Calculated content

This is where it pays off that we're in Python. `init_content` can also be a function that calculates the content. It gets the number of bits in a word, and the number of words:

```python
import math

def sine_wave(width, depth):
    amplitude = 2 ** (width - 1) - 1
    for i in range(depth):
        yield round(amplitude * math.sin(2 * math.pi * i / depth))

class SineTable(si.Module):
    clk = si.ClkPort()
    phase = si.Input(si.Unsigned(6))
    sine = si.Output(si.Signed(8))

    def body(self):
        port = si.MemoryPortConfig(data_type=si.Signed(8))
        self.rom = si.Memory(si.MemoryConfig([port], init_content=sine_wave))
        self.rom.addr <<= self.phase
        self.sine <<= self.rom.data_out
```

```verilog
		mem[0] <= 8'h0;
		mem[1] <= 8'hc;
		mem[2] <= 8'h19;
```

No external script, no file that you forget to update when you change the number of bits. If you haven't seen `yield` before: it returns a value, but the function continues from there when the next value is needed. It would work just as well if you returned a list.

## Content from a file

If you already have the content in a file, there are two ways to use it:

- **A string is the name of a text file** with hexadecimal numbers, the kind that `$readmemh` can read. The generated code doesn't have the content in it, it only loads the file. So the file has to be there for both the simulation and your synthesis tool.
- **`bytes` are the raw bits of the memory.** That's what you want for a binary file, for example the program for your CPU: `init_content=Path("boot.bin").read_bytes()`. The first byte has the lowest bits of the first word, which is little-endian order. The content ends up in the generated code.

```python
class BootRom(si.Module):
    clk = si.ClkPort()
    addr = si.Input(si.Unsigned(10))
    instruction = si.Output(si.Unsigned(32))

    def body(self):
        port = si.MemoryPortConfig(data_type=si.Unsigned(32))
        self.rom = si.Memory(si.MemoryConfig([port], init_content="boot.mem"))
        self.rom.addr <<= self.addr
        self.instruction <<= self.rom.data_out
```

```verilog
	initial begin
		$readmemh("boot.mem", mem);
	end
```

> Side-bar: Did you notice the difference between a list and `bytes`? In a list, each value is a word, no matter how wide that is. `bytes` are cut into words: with 32-bit words, it takes four of them for each one.

# Two ports

Many memories have two ports, so that you can access two different addresses in the same clock cycle. Most of the time, one of them writes and the other one reads. This is so common that it has a module of its own:

```python
class LineBuffer(si.Module):
    clk = si.ClkPort()
    write_addr = si.Input(si.Unsigned(10))
    write_data = si.Input(si.Unsigned(8))
    write_en = si.Input(si.logic)
    read_addr = si.Input(si.Unsigned(10))
    read_data = si.Output(si.Unsigned(8))

    def body(self):
        self.ram = si.SimpleDualPortMemory()
        self.ram.write(self.write_addr, self.write_data, self.write_en)
        self.read_data <<= self.ram.read(self.read_addr)
```

There's no configuration at all here. You read what you've written, so Silicon knows the type of the data for both ports. If you want something else than the default settings, `registered_input`, `registered_output` and `init_content` are parameters of `SimpleDualPortMemory`. The first two only make a difference for reads, as we've seen.

`write` and `read` connect one port each, so you can only call each of them once. If the two sides have different clocks, tell them: `self.ram.read(self.read_addr, clk=self.display_clk)`. There's a `clk_en` as well.

> Side-bar: If the words are `Struct`s, you can't write `self.ram.read(self.read_addr).r`. The type of the result isn't known at that point. See the [gotchas](gotchas.md) for the reason and for what you can do about it.

## Two ports that do everything

If both ports need to write, or both need to read, it's back to `Memory`. All you have to do is to add another `MemoryPortConfig` to the list:

```python
class SharedRam(si.Module):
    clk = si.ClkPort()
    cpu_addr = si.Input(si.Unsigned(10))
    cpu_data_in = si.Input(si.Unsigned(32))
    cpu_write_en = si.Input(si.logic)
    cpu_data_out = si.Output(si.Unsigned(32))
    dma_addr = si.Input(si.Unsigned(10))
    dma_data_in = si.Input(si.Unsigned(32))
    dma_write_en = si.Input(si.logic)
    dma_data_out = si.Output(si.Unsigned(32))

    def body(self):
        self.ram = si.Memory(si.MemoryConfig([
            si.MemoryPortConfig(prefix="cpu"),
            si.MemoryPortConfig(prefix="dma"),
        ]))
        self.ram.cpu_addr <<= self.cpu_addr
        self.ram.cpu_data_in <<= self.cpu_data_in
        self.ram.cpu_write_en <<= self.cpu_write_en
        self.cpu_data_out <<= self.ram.cpu_data_out
        self.ram.dma_addr <<= self.dma_addr
        self.ram.dma_data_in <<= self.dma_data_in
        self.ram.dma_write_en <<= self.dma_write_en
        self.dma_data_out <<= self.ram.dma_data_out
```

Now that there are two of everything, the names need a prefix. If you don't choose one, it's `port1` and `port2`. If one of the ports only reads, it needs a `data_type`, just like a ROM.

Two ports are the limit: memory blocks with more ports don't really exist. If you need more, for example for the registers of a CPU, you can use several memories with the same content: all of them get the same writes, but each one has a read port of its own.

The two ports can even have different clocks. Without any connection, both `cpu_clk` and `dma_clk` use `clk`, but you can connect them to anything you like.

## Both ports at the same address

What happens if one port reads an address at the same time as the other one writes it? In Silicon, it's the same as for a single port: the settings of the port *that reads* decide if you get the old or the new data.

In a real FPGA, it's not that simple. A lot of memory blocks can't return the new data on the other port. The synthesis tool then adds logic around the memory to make it work, which makes it larger and slower. Some tools can be told not to do that, and then you get garbage. So if you can, design your circuit in a way that it doesn't matter. If you can't, and both ports have the same clock, `registered_input=False` and `registered_output=True` are the better choice for the port that reads, since most memory blocks can return the old data.

And if both ports write to the same address at the same time? Don't do that. There's no right answer.

## Ports with different widths

The ports don't need to have the same width. This memory is written 32 bits at a time, but it's read byte by byte:

```python
class WordsToBytes(si.Module):
    clk = si.ClkPort()
    word_addr = si.Input(si.Unsigned(8))
    word = si.Input(si.Unsigned(32))
    write_en = si.Input(si.logic)
    byte_addr = si.Input(si.Unsigned(10))
    byte_out = si.Output(si.Unsigned(8))

    def body(self):
        self.ram = si.Memory(si.MemoryConfig([
            si.MemoryPortConfig(prefix="word"),
            si.MemoryPortConfig(prefix="byte", data_type=si.Unsigned(8)),
        ]))
        self.ram.word_addr <<= self.word_addr
        self.ram.word_data_in <<= self.word
        self.ram.word_write_en <<= self.write_en
        self.ram.byte_addr <<= self.byte_addr
        self.byte_out <<= self.ram.byte_data_out
```

The byte at address 0 has the lowest bits of the first word. The ratio of the widths has to be a power of two, and the addresses should match: with four bytes in a word, `byte_addr` needs two more bits than `word_addr`.

# Writing single bytes

A CPU wants to write single bytes of a word, so memories for them often have a write enable for each byte. Silicon's `Memory` doesn't support that yet. But you can use a separate memory for each byte, and a `for` loop makes that quite painless:

```python
class ByteRam(si.Module):
    clk = si.ClkPort()
    addr = si.Input(si.Unsigned(8))
    data_in = si.Input(si.Unsigned(32))
    byte_en = si.Input(si.Unsigned(4))
    data_out = si.Output(si.Unsigned(32))

    def body(self):
        data_bytes = []
        for i in range(4):
            ram = si.Memory(si.MemoryConfig([si.MemoryPortConfig()]))
            ram.addr <<= self.addr
            ram.data_in <<= self.data_in[8*i+7:8*i]
            ram.write_en <<= self.byte_en[i]
            data_bytes.append(ram.data_out)
        self.data_out <<= si.concat(*reversed(data_bytes))
```

The `reversed` is there because the first argument of `concat` has the highest bits, but the first element of our list is the lowest byte.

# Memories of Structs

The words of a memory can have any type, not only numbers. If you connect a [`Struct`](composites.md) to `data_in`, you get the same `Struct` back from `data_out`:

```python
class Pixel(si.Struct):
    r = si.Unsigned(5)
    g = si.Unsigned(6)
    b = si.Unsigned(5)

class FrameBuffer(si.Module):
    clk = si.ClkPort()
    addr = si.Input(si.Unsigned(12))
    pixel_in = si.Input(Pixel)
    write_en = si.Input(si.logic)
    pixel_out = si.Output(Pixel)

    def body(self):
        self.ram = si.Memory(si.MemoryConfig([si.MemoryPortConfig()]))
        self.ram.addr <<= self.addr
        self.ram.data_in <<= self.pixel_in
        self.ram.write_en <<= self.write_en
        self.pixel_out <<= self.ram.data_out
```

The memory itself only knows about bits. For the `init_content`, you have to put the members together yourself: the first one has the lowest bits, as explained in the [gotchas](gotchas.md).

# Choosing the kind of memory

FPGAs have more than one kind of memory. The synthesis tool usually makes a good choice, but if you know better, you can tell it with `mark_memory_style`:

```python
class SmallTable(si.Module):
    clk = si.ClkPort()
    addr = si.Input(si.Unsigned(5))
    data_in = si.Input(si.Unsigned(8))
    write_en = si.Input(si.logic)
    data_out = si.Output(si.Unsigned(8))

    def body(self):
        self.ram = si.Memory(si.MemoryConfig([si.MemoryPortConfig()]))
        self.ram.mark_memory_style(si.MemoryStyle.distributed)
        self.ram.addr <<= self.addr
        self.ram.data_in <<= self.data_in
        self.ram.write_en <<= self.write_en
        self.data_out <<= self.ram.data_out
```

These are the choices:

- `MemoryStyle.block`: the dedicated memory blocks. At least one of the two registers is needed for this.
- `MemoryStyle.distributed`: small memories in the logic cells. Depending on the vendor, they are called LUT RAM, distributed RAM or MLAB.
- `MemoryStyle.registers`: flip-flops.
- `MemoryStyle.auto`: let the tool decide.

Every tool has its own attribute for this, so Silicon has to know which one you're using. We'll get to that when we talk about generating RTL.

# Summary

1. `si.Memory` has a `MemoryConfig`, with a `MemoryPortConfig` for each port. There can be one or two of them. If one port writes and the other one reads, `si.SimpleDualPortMemory` is easier.
2. The size comes from the types of the address and the data. It doesn't have to be a power of two. A port that only reads needs a `data_type`.
3. `registered_input` and `registered_output` decide how long a read takes, and if it returns the old or the new data during a write. The default is one clock cycle and the new data.
4. A memory without a `data_in` is a ROM. Its content can be a list, a function, `bytes`, or the name of a file.
5. Nothing resets a memory. Its content is unknown until you write to it, unless it has an `init_content`.
