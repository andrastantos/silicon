# Generating RTL

At some point, your design has to leave Python. Synthesis tools don't understand Silicon, so it generates SystemVerilog for them. You've seen a lot of that code already. This chapter is about the practical side: how to write it into files, what the names in it mean, how to tell the synthesis tool what you want, and how to use modules that somebody else has written in Verilog.

# Writing a file

This is the design for this chapter. `Gain` multiplies a sample with a constant, and `Mixer` adds up three channels:

```python
class Gain(si.GenericModule):
    sample = si.Input()
    result = si.Output()

    def construct(self, factor: int):
        self.factor = factor

    def body(self):
        self.result <<= self.sample * self.factor

class Mixer(si.Module):
    clk = si.ClkPort()
    left = si.Input(si.Unsigned(8))
    right = si.Input(si.Unsigned(8))
    center = si.Input(si.Unsigned(8))
    mixed = si.Output()

    def body(self):
        self.left_gain = Gain(1)
        self.right_gain = Gain(1)
        self.center_gain = Gain(2)
        self.left_gain.sample <<= self.left
        self.right_gain.sample <<= self.right
        self.center_gain.sample <<= self.center
        self.mixed <<= si.Reg(self.left_gain.result + self.right_gain.result + self.center_gain.result)
```

A single line is enough to generate it:

```python
si.Build.generate_rtl(Mixer, "mixer.sv")
```

The whole design ends up in this file, with all the modules that `Mixer` needs. Without a file name, Silicon uses the name of the Python file that `Mixer` is in, with `.sv` at the end, and puts it next to that. If you want it in a different directory, add `out_dir="rtl"`. Directories that don't exist are created.

If you have [Icarus Verilog](https://steveicarus.github.io/iverilog/) installed, `generate_rtl` also compiles the generated code with it. It only checks if the code is valid, and raises an `si.IVerilogException` if it isn't.

The first parameter can be anything that creates the top level when it's called. So if yours is a generic module, use a `lambda`:

<!-- not run -->
```python
si.Build.generate_rtl(lambda: Fir(taps=16), "fir.sv")
```

There's one requirement: all the inputs of the top level need a type. Any other module can find out the types from whatever is connected to it, but nobody is connected to the top level. `Gain` can't be one, for example. If that's what you want to generate, put it into a small module that has inputs with types.

If you'd like to have the code in a string instead of a file, you can do it the long way, as in the [first chapter](introduction.md):

```python
with si.Netlist().elaborate() as netlist:
    Mixer()
rtl = si.StrStream()
netlist.generate(si.SystemVerilog(rtl))
print(rtl)
```

# Reading the code

This is the top level of the `Mixer`:

```verilog
module Mixer (
	input logic clk,
	input logic [7:0] left,
	input logic [7:0] right,
	input logic [7:0] center,
	output logic [9:0] mixed
);

	logic [7:0] left_gain_result;
	logic [7:0] right_gain_result;
	logic [8:0] center_gain_result;

	always_ff @(posedge clk) mixed <= {left_gain_result + right_gain_result + 9'b0} + center_gain_result + 10'b0;

	Gain left_gain (
		.sample(left),
		.result(left_gain_result)
	);

	Gain right_gain (
		.sample(right),
		.result(right_gain_result)
	);

	Gain_2 center_gain (
		.sample(center),
		.result(center_gain_result)
	);

endmodule
```

You might wonder about the zeros in the sum. In Verilog, an addition can lose its highest bit, depending on where it is in the code. In Silicon, that never happens, so the generated code has to make sure of that too. The `9'b0` forces Verilog to use nine bits for the first addition. It doesn't cost anything, because synthesis tools know what to do with an addition of 0.

The nets and the instances have the names from your Python code, as we've seen in the chapter about [nets](nets.md). The interesting part is what happened to `Gain`. We have three instances of it, but there are only two modules in the generated code, `Gain` and `Gain_2`:

```verilog
module Gain_2 (
	input logic [7:0] sample,
	output logic [8:0] result
);
```

There are no parameters in the generated code. When Silicon generates it, all of them have a value, and all the types are known. If two instances turn out to be the same, they share a module. If they are different in any way, whether it's a parameter or the type of an input, each of them gets its own, with a number at the end of its name.

The number has no meaning, it only depends on the order of how Silicon encountered them. If you introduce a new variant to your code, `Gain_2` could be called `Gain_3` the next time. So don't use these names in constraint files or scripts. The names of the instances are a much better choice.

## Prefixes

Verilog has a single namespace for all modules. If you use the generated code together with other people's, or if you have two designs that were generated separately, there can be two different modules with the same name. You can avoid that with a prefix:

```python
si.Build.generate_rtl(Mixer, "mixer.sv", name_prefix="audio", top_level_prefix="my")
```

This changes `Gain` to `audio_Gain`, and `Mixer` to `my_Mixer`. The two are independent: with only a `name_prefix`, the top level keeps its name, because that's the one that the rest of the world has to know.

# Synthesis tools

Most of the generated code is the same for every tool. What's different is how you tell them something that goes beyond the logic. Each of them has its own attributes for that.

In Silicon, you say what you *mean*, and leave the attributes to the *back-end*. That's the part that writes the code, and there's one for each of these tools:

| Back-end | For |
|---|---|
| `si.SystemVerilog()` | Everybody. This is the default, without any attributes |
| `si.VivadoSystemVerilog()` | AMD (Xilinx) Vivado |
| `si.QuartusSystemVerilog(block_ram="M10K")` | Intel (Altera) Quartus. `block_ram` is the name of the memory blocks in your FPGA, which depends on the family |
| `si.GowinSystemVerilog()` | GowinSynthesis |
| `si.YosysSystemVerilog()` | Yosys |

Let's take a design that needs two of these attributes. In the following design, the memory should be driven from one clock, but `enable` comes from another clock. Because of that, `enable` has to go through a [synchronizer](streams.md):

```python
class Recorder(si.Module):
    clk = si.ClkPort()
    enable = si.Input(si.logic)
    addr = si.Input(si.Unsigned(6))
    data_in = si.Input(si.Unsigned(8))
    data_out = si.Output(si.Unsigned(8))

    def body(self):
        self.ram = si.Memory(si.MemoryConfig([si.MemoryPortConfig()]))
        self.ram.mark_memory_style(si.MemoryStyle.block)
        self.ram.addr <<= self.addr
        self.ram.data_in <<= self.data_in
        self.ram.write_en <<= si.CdcReg()(self.enable)
        self.data_out <<= self.ram.data_out

si.Build.generate_rtl(Recorder, "recorder.sv", back_end=si.VivadoSystemVerilog())
```

With this back-end, these are the declarations of the memory and of the two registers in `CdcReg`:

```systemverilog
(* ram_style = "block" *) logic [7:0] mem [0:63];

(* ASYNC_REG = "TRUE" *) logic stage_1;
(* ASYNC_REG = "TRUE" *) logic stage_2;
```

For Yosys, the same design has this instead:

```systemverilog
(* ram_style = "block" *) logic [7:0] mem [0:63];

(* keep *) logic stage_1;
(* keep *) logic stage_2;
```

And in the code from the default back-end, there's nothing at all. A mark, such as `mark_memory_style` in our example never changes what the design does, so a back-end can ignore the ones it has no attribute for.

There are two of these marks:

- `mark_memory_style` selects the kind of a memory. The chapter about [memories](memories.md) has the list of the choices. You can also call it for a module that isn't a memory. In that case, it's for all the memories inside, unless they have a mark of their own.
- `mark_synchronizer` is for the output of a register that receives a signal from another clock. `CdcReg` and `CdcFifo` take care of this, so you only need it if you write your own.

> Side-bar: You can add your own marks as well. `self.ram.mark("mark_something", value=5)` calls the method `mark_something` of the back-end, if there's one, with the instance and the arguments. It has to return a dictionary with the attributes. So all you need is a subclass of the back-end that has this method.

# Your own attributes

If there's no mark for what you need, you can add any attribute directly. `set_rtl_attributes` works for nets and for instances:

```python
class Delay(si.Module):
    clk = si.ClkPort()
    d = si.Input(si.Unsigned(4))
    q = si.Output(si.Unsigned(4))

    def body(self):
        self.q <<= si.Reg(self.d)

class KeepIt(si.Module):
    clk = si.ClkPort()
    a = si.Input(si.Unsigned(4))
    b = si.Input(si.Unsigned(4))
    y = si.Output(si.Unsigned(4))

    def body(self):
        masked = (self.a & self.b).set_rtl_attributes(keep=True)
        self.delay = Delay().set_rtl_attributes(keep_hierarchy="yes")
        self.delay.d <<= masked
        self.y <<= self.delay.q
```

The attributes are in the generated code exactly as you've written them, for every back-end:

```verilog
	(* keep *) logic [3:0] masked;

	assign masked = a & b;

	(* keep_hierarchy = "yes" *) Delay delay (
		.clk(clk),
		.d(masked),
		.q(y)
	);
```

`True` means an attribute without a value. Strings and numbers are the other two possibilities.

A net with an attribute always gets a declaration, even if it would be a part of an expression otherwise. After all, the attribute has to go somewhere.

# Using Verilog modules

You don't always want to write everything in Silicon. There could be a module that you've been using for years, or a PLL that only the vendor of your FPGA can provide.

What Silicon needs is a module with the same name and the same ports. Instead of a `body`, it has a `generate` method, that returns the Verilog code:

```python
class RotateLeft(si.Module):
    data = si.Input(si.Unsigned(4))
    rotated = si.Output(si.Unsigned(4))

    def generate(self, netlist, back_end):
        return """
module RotateLeft (
	input wire [3:0] data,
	output wire [3:0] rotated
);
	assign rotated = {data[2:0], data[3]};
endmodule
"""

    def simulate(self):
        while True:
            yield self.data
            data = self.data.sim_value
            if data is None:
                self.rotated <<= None
            else:
                self.rotated <<= (data << 1) & 15 | data >> 3
```

Whatever `generate` returns is copied into the generated file. Usually, you'll have the code in a file already, so it's just `return Path("rotate_left.v").read_text()`.

Silicon doesn't look into the code, so it has no idea what it does. That's why there's a `simulate` method as well. It's a [model](simulation.md#models-of-other-hardware) of the Verilog code, and it's up to you to make sure that the two do the same thing. If you don't need to simulate it, you can leave it out, but then its outputs are unknown.

From here on, it's a module like any other:

```python
class RotateTwice(si.Module):
    data = si.Input(si.Unsigned(4))
    result = si.Output(si.Unsigned(4))

    def body(self):
        self.result <<= RotateLeft()(RotateLeft()(self.data))

class RotateTest(RotateTwice):
    def simulate(self):
        self.data <<= 0b1001
        yield 10
        print(f"{self.result:04b}")

si.Build.simulation(RotateTest, False)
```

```text
0110
```

If the module isn't supposed to be in the file, because the synthesis tool already knows it or because you add its source to the project yourself, return an empty string:

```python
class VendorPll(si.Module):
    refclk = si.Input(si.logic)
    outclk = si.Output(si.logic)

    def generate(self, netlist, back_end):
        return ""
```

Icarus Verilog doesn't know this module, so its check in `generate_rtl` fails. You can turn it off with a decorator, for everything that's called inside of the function:

<!-- not run -->
```python
@si.skip_iverilog
def build():
    si.Build.generate_rtl(Top, "top.sv")
```

A few things to keep in mind:

- **The names have to match.** All the ports need a type, because otherwise there could be a `VendorPll_2`. A `name_prefix` changes the name of these modules as well, so you can't use one.
- **There's no way to set Verilog parameters.** If your module has some, write a small wrapper in Verilog that sets them. It can be a part of what `generate` returns.

# Summary

1. `si.Build.generate_rtl(Top, "top.sv")` writes the whole design into a file, and checks it with Icarus Verilog if that's installed.
2. All the inputs of the top level need a type.
3. The generated code has no parameters. Instances that are different in any way get modules of their own, with numbers in their names. Don't rely on those.
4. Use `name_prefix` if there's other code with the same module names.
5. Select the back-end for your synthesis tool, and use marks to tell it what you mean. `set_rtl_attributes` is for everything else.
6. A module with a `generate` method can contain existing Verilog code. It needs a `simulate` method for Silicon's simulator.
