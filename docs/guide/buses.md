# Bus interfaces

[Streams](streams.md) are for data that goes from one module to the next. A bus is for something else: it has one side that gives the orders, normally a processor, and every access has an address. The most common reason to have one in your design is that software wants to change your settings, and to know what's going on.

Silicon has support for one bus at the moment, which is APB. This chapter shows how to put your registers on it.

# APB

APB is the *Advanced Peripheral Bus*. It's the simplest member of Arm's AMBA family, and it's made for exactly this purpose: registers that don't have to be fast. If your system uses a faster bus, such as AXI, there's usually a bridge to APB.

`ApbIf` gives you the [interface](composites.md#interfaces) for the types of the data and the address:

```python
Apb = si.ApbIf(si.Unsigned(8), si.Unsigned(5))
```

These are its members:

| | Driven by | |
|---|---|---|
| `psel` | the processor | There's an access to this block |
| `penable` | the processor | This is the second cycle of the access, or a later one |
| `pwrite` | the processor | 1 for a write, 0 for a read |
| `paddr` | the processor | The address |
| `pwdata` | the processor | The data of a write |
| `prdata` | your design | The data of a read |
| `pready` | your design | The access is done |

An access takes at least two cycles. In the first one, `psel` is 1 and `penable` is 0. In the second one, both of them are 1. If `pready` is 1 as well, that's the end of it. Otherwise, the second cycle is repeated until it is.

# A register map

You could decode all of this by hand, but you don't have to. This module controls a fan. The software can turn it on, set its speed and read a temperature:

```python
class Fan(si.Module):
    clk = si.ClkPort()
    rst = si.RstPort()
    apb = si.Input(Apb)
    temperature = si.Input(si.Unsigned(8))
    enable = si.Output(si.logic)
    speed = si.Output(si.Unsigned(3))

    def body(self):
        enable = si.Wire(si.logic)
        speed = si.Wire(si.Unsigned(3))
        si.create_apb_reg_map({
            0: si.RegMapEntry("control", (
                si.RegField(enable, start_bit=7),
                si.RegField(speed)
            )),
            1: si.RegMapEntry("status", si.RegField(self.temperature, access="R"))
        }, self.apb)
        self.enable <<= enable
        self.speed <<= speed
```

`create_apb_reg_map` is a function that creates all the logic, including the registers themselves. The first argument is a dictionary with the address and the content of each register.

A register has a name and one or more *fields*. The field with the highest bits comes first, as in `concat`. A field starts right after the one below it, unless you give it a `start_bit`. So `speed` is in bits 2 to 0, and `enable` in bit 7. The bits that nobody uses are 0.

Each field is connected to a wire, and `access` decides what happens with it:

| `access` | |
|---|---|
| `"RW"` | The software can read and write it. Silicon creates the register, and the wire is its output. This is the default |
| `"R"` | The software can only read it. Your design drives the wire |
| `"W"` | The software can only write it. In a read, its bits are 0 |
| `"RW1C"` | For [flags](#interrupt-flags) |

If a write and a read at the same address should be two different things, use `read_wire` and `write_wire` instead: `si.RegField(read_wire=self.state, write_wire=command)`.

## Trying it out

For a test-bench, we need something that behaves like the processor. We'll test a few modules in this chapter, so let's put it into a class that all the test-benches can use:

```python
class ApbTest:
    def clock_cycle(self):
        yield 5
        self.clk <<= 1
        yield 5
        self.clk <<= 0

    def reset(self):
        self.clk <<= 0
        self.rst <<= 1
        self.apb.psel <<= 0
        self.apb.penable <<= 0
        yield from self.clock_cycle()
        self.rst <<= 0

    def access(self, address, write_data=None):
        self.apb.psel <<= 1
        self.apb.penable <<= 0
        self.apb.paddr <<= address
        self.apb.pwrite <<= write_data is not None
        self.apb.pwdata <<= write_data
        yield from self.clock_cycle()
        self.apb.penable <<= 1
        yield 1
        while not self.apb.pready:
            yield from self.clock_cycle()
        read_data = self.apb.prdata.sim_value
        yield from self.clock_cycle()
        self.apb.psel <<= 0
        self.apb.penable <<= 0
        return read_data
```

These methods have a `yield` in them, so you have to call them with `yield from`. There's more about that in the chapter about [simulation](simulation.md#clocks). You can see the two cycles of an access here, and that nothing but `psel` and `penable` has to have a value in between.

A test-bench inherits from both the design and this class:

```python
class FanTest(Fan, ApbTest):
    def simulate(self):
        self.temperature <<= 42
        yield from self.reset()
        yield from self.access(0, 0x85)
        print(f"enable: {self.enable}, speed: {self.speed}")
        control = yield from self.access(0)
        status = yield from self.access(1)
        print(f"control: 0x{control:02x}, status: {status}")

si.Build.simulation(FanTest, False)
```

```text
enable: 1, speed: 5
control: 0x85, status: 42
```

## Good to know

- **An address is whatever is on `paddr`.** Processors normally count bytes. So if your registers have 32 bits, their addresses are 0, 4, 8 and so on.
- **The register map only looks at as many bits as it needs.** For the fan, that's a single one. Register 0 is at address 0, but at 2 and 4 as well. This keeps the hardware small, and it's normally not a problem, because the software has no business there.
- **There are no wait states.** `pready` is always 1, so every access takes two cycles.
- **If there's nothing to read at an address, the result of a read is undefined.** In simulation, it's unknown. That's the case if there's no register, or if all of its fields are write-only.

# Interrupt flags

An interrupt flag has two masters. The hardware sets it when something happens, and the software clears it once it has taken care of that. It could be a normal register that the software sets to 0. But what if a second flag in the same register gets set just before that write? It would be lost.

That's why such flags are normally cleared by writing a 1 to them, while a 0 does nothing. This way, the software only clears the flags that it has seen. It's called *write 1 to clear*, or `"RW1C"`:

```python
class Flags(si.Module):
    clk = si.ClkPort()
    rst = si.RstPort()
    apb = si.Input(Apb)
    overheated = si.Input(si.logic)
    stalled = si.Input(si.logic)
    interrupt = si.Output(si.logic)

    def body(self):
        flags = si.Wire(si.Unsigned(2))
        si.create_apb_reg_map({
            0: si.RegMapEntry("flags", si.RegField(
                flags,
                access="RW1C",
                set_wire=si.concat(self.overheated, self.stalled)
            ))
        }, self.apb)
        self.interrupt <<= flags != 0
```

`set_wire` has a bit for every flag. Whenever one of these is 1, the flag is set, and it stays that way until the software clears it. If both happen at the same time, the flag stays set, so nothing gets lost.

```python
class FlagsTest(Flags, ApbTest):
    def simulate(self):
        self.overheated <<= 0
        self.stalled <<= 0
        yield from self.reset()

        self.overheated <<= 1
        self.stalled <<= 1
        yield from self.clock_cycle()
        self.overheated <<= 0
        self.stalled <<= 0

        for written in (1, 2):
            flags = yield from self.access(0)
            print(f"flags: {flags:02b}, interrupt: {self.interrupt}")
            yield from self.access(0, written)
        print(f"interrupt: {self.interrupt}")

si.Build.simulation(FlagsTest, False)
```

```text
flags: 11, interrupt: 1
flags: 10, interrupt: 1
interrupt: 0
```

# When something has to happen

Sometimes it's not enough to store a value: the access itself should trigger something. For this, a register can have a `read_pulse` and a `write_pulse`. These are wires that are 1 for one clock cycle, at the end of every read or write.

With these two, you can connect a stream to a bus. Here, every read takes an item out of a FIFO:

```python
class Samples(si.ReadyValid):
    data = si.Unsigned(8)

class Receiver(si.Module):
    clk = si.ClkPort()
    rst = si.RstPort()
    apb = si.Input(Apb)
    samples = si.Input(Samples)

    def body(self):
        received = si.Wire(Samples)
        received <<= si.Fifo(4)(self.samples)
        si.create_apb_reg_map({
            0: si.RegMapEntry("status", si.RegField(received.valid, access="R")),
            1: si.RegMapEntry(
                "data",
                si.RegField(received.data, access="R"),
                read_pulse=received.ready
            )
        }, self.apb)
```

The software looks at the status first. If that's 1, it can read the data:

```python
class ReceiverTest(Receiver, ApbTest):
    def simulate(self):
        self.samples.valid <<= 0
        yield from self.reset()
        for sample in (10, 20):
            self.samples.valid <<= 1
            self.samples.data <<= sample
            yield from self.clock_cycle()
        self.samples.valid <<= 0
        yield from self.clock_cycle()

        while (yield from self.access(0)):
            sample = yield from self.access(1)
            print(f"received: {sample}")

si.Build.simulation(ReceiverTest, False)
```

```text
received: 10
received: 20
```

Be careful with registers like this one. A debugger that shows you the content of all the registers reads them as well, and takes your data away.

# Several blocks on a bus

A bus normally has more than one block on it. Each of them drives `prdata` and `pready`, and a net can only have a [single driver](nets.md#one-driver-no-more-no-less). So you can't simply connect all of them to the same bus. Somebody has to look at the address, and decide who's meant. That's the job of `ApbDecoder`.

This module has two of our fans. Each of them gets 8 addresses:

```python
class TwoFans(si.Module):
    clk = si.ClkPort()
    rst = si.RstPort()
    apb = si.Input(Apb)
    temperatures = si.Input(si.Array(si.Unsigned(8), 2))
    enables = si.Output(si.Unsigned(2))
    bus_error = si.Output(si.logic)

    def body(self):
        self.decoder = si.ApbDecoder()
        self.decoder.input_port <<= self.apb
        self.bus_error <<= self.decoder.decode_error

        self.left = Fan()
        self.left.apb <<= self.decoder.add_block("left", base=0x00, size=0x08)
        self.left.temperature <<= self.temperatures[0]
        self.enables[0] <<= self.left.enable

        self.right = Fan()
        self.right.apb <<= self.decoder.add_block("right", base=0x10, size=0x08)
        self.right.temperature <<= self.temperatures[1]
        self.enables[1] <<= self.right.enable
```

`add_block` creates a port for a block, and returns it. The block gets all the addresses from `base` to `base + size - 1`. The size has to be a power of two, and the base a multiple of it. This way, the decoder only has to compare a few bits. If two blocks overlap, it's an error.

```python
class TwoFansTest(TwoFans, ApbTest):
    def simulate(self):
        self.temperatures <<= (40, 60)
        yield from self.reset()
        yield from self.access(0x10, 0x80)
        print(f"enables: {self.enables:02b}")
        for address in (0x01, 0x11, 0x1f):
            temperature = yield from self.access(address)
            print(f"0x{address:02x}: {temperature}")

si.Build.simulation(TwoFansTest, False)
```

```text
enables: 10
0x01: 40
0x11: 60
0x1f: 0
```

There's nothing at the last address. The decoder takes care of these accesses too. Otherwise, the processor could wait forever for a `pready` that never comes. Writes are ignored, and reads return 0.

An access like this is usually a bug in the software, so you might want to know about it. That's what `decode_error` is for. It's 1 for one clock cycle, at the end of every access that doesn't belong to any of the blocks. You can use it to raise an exception in the processor, or to set an [interrupt flag](#interrupt-flags).

The decoder can only tell if an address belongs to a *block*. What happens if there's no register at that address inside of the block is up to the block.

## Blocks with shorter addresses

All the blocks get the whole address, including the bits that select them. That works, because a register map ignores the upper bits. But the types of the two buses have to be the same, so a block for a bus with 5 address bits doesn't fit on one with 32.

If you want to use the same block in several designs, only give it as many address bits as it needs, and tell the decoder about the type of its bus:

```python
SmallApb = si.ApbIf(si.Unsigned(8), si.Unsigned(1))

class SmallBlock(si.Module):
    clk = si.ClkPort()
    rst = si.RstPort()
    apb = si.Input(SmallApb)
    lamp = si.Output(si.Unsigned(8))

    def body(self):
        lamp = si.Wire(si.Unsigned(8))
        si.create_apb_reg_map({0: si.RegMapEntry("lamp", lamp)}, self.apb)
        self.lamp <<= lamp

class Lamp(si.Module):
    clk = si.ClkPort()
    rst = si.RstPort()
    apb = si.Input(Apb)
    lamp = si.Output(si.Unsigned(8))

    def body(self):
        self.decoder = si.ApbDecoder()
        self.decoder.input_port <<= self.apb
        self.lamp_block = SmallBlock()
        self.lamp_block.apb <<= self.decoder.add_block("small_bus", base=0x08, size=2, bus_type=SmallApb)
        self.lamp <<= self.lamp_block.lamp
```

The block gets the lower bits of the address in this case.

## Without a decoder

Sometimes the decoder is already there, for instance in a part of the system that you can't change, and it sends the same `psel` to several blocks. For this case, `create_apb_reg_map` can look at the upper bits of the address by itself. `create_apb_reg_map(registers, bus, base=0x10)` ignores all the writes that don't belong to it, and there are no pulses either. Somebody still has to select the right `prdata` though. The lowest bits of the `base` must be 0: as many of them as the map needs for its registers.

# A single register

`ApbReg` is an alternative for a single register. It's a module, and you add the fields to it one by one:

```python
class FanSpeed(si.Module):
    clk = si.ClkPort()
    rst = si.RstPort()
    apb = si.Input(Apb)
    is_running = si.Input(si.logic)
    speed = si.Output(si.Unsigned(3))

    def body(self):
        self.control = si.ApbReg(address=3)
        self.control.apb_bus <<= self.apb
        self.control.add_field("speed", 2, 0, si.ApbReg.Kind.ctrl)
        self.control.add_field("running", 7, 7, si.ApbReg.Kind.stat)
        self.speed <<= self.control.speed_ctrl
        self.control.running_stat <<= self.is_running
```

The two numbers are the highest and the lowest bit of the field. The kind is one of these:

- `ctrl`: the software writes it, and it gets an output that ends in `_ctrl`.
- `stat`: your design provides the value, through an input that ends in `_stat`.
- `both`: it has both of them. The software writes one, and reads the other.

It also has two outputs, `read_strobe` and `write_strobe`. These are the same as the two pulses of a register map.

The `address` is only for writes and for the strobes. `prdata` always has the value of the register, no matter what the address is. So if there's more than one register, use `create_apb_reg_map`.

# Summary

1. `si.ApbIf(data_type, addr_type)` is the interface for an APB bus.
2. `create_apb_reg_map` creates the registers and their decoder from a dictionary. The fields of a register are listed from the highest to the lowest bits.
3. Use `"RW1C"` for flags that the hardware sets and the software clears.
4. `read_pulse` and `write_pulse` tell you about an access, for instance to take an item from a FIFO.
5. If there are several blocks on a bus, use an `ApbDecoder`. It also answers if nobody else does, and tells you about it with `decode_error`.
