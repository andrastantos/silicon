# Registers, clocks and resets

So far, we've mostly dealt with combinational logic, with a counter showing up here and there. It's time to look at how Silicon remembers things.

# Registers are modules

In Verilog, you get a register by assigning to a variable in an `always_ff` block. Silicon has no such blocks. A register is a module, just like a gate: you connect its input, and it returns its output. It's called `Reg`:

```python
class Delay(si.Module):
    clk = si.ClkPort()
    d = si.Input(si.Unsigned(4))
    q = si.Output(si.Unsigned(4))

    def body(self):
        self.q <<= si.Reg(self.d)
```

```verilog
	always_ff @(posedge clk) q <= d;
```

You don't have to say how wide it is: a `Reg` stores whatever you connect to its input. And because it's a normal expression, you can use it anywhere inside another one. This snippet finds the rising edges of a signal, by comparing it with its previous value:

```python
class RisingEdge(si.Module):
    clk = si.ClkPort()
    d = si.Input(si.logic)
    edge_found = si.Output(si.logic)

    def body(self):
        self.edge_found <<= self.d & ~si.Reg(self.d)
```

Do you need a pipeline or a shift register? Use a normal Python loop, which adds one register in every round:

```python
class Delay3(si.Module):
    clk = si.ClkPort()
    d = si.Input(si.Unsigned(4))
    q = si.Output(si.Unsigned(4))

    def body(self):
        value = self.d
        for _ in range(3):
            value = si.Reg(value)
        self.q <<= value
```

Notice the `=` in the loop. We aren't connecting anything to `value` here. It's just a Python variable, which refers to the output of the last register we've created so far.

## Feedback

A register often depends on its own output. That's a problem in Python, because you can't use something that you haven't created yet. The solution is a `Wire`, which you create first and connect later:

```python
class Counter(si.Module):
    clk = si.ClkPort()
    rst = si.RstPort()
    value = si.Output(si.Unsigned(4))

    def body(self):
        count = si.Wire(si.Unsigned(4))
        count <<= si.Reg(si.increment(count))
        self.value <<= count
```

The wire needs a type, for the reason that we've seen in the chapter on [types](types.md): there's a loop, and Silicon has to start somewhere.

# Where does the clock come from?

You might have noticed that we've never told a `Reg` what its clock is. It has a `clock_port`, but if you don't connect that, Silicon looks for a net in your module with one of these names: `clk`, `clk_port`, `clock` or `clock_port`. If there's no such net, you get an error.

It's really the **name** that counts, not the type of the port. This example doesn't work, even though there's only one clock in the module:

<!-- error: Can't auto-connect port -->
```python
class Pixel(si.Module):
    pixel_clk = si.ClkPort()
    d = si.Input(si.Unsigned(8))
    q = si.Output(si.Unsigned(8))

    def body(self):
        self.q <<= si.Reg(self.d)
```

You can connect the clock yourself, of course:

```python
class Pixel(si.Module):
    pixel_clk = si.Input(si.logic)
    d = si.Input(si.Unsigned(8))
    q = si.Output(si.Unsigned(8))

    def body(self):
        self.q <<= si.Reg(self.d, clock_port=self.pixel_clk)
```

So what does `ClkPort` do, if it's all about the name? It gives your own modules the same ability. When you create an instance of a module with a `clk = si.ClkPort()` in it, that clock finds its net in the parent by itself. That's why clocks and resets rarely show up in a design, even if there are many levels of modules. This example uses two of the `Delay3` modules from above:

```python
class Delay6(si.Module):
    clk = si.ClkPort()
    d = si.Input(si.Unsigned(4))
    q = si.Output(si.Unsigned(4))

    def body(self):
        self.q <<= Delay3(Delay3(self.d))
```

# Resets

Resets work the same way. The names are `rst`, `rst_port`, `reset` and `reset_port`, and there's a `RstPort` for your own modules. The difference is that a reset is optional: a `Reg` without one simply isn't reset.

If there's a reset, it's synchronous and active-high, and it sets the register to 0. You can choose another value:

```python
class Store(si.Module):
    clk = si.ClkPort()
    rst = si.RstPort()
    d = si.Input(si.Unsigned(4))
    q = si.Output(si.Unsigned(4))

    def body(self):
        self.q <<= si.Reg(self.d, reset_value_port=5)
```

```verilog
	always @(posedge clk) q <= rst ? 3'h5 : d;
	initial q <= 3'h5;
```

As you can see, the register also starts with this value at power-up. If that's all you want, and you don't need a reset, connect the reset to a constant 0: `si.Reg(self.d, reset_port=0, reset_value_port=5)`. If you simply leave out the reset, you get an error, because a reset value without a reset is most likely a mistake.

All of this is very convenient, but be aware that adding an `rst` to a module gives a reset to *every* register in it. In a wide datapath, that might cost more than you'd like. You can exclude a register with `reset_port=0`.

If your reset is active-low, connect the inverted signal to a wire called `rst`. There's an example in the [gotchas](gotchas.md).

# Holding a value

In Verilog, a register keeps its value if you don't assign anything to it. In Silicon, a `Reg` always has something connected to its input, so it needs an enable to do the same. That's `clock_en`:

```python
class Hold(si.Module):
    clk = si.ClkPort()
    rst = si.RstPort()
    load = si.Input(si.logic)
    d = si.Input(si.Unsigned(4))
    q = si.Output(si.Unsigned(4))

    def body(self):
        self.q <<= si.Reg(self.d, clock_en=self.load)
```

```verilog
	always_ff @(posedge clk) q <= rst ? 4'h0 : load ? d : q;
```

The reset is stronger: it works even if the register isn't enabled.

There are names for this one as well: `clk_en`, `clk_en_port`, `clock_enable` and `clock_enable_port`. That's useful if you want to stop a whole module, but it can be a surprise too: don't call a port `clk_en`, unless you mean *all* registers.

For a single bit that's set by one signal and cleared by another, there's `si.SRReg(set, reset)`. If both are 1, the set wins. If you'd like it to be the other way around, use `si.RSReg(set, reset)`.

# More than one clock

If you have several clocks, connecting each register by hand is tedious and error-prone. You can choose the clock for a whole block of code instead:

```python
class TwoClocks(si.Module):
    clk_a = si.Input(si.logic)
    clk_b = si.Input(si.logic)
    a = si.Input(si.Unsigned(4))
    b = si.Input(si.Unsigned(4))
    delayed_a = si.Output(si.Unsigned(4))
    delayed_b = si.Output(si.Unsigned(4))

    def body(self):
        with self.clk_a as clk:
            self.delayed_a <<= si.Reg(self.a)
        with self.clk_b as clk:
            self.delayed_b <<= si.Reg(self.b)
```

```verilog
	always_ff @(posedge clk_a) delayed_a <= a;
	always_ff @(posedge clk_b) delayed_b <= b;
```

You might know `with` from opening files in Python: it does something at the beginning of the block, and something else at the end. Here, it gives `clk_a` the name `clk`, but only until the end of the block. Since registers look for their clock by its name, they find `clk_a`. This works with instances of your own modules, and also with resets and enables, as in `with self.soft_reset as rst:`.

> Side-bar: Silicon doesn't check if a signal crosses from one clock to another. That's still your responsibility. There are modules that help you with it, such as `CdcReg` and `CdcFifo`, but they deserve a chapter of their own.

# Falling edges and latches

`Reg` uses the rising edge of the clock. For the falling edge, there's `NegReg`, which is the same in every other way.

Silicon will never create a latch because you've forgotten something. If you do want one, you have to ask for it:

```python
class Latches(si.Module):
    open_latch = si.Input(si.logic)
    d = si.Input(si.Unsigned(4))
    high = si.Output(si.Unsigned(4))
    low = si.Output(si.Unsigned(4))

    def body(self):
        self.high <<= si.HighLatch(self.d, latch_port=self.open_latch)
        self.low <<= si.LowLatch(self.d, latch_port=self.open_latch)
```

```verilog
	always_latch if (open_latch) high = d;
	always_latch if (!open_latch) low = d;
```

A `HighLatch` lets its input through while `latch_port` is 1, a `LowLatch` while it's 0.

Often, a `LatchReg` is what you really need. It's a register with a bypass: when `enable` is 1, the output follows the input right away, and when it's 0, it keeps the value from the last clock edge where `enable` was 1. So it behaves almost like a latch, but the thing that's stored is in a normal register:

```python
class Bypass(si.Module):
    clk = si.ClkPort()
    d = si.Input(si.Unsigned(4))
    valid = si.Input(si.logic)
    q = si.Output(si.Unsigned(4))

    def body(self):
        self.q <<= si.LatchReg(self.d, enable=self.valid)
```

# Registers in simulation

To see a register at work, a test-bench has to provide a clock. There are [better ways](simulation.md) to do this, but a simple loop is enough for a start. Let's try the `Counter` from above:

```python
class Counter_tb(Counter):
    def simulate(self):
        self.clk <<= 0
        self.rst <<= 1
        for cycle in range(5):
            yield 5
            self.clk <<= 1
            yield 5
            print(f"cycle {cycle}: {self.value.sim_value}")
            self.clk <<= 0
            self.rst <<= 0

si.Build.simulation(Counter_tb, False)
```

```text
cycle 0: 0
cycle 1: 1
cycle 2: 2
cycle 3: 3
cycle 4: 4
```

Without the reset, you'd see `None` in every line. That's how unknown values look in Silicon, the equivalent of X in Verilog. The counter doesn't know where it starts, and unknown plus one is still unknown.

The inputs in this example change on the falling edge of the clock, and that's not by accident. If an input changes at the very same time as the rising edge, it isn't clear if the register sees the old or the new value. In Verilog, that's a race: you get one of the two, depending on the simulator. Silicon doesn't guess, it sets the register to unknown.

# Summary

1. A register is a module that returns its output. For feedback, you need a `Wire` with a type.
2. Clocks, resets and enables are found by their names. `ClkPort`, `RstPort` and `ClkEnPort` give the same ability to your own modules.
3. Resets are optional and synchronous. The reset value is 0, unless you connect something to `reset_value_port`.
4. To keep the value of a register, use `clock_en`.
5. `with self.my_clock as clk:` chooses the clock for a block of code.
6. You only get a latch if you ask for one.
