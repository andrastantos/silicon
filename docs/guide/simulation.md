# Simulation and test-benches

Almost every chapter so far had a small test-bench in it: a class with a `simulate` method that set a few inputs, and printed what came out. This chapter is about writing real ones: how time works, how to generate a clock, how to get Python to decide if the results are correct, and what to do if they aren't.

The best thing about these test-benches is that they are written in Python. Everything you know about writing software is available: lists, dictionaries, files, random numbers and all the libraries you can think of. If you're designing a filter, NumPy can tell you what the output should be.

# How time passes

This is the module that we're going to test in most of this chapter. It remembers the largest sample since the last `clear`:

```python
class Peak(si.Module):
    clk = si.ClkPort()
    rst = si.RstPort()
    sample = si.Input(si.Unsigned(8))
    clear = si.Input(si.logic)
    peak = si.Output(si.Unsigned(8))

    def body(self):
        restart = self.clear | (self.sample > self.peak)
        self.peak <<= si.Reg(si.Select(restart, self.peak, self.sample))
```

A `simulate` method is a Python *generator*, which means that it has a `yield` in it. Every time it gets to one, it stops there, and the rest of the design gets its turn. What you `yield` decides when it continues:

| | Continues |
|---|---|
| `yield 10` | 10 time units later. The unit is a nanosecond, unless you change it |
| `yield self.clk` | when the value of `clk` changes |
| `yield self.a, self.b` | when any of these changes |
| `yield 0` | at the same time, but after the assignments that you've made have taken effect |

If you come from Verilog, these are `#10`, `@(clk)`, `@(a or b)` and `#0`. There's one thing to remember about all of them: **an assignment has no effect until the next `yield`**. It behaves like `<=` in Verilog. This test-bench shows what that means:

```python
class PeakTime(Peak):
    def simulate(self):
        self.sample <<= 12
        print(f"Right after the assignment: {self.sample.sim_value}")
        now = yield 10
        print(f"At {now}: {self.sample.sim_value}")

si.Build.simulation(PeakTime, False)
```

```text
Right after the assignment: None
At 10: 12
```

As you can see, `yield` also returns the current time.

A `simulate` method can come to its end, which simply means that it has nothing more to do. The simulation is over when nobody has anything more to do.

> Side-bar: If there's no `yield` in the method at all, it's a normal function for Python. It runs once at the beginning, and that's it.

# Values

You've seen `sim_value` many times by now. It's the current value of a net. What you get depends on the type of the net:

| Type | `sim_value` |
|---|---|
| Integer numbers, including `logic` | A Python `int` |
| Numbers with a fraction | An object with the exact value. `float()` converts it to a Python `float` |
| [Enums](selects.md) | An object, with the member of the enum in its `enum_value` |
| [Structs](composites.md) and arrays | An object that has the values of the members as its attributes |

If the value is unknown, it's `None`. That's similar to X in Verilog, but [not quite the same](gotchas.md#a-value-is-either-known-or-unknown-as-a-whole). Structs and arrays are the exception: there, it's the members that can be `None`.

You don't always need it, because you can use nets in expressions as well. This works in `simulate` just as in `body`, except that you get the result right away:

- `self.peak + 1` is a number, `self.peak == 12` is true or false,
- `if self.clear:` does what it says, and so does `assert self.peak == 12`,
- `f"{self.peak}"` is the value of the net as text. You can add a format, such as `f"{self.peak:02x}"` for hexadecimal numbers.

You do need `sim_value` if you want to keep a value for later. `last = self.peak` doesn't store a number. It's another name for the net, so its value goes on changing.

## Fractions

Numbers with a [fraction](numbers.md#fractions) aren't stored as a `float`, but as an integer and the number of bits after the binary point, just as in the hardware. You can compare, add, subtract and multiply them, and print them as any other number. For everything else, convert them to a `float` first:

```python
import math

class HalfVolume(si.Module):
    gain = si.Input(si.Number(length=8, signed=False, precision=4))
    half = si.Output()

    def body(self):
        self.half <<= self.gain * si.Number(length=1, signed=False, precision=1)(0.5)

class HalfVolumeTest(HalfVolume):
    def simulate(self):
        self.gain <<= 2.75
        yield 10
        assert self.half == 1.375
        print(f"{self.half}, square root: {math.sqrt(float(self.half.sim_value)):.3f}")

        self.gain <<= 2.8
        yield 10
        print(f"The gain is {self.gain}")

si.Build.simulation(HalfVolumeTest, False)
```

```text
1.375, square root: 1.173
The gain is 2.8125
```

As you can see in the last line, a value that needs more bits gets rounded to the nearest one that the net can have. The gain has four bits after the binary point, so it's always a multiple of 1/16. This also means that `self.gain == 2.8` is false, even though you've just assigned 2.8 to it. If your reference model uses `float`s, allow for a small difference: `assert abs(float(self.gain.sim_value) - 2.8) <= 1 / 32`.

`int()` works as well, but it rounds down, as the hardware does: -1.5 becomes -2. For a Python `float`, `int(-1.5)` is -1.

## Unknown values

Almost everything that you calculate from an unknown value is unknown as well, and that includes comparisons. (`&` with 0 is an exception: that's 0, no matter what the other value is.) If `peak` is unknown, `self.peak == 12` is `None`. This is what you want in an `assert`, because `None` isn't true: a value that you expect to be 12 shouldn't be unknown.

It's a bit more tricky with an `if`. This test-bench never drives the inputs, so `peak` is unknown:

```python
class PeakUnknown(Peak):
    def simulate(self):
        yield 10
        if self.peak == 12:
            print("It's 12")
        elif self.peak != 12:
            print("It's something else")
        else:
            print("Nobody knows")

si.Build.simulation(PeakUnknown, False)
```

```text
Nobody knows
```

This might be a surprise: if `peak` is `None`, shouldn't `None != 12` be true? In plain Python, it is. But `self.peak` is a net and not a `None`, so Silicon does the comparison, and it follows the rules of the hardware: nobody knows if an unknown value is different from 12, so the result is `None` again. Python then treats that as false in the `if`.

It's different if you use `sim_value`, because that *is* a plain `None`:

| If `peak` is unknown | Result |
|---|---|
| `self.peak == 12` | `None` |
| `self.peak != 12` | `None` |
| `self.peak.sim_value == 12` | `False` |
| `self.peak.sim_value != 12` | `True` |
| `self.peak.sim_value < 12` | An error, because Python can't compare `None` to a number |

So don't write `if self.peak != 12: raise ...` to find mistakes, because it misses the unknown values. `assert self.peak == 12` finds them, with or without `sim_value`. If you want to know whether a value is unknown, use `self.peak.sim_value is None`. For a struct, check its members.

You can assign `None` to an input to make it unknown. That's a good way to find out if a module looks at its data when it shouldn't.

# Clocks

A register needs a clock, and somebody has to generate it. The easiest way is to do it by hand. This is such a common thing to do that it's worth writing a method for it. If you call a function that has a `yield` in it, you need `yield from`:

```python
class PeakTest(Peak):
    def clock_cycle(self):
        yield 5
        self.clk <<= 1
        yield 5
        self.clk <<= 0

    def simulate(self):
        self.clk <<= 0
        self.rst <<= 1
        self.clear <<= 0
        self.sample <<= 0
        yield from self.clock_cycle()
        self.rst <<= 0
        for sample in (3, 12, 7, 9):
            self.sample <<= sample
            yield from self.clock_cycle()
            print(f"sample: {sample}, peak: {self.peak}")

si.Build.simulation(PeakTest, False)
```

```text
sample: 3, peak: 3
sample: 12, peak: 12
sample: 7, peak: 12
sample: 9, peak: 12
```

If you forget the `from`, you get an error. If you forget the `yield` as well, nothing happens at all: Python creates the generator, but nobody runs it.

Notice when things happen here. The inputs change together with the falling edge of the clock, far away from the rising edge that the registers care about. As we've seen in the chapter about [registers](registers.md), a register becomes unknown if its input changes at the very same time as its clock.

# Test-benches with several parts

Up to now, every test-bench was a subclass of the module under test. For bigger designs, it's better to have a separate module for the test-bench that has the design in it, next to everything else that you need. All of these can have a `simulate` method, and they all run at the same time.

Let's start with the clock. You can use this module in all of your test-benches:

```python
class ClockAndReset(si.GenericModule):
    clk = si.Output(si.logic)
    rst = si.Output(si.logic)

    def construct(self, period: int = 10):
        self.period = period
        self.is_running = True

    def simulate(self):
        self.clk <<= 0
        self.rst <<= 1
        cycle = 0
        while self.is_running:
            yield self.period // 2
            self.clk <<= 1
            yield self.period - self.period // 2
            self.clk <<= 0
            cycle += 1
            if cycle == 2:
                self.rst <<= 0
```

`is_running` isn't a net, only a Python variable. We need it because the simulation goes on for as long as somebody has something to do. A clock that never stops would keep it alive forever.

The rest of the test-bench has to wait for this clock. `yield self.clk` waits for any change, so we have to check if it's the right one:

```python
def rising_edge(clk):
    yield clk
    while clk.get_sim_edge() is not si.EdgeType.Positive:
        yield clk
```

Don't leave out this check, even if you don't care about the falling edges. At the beginning, all nets are unknown, so the first assignment is a change too, even if it's a 0.

Now we can put it all together:

```python
class PeakBench(si.Module):
    def body(self):
        self.clocks = ClockAndReset()
        self.clk = si.Wire(si.logic)
        self.rst = si.Wire(si.logic)
        self.clk <<= self.clocks.clk
        self.rst <<= self.clocks.rst

        self.sample = si.Wire(si.Unsigned(8))
        self.clear = si.Wire(si.logic)
        self.dut = Peak()
        self.dut.sample <<= self.sample
        self.dut.clear <<= self.clear

    def simulate(self):
        self.sample <<= 0
        self.clear <<= 0
        while self.rst.sim_value != 0:
            yield from rising_edge(self.clk)
        for sample in (3, 12, 7, 9):
            self.sample <<= sample
            yield from rising_edge(self.clk)
            print(f"sample: {sample}, peak: {self.dut.peak}")
        self.clocks.is_running = False

si.Build.simulation(PeakBench, False)
```

```text
sample: 3, peak: 0
sample: 12, peak: 3
sample: 7, peak: 12
sample: 9, peak: 12
```

`dut` is short for *design under test*. It finds `clk` and `rst` by their names, as every module does. `sample` and `clear` are wires that nobody drives in `body`, so `simulate` can do it. You can't assign to a net that already has a driver.

But why are the results different? Because we look at them at a different time. This test-bench waits for the clock edge, just like a register, and it sees what a register sees: the value *before* the edge. A sample that's assigned after one edge gets into the register with the next one, and we see it in `peak` one more edge later.

This also means that it's safe to change the inputs right after `rising_edge`. The registers have seen the same clock edge, and the new values come after that. It's only a problem if *the same* `simulate` method changes the clock and the data, without a `yield` between them.

# Let Python do the checking

Printing values is fine for a first look, but you don't want to read through them after every change. A test-bench should know what's correct. Usually, the best way is to write the same thing again in Python. This is called a *reference model*. It's often a lot simpler than the hardware, because it doesn't have to care about clock cycles or the number of bits.

Then you can throw a lot of random inputs at both of them, and see if they agree:

```python
import random

class PeakRandomTest(PeakTest):
    def simulate(self):
        random.seed(1)
        self.clk <<= 0
        self.rst <<= 1
        self.clear <<= 0
        self.sample <<= 0
        yield from self.clock_cycle()
        self.rst <<= 0

        expected = 0
        for cycle in range(1000):
            sample = random.randrange(256)
            clear = random.random() < 0.1
            self.sample <<= sample
            self.clear <<= clear
            yield from self.clock_cycle()
            expected = sample if clear else max(sample, expected)
            assert self.peak == expected, f"cycle {cycle}: peak is {self.peak}, it should be {expected}"
        print("Pass")

si.Build.simulation(PeakRandomTest, False)
```

```text
Pass
```

A few things that are worth knowing about tests like this:

- **Set the seed.** This way, you get the same numbers every time. Without it, you'd have a test that fails once a week, and works again when you try to find out why.
- **Think about how often things happen.** We clear in about every tenth cycle. If it happened in every second one, `peak` would hardly ever have a chance to keep its value.
- **Make sure that the test can fail.** Break the design on purpose, for instance by changing `>` to `<`, and see if the test finds it.

An `assert` that fails stops the simulation with an exception, just as in any other Python program. So all you need for `pytest` is a function that runs the simulation:

```python
def test_peak():
    si.Build.simulation(PeakRandomTest, False)
```

# Checks inside the design

Sometimes a module makes an assumption about its inputs. You can write that down in `body`, and it gets checked in every simulation, no matter whose test-bench is running:

```python
class Volume(si.Module):
    clk = si.ClkPort()
    rst = si.RstPort()
    level = si.Input(si.Unsigned(4))
    louder = si.Output(si.Unsigned(4))

    def body(self):
        si.AssertOnClk(self.level <= 10, "The level is too high")
        self.louder <<= si.Reg((self.level + 1)[3:0])
```

There are three of these:

- `AssertOnClk` checks the condition at every rising edge of the clock. `AssertOnPosClk` is the same thing.
- `AssertOnNegClk` uses the falling edge.
- `AssertAlways` doesn't need a clock. It checks the condition whenever it changes.

If the condition is 0 or unknown, the simulation stops with the message. If you don't provide one, you get the line number of the assertion. Nothing is checked while the reset is active, or before the first reset, when everything is still unknown.

This is what happens if somebody turns the volume up to 11:

<!-- error: The level is too high at 15 -->
```python
class VolumeTest(Volume):
    def simulate(self):
        self.rst <<= 1
        self.level <<= 11
        for cycle in range(5):
            print(f"cycle {cycle}")
            self.clk <<= 0
            yield 5
            self.clk <<= 1
            yield 5
            self.rst <<= 0

si.Build.simulation(VolumeTest, False)
```

```text
cycle 0
cycle 1
silicon.exceptions.SimulationException: GenericAssertOnClk instance VolumeTest.u2 at volume.py:10
    The level is too high at 15
```

(I left out the traceback.) The first line of the message tells you which instance of the module has the problem, and where the assertion is in your code. (`u2` is the name that Silicon has given to the assertion itself.) The second one is your message, with the time of the simulation.

The level was already too high at the first clock edge, at 5 ns. Nothing happened there, because the reset was still active.

The assertions are in the generated code as well. So the assumptions of your module are checked even if it's a part of somebody else's Verilog design:

```verilog
	`ifndef SYNTHESIS
	`ifndef ALTERA_RESERVED_QIS
	always @(posedge clk) if (rst === 1'b0) assert (level <= 4'ha)
	`ifndef FORMAL
		else $fatal(1, "The level is too high")
	`endif
	;
	`endif
	`endif
```

(`AssertAlways` looks a bit more complicated, because it has to wait until everything that changes at the same time has settled.)

The rules are the same: it's only checked outside of reset, and the simulation stops with your message. The first two lines hide it from the synthesis tools. Many of them define `SYNTHESIS`, as Yosys does. Quartus doesn't, but it has the other macro. Gowin has neither: it ignores the assertions, with a warning for each of them. If you don't want to see those, or if another tool has a problem with the assertions, define `SYNTHESIS` in the settings of your project. If you define `FORMAL` instead, Yosys can use the assertion to prove that the condition is always true.

There are two small differences. Verilator doesn't know about unknown values, so it can't find them. And in Verilog, it's also a falling edge if the clock gets its first value, and that's 0. If there's no reset, `AssertOnNegClk` can fail right at the beginning because of that.

If you don't want any of this, you can turn it off in the [back-end](rtl.md#synthesis-tools):

```python
back_end = si.SystemVerilog()
back_end.support_asserts = False
si.Build.generate_rtl(Volume, "volume.sv", back_end=back_end)
```

# Models of other hardware

Your design probably talks to something that you haven't designed: a sensor, a memory chip, a processor. In the test-bench, you need something that behaves like it. That's a module that only has a `simulate` method, and no `body`.

This one is a simple analog-to-digital converter. If it sees `start`, it takes 30 ns to come up with a result:

```python
class AdcModel(si.GenericModule):
    start = si.Input(si.logic)
    done = si.Output(si.logic)
    result = si.Output(si.Unsigned(8))

    def construct(self, samples):
        self.samples = list(samples)

    def simulate(self):
        self.done <<= 0
        for sample in self.samples:
            yield from rising_edge(self.start)
            self.done <<= 0
            self.result <<= None
            yield 30
            self.result <<= sample
            self.done <<= 1
```

Of course, you can't generate useful hardware from this. But you don't have to describe how the real one works either, only what it looks like from the outside. While the conversion is going on, the result is unknown. If your design reads it too early, you'll notice.

```python
class AdcTest(si.Module):
    def body(self):
        self.start = si.Wire(si.logic)
        self.adc = AdcModel([10, 200])
        self.adc.start <<= self.start

    def simulate(self):
        self.start <<= 0
        yield 10
        for _ in range(2):
            self.start <<= 1
            yield 10
            self.start <<= 0
            print(f"Too early: {self.adc.result.sim_value}")
            yield from rising_edge(self.adc.done)
            print(f"Done: {self.adc.result}")
            yield 10

si.Build.simulation(AdcTest, False)
```

```text
Too early: None
Done: 10
Too early: None
Done: 200
```

# Testing streams

For [streams](streams.md), you don't have to write such models. `RvSimSource` sends items to a stream, `RvSimSink` takes them. Both of them wait for a random number of cycles between two items, so your design gets to see all the combinations of `valid` and `ready`.

You provide a function to each of them. The source calls its function when it needs a new item, the sink calls the other one when it has received something:

```python
class Samples(si.ReadyValid):
    data = si.Unsigned(8)

class FifoTest(si.Module):
    def body(self):
        self.clocks = ClockAndReset()
        clk = si.Wire(si.logic)
        rst = si.Wire(si.logic)
        clk <<= self.clocks.clk
        rst <<= self.clocks.rst

        self.sent = []
        self.received_cnt = 0
        self.source = si.RvSimSource(Samples, self.next_item, max_wait_state=2)
        self.sink = si.RvSimSink(self.check_item, max_wait_state=4)
        self.fifo = si.Fifo(8)
        self.fifo.input_port <<= self.source.output_port
        self.sink.input_port <<= self.fifo.output_port

    def next_item(self, is_reset, simulator):
        if is_reset:
            return None
        item = random.randrange(256)
        self.sent.append(item)
        return item

    def check_item(self, item, simulator):
        expected = self.sent.pop(0)
        assert item.data == expected, f"{item.data} is received instead of {expected} at {simulator.now}"
        self.received_cnt += 1
        if self.received_cnt == 1000:
            print("Pass")
            self.clocks.is_running = False

random.seed(1)
si.Build.simulation(FifoTest, False)
```

```text
Pass
```

In this example we use the reference model idea again. The one for a FIFO is a simple Python list.

- `next_item` returns the data. If the stream has several members, return a tuple or a dictionary. It's called during reset as well, with `is_reset` set. Nobody is going to see that value, so it can be unknown.
- If there's nothing to send at the moment, use `raise si.RvSimSource.RetryLater`. The source asks again a few cycles later.
- `check_item` gets the value of all the members, so the data is in `item.data`.
- `max_wait_state` is the longest pause between two items, in cycles. It's 5 by default. With 0, there are no pauses at all. It's a good idea to test with a fast source and a slow sink, the other way around, and with both of them being fast. A FIFO never gets full if the sink is always faster.

There's one trap here. If the design loses *everything*, `check_item` is never called, and this simulation would never end. For a real test, also set a limit on the number of cycles.

# If something goes wrong

## Waveforms

If a test fails and you don't see why, look at the waveforms. Give a file name to the simulation instead of `False`, and you get a VCD file, that you can open with GTKWave or Surfer:

```python
si.Build.simulation(PeakTest, "peak.vcd")
```

It has all the nets that have a name in your design, in the same hierarchy. If you miss a net, give it a name by assigning it to a local variable. You can also use `add_unnamed_scopes=True`, to get everything that's inside instances without a name.

Without a file name, `Build.simulation` uses the name of the class, so remember the `False` if you don't need the waveforms. The simulation is faster without them.

## More control

`Build.simulation` does two things: it elaborates the design, and then it calls `simulate` on the netlist. If you do these yourself, you get a few more options:

```python
with si.Netlist().elaborate() as netlist:
    PeakTest()
netlist.simulate("peak.vcd", end_time=30, timescale="1ps", signal_pattern="peak|sample")
```

- `end_time` stops the simulation, even if there's still something to do. This one is for you if you have a clock that never stops.
- `timescale` is the unit of time in the VCD file. For the simulation itself, time is only a number.
- `signal_pattern` is a regular expression. Only the nets whose names begin with something that matches it are saved. This helps if the file is too large.

## Messages

If you write `def simulate(self, simulator)`, the method gets the simulator as well. It knows the time as `simulator.now`, and it can print messages with the time in front of them:

```python
class PeakLog(Peak):
    def simulate(self, simulator):
        self.sample <<= 12
        yield 10
        simulator.log(f"The sample is {self.sample}")

si.Build.simulation(PeakLog, False)
```

```text
10:0 The sample is 12
```

The second number is called the *delta*. Several things can happen one after the other at the same time. It tells you which round it was.

If there are more than 10,000 rounds without any time passing, the simulation ends with an error. Most of the time, that's a loop that never settles. But if your test-bench tries all the values of a 16-bit input with a `yield 0` after each of them, there's nothing wrong with it. In this case, set `max_deltas` to a higher number for `Build.simulation` or `simulate`, or simply `yield 1`.

# Summary

1. `simulate` is a generator. `yield` a number to wait for some time, or one or more nets to wait for a change.
2. Assignments take effect at the next `yield`.
3. An unknown value is `None`, and so is every comparison with it. There are no numbers with only some of their bits unknown. Use `assert self.a == b`, which fails for unknown values.
4. Don't change inputs at the same time as the clock. If you wait for the clock edge first, you see the values before the edge, and it's safe to assign new ones.
5. The simulation ends when nobody has anything more to do, so clocks have to stop.
6. Let a reference model decide if the results are correct, and use random inputs with a fixed seed.
7. `AssertOnClk` and `AssertAlways` check the assumptions of a module in every simulation.
8. A module with only a `simulate` method is a model of something that you don't design. For streams, there are `RvSimSource` and `RvSimSink`.
