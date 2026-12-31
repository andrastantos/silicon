# Generic modules

In the chapter about [types](types.md), we've seen that a module with typeless ports works for all kinds of inputs: the same `Alu` was 8 or 32 bits wide, depending on what it was connected to. That goes a long way, but not everything can be figured out from the connections. How many stages should a delay line have? How deep is a FIFO? Somebody has to say so.

In this chapter, we'll look at the different ways to make modules, and even types, more flexible.

# Parameters

Verilog has parameters for this. In Silicon, you need two things: your module has to be a `GenericModule` instead of a `Module`, and it needs a method called `construct`:

```python
class Delay(si.GenericModule):
    clk = si.ClkPort()
    data_in = si.Input()
    data_out = si.Output()

    def construct(self, stages):
        self.stages = stages

    def body(self):
        value = self.data_in
        for _ in range(self.stages):
            value = si.Reg(value)
        self.data_out <<= value
```

The arguments of `construct` are the parameters. Here, we only store the number of stages, so that `body` can use it later. Since it's a normal Python value and not a net, you can use it for loops and in an `if`, just as you'd do with `generate` in Verilog.

When you create an instance, there are **two pairs of parentheses**: the first one is for the parameters, the second one is for the inputs:

```python
class TwoDelays(si.Module):
    clk = si.ClkPort()
    a = si.Input(si.Unsigned(8))
    b = si.Input(si.Unsigned(4))
    late_a = si.Output()
    late_b = si.Output()

    def body(self):
        self.late_a <<= Delay(3)(self.a)
        self.late_b <<= Delay(stages=1)(self.b)
```

If you want to bind the ports one by one, it's still `delay = Delay(3)`, followed by `delay.data_in <<= self.a` and so on.

There are no parameters in the generated code. Silicon creates a separate module for each variant that you use, with the numbers filled in:

```verilog
module Delay (
	input logic clk,
	input logic [7:0] data_in,
	output logic [7:0] data_out
);

	logic [7:0] u_output_port;
	logic [7:0] u1_output_port;
	logic [7:0] value;

	always_ff @(posedge clk) u_output_port <= data_in;
	always_ff @(posedge clk) u1_output_port <= u_output_port;
	always_ff @(posedge clk) value <= u1_output_port;
	assign data_out = value;
endmodule
```

A parameter can have a default value, as in any other Python function. You still need both pairs of parentheses though: with `def construct(self, stages=1)`, a single delay is `Delay()(self.a)`. If you forget the first pair, Silicon takes your net for the parameter, and complains.

Parameters don't have to be numbers. They can be anything that Python can handle: a string, a net type, a list, or even a function.

> Side-bar: You might wonder why `construct` isn't simply called `__init__`. Silicon has a lot to do when it creates an instance, both before and after your code runs, so it keeps `__init__` for itself. If you define your own, things will break.

## What's known, and when

`construct` runs when the instance is created. At that point, nothing is connected yet, so it only knows the parameters. `body` runs a lot later, when all the inputs are connected, and their types are known. This gives you a simple rule: **create ports in `construct`, and logic in `body`.**

It's also the reason why you often don't need a parameter at all. In Verilog, `Delay` would need another one for the width of the data. Here, it isn't even mentioned, because the register gets its type from its input. If you do need the width, you can ask for it in `body`. This module rotates its input by one bit, whatever its size is:

```python
class RotateLeft(si.Module):
    data_in = si.Input()
    data_out = si.Output()

    def body(self):
        width = self.data_in.get_num_bits()
        self.data_out <<= si.concat(self.data_in[width-2:0], self.data_in[width-1])
```

A parameter for something that Silicon already knows is only one more thing to get wrong. Use them for what the connections can't tell.

## Ports that depend on a parameter

Since `construct` can create ports, their type can depend on a parameter. All you have to do is to assign them to an attribute:

```python
class Total(si.GenericModule):
    total = si.Output()

    def construct(self, count):
        self.values = si.Input(si.Array(si.Unsigned(8), count))

    def body(self):
        self.total <<= si.sum_gate(*self.values)

class TotalOfThree(si.Module):
    values = si.Input(si.Array(si.Unsigned(8), 3))
    total = si.Output()

    def body(self):
        self.total <<= Total(3)(self.values)
```

```verilog
	assign total = values_element_0 + values_element_1 + values_element_2;
```

As promised in the chapter about [numbers](numbers.md), this is where the `*` pays off: `Total` doesn't know how many values there are until somebody uses it.

# Optional ports

Sometimes, it's not the size that's different, but the features. Not every counter needs an enable, and it would be annoying if you had to connect a 1 to all the ones that don't. If an input has a `default_value`, you can leave it unconnected:

```python
class Counter(si.Module):
    clk = si.ClkPort()
    rst = si.RstPort()
    enable = si.Input(si.logic, default_value=1)
    count = si.Output(si.Unsigned(8))

    def body(self):
        self.count <<= si.Reg(si.increment(self.count), clock_en=self.enable)

class TwoCounters(si.Module):
    clk = si.ClkPort()
    rst = si.RstPort()
    button = si.Input(si.logic)
    cycles = si.Output(si.Unsigned(8))
    pressed = si.Output(si.Unsigned(8))

    def body(self):
        self.free_running = Counter()
        self.with_enable = Counter()
        self.with_enable.enable <<= self.button
        self.cycles <<= self.free_running.count
        self.pressed <<= self.with_enable.count
```

The port is always there, it's just connected to a constant if you don't use it. The synthesis tool takes care of the rest.

If you'd rather have different hardware, use `can_be_deleted=True`. A port like that disappears if it's not connected, and `body` can find out if it is with `has_driver`:

```python
class Scale(si.Module):
    value = si.Input()
    factor = si.Input()
    offset = si.Input(can_be_deleted=True)
    result = si.Output()

    def body(self):
        product = self.value * self.factor
        if self.offset.has_driver():
            self.result <<= product + self.offset
        else:
            self.result <<= product

class OnlyScale(si.Module):
    value = si.Input(si.Unsigned(8))
    factor = si.Input(si.Unsigned(4))
    result = si.Output()

    def body(self):
        self.result <<= Scale(self.value, self.factor)
```

```verilog
module Scale (
	input logic [7:0] value,
	input logic [3:0] factor,
	output logic [11:0] result
);
```

There's no `offset`, and no adder for it either. The output is only as wide as the product needs it to be.

This `if` is fine, by the way, even though we've said that you can't use it with [nets](selects.md): whether a port is connected doesn't change while the circuit is running. It's the *value* of a net that you can't ask for.

# As many ports as you like

The gates that come with Silicon can have any number of inputs: `si.and_gate(a, b)` works, and so does `si.and_gate(a, b, c, d)`. And if you have your nets in a list, there's the `*` again: `si.and_gate(*my_nets)`.

Your own modules can do that too. If there are more inputs in a call than the module has ports, Silicon asks it to create another one, by calling `create_positional_port_callback`. It gets the position of the input, and returns the name and the port:

```python
class IsOneOf(si.GenericModule):
    key = si.Input()
    found = si.Output(si.logic)

    def construct(self):
        self.values = []

    def create_positional_port_callback(self, idx, net_type=None):
        port = si.Input(net_type)
        self.values.append(port)
        return f"value_{idx}", port

    def body(self):
        self.found <<= si.or_gate(*(value == self.key for value in self.values))

class IsWhiteSpace(si.Module):
    character = si.Input(si.Unsigned(8))
    result = si.Output(si.logic)

    def body(self):
        self.result <<= IsOneOf()(self.character, ord(" "), ord("\t"), ord("\n"))
```

The interesting part is the argument of the `or_gate`. The expression in the parentheses is a *generator expression*: it's a `for` loop that you can use as a value. For each port in the list, it creates a comparison, and the `*` turns all of these into inputs of the gate:

```verilog
	assign found = value_1 == key | value_2 == key | value_3 == key;
```

Why not use an `Array` for this? You could, if all the values had the same type. Here, each input has a type of its own.

# Functions as modules

For something small, a class with all its ports is a lot to write. If you put `@si.module` in front of a function, it becomes a module. The number in the parentheses says how many outputs it has:

```python
@si.module(1)
def average(a, b):
    return (a + b) >> 1

@si.module(1)
def delay(value, clk, stages=1):
    for _ in range(stages):
        value = si.Reg(value)
    return value

class SmoothInput(si.Module):
    clk = si.ClkPort()
    sample = si.Input(si.Unsigned(8))
    smooth = si.Output(si.Unsigned(8))

    def body(self):
        self.smooth <<= average(self.sample, delay(self.sample, self.clk))
```

```verilog
module average (
	output logic [7:0] output_port,
	input logic [7:0] a,
	input logic [7:0] b
);

	assign output_port = a + b + 9'b0 >> 1'h1;
endmodule
```

The nets that you pass in become the inputs, and what you return is the output. Everything else, such as `stages`, is a parameter, so there's only one pair of parentheses here. A clock isn't connected automatically though: a function doesn't have any ports besides its arguments, so `delay` needs one called `clk`.

Without the `@si.module`, `average` would work just as well. The difference is in the generated code: a normal function creates its gates right where it's called, but this one gets a module of its own. That's nice if you want to find it again in the reports of your synthesis tool.

# Generic types

Types can have parameters too. In fact, we've been using them all along: `Unsigned(8)` and `Array(si.logic, 4)` are types with parameters. To create your own, you need a `NetTypeFactory`:

```python
class Pixel(si.NetTypeFactory, net_type=si.Struct):
    @classmethod
    def construct(cls, net_type, bits):
        if net_type is not None:
            net_type.add_member("r", si.Unsigned(bits))
            net_type.add_member("g", si.Unsigned(bits))
            net_type.add_member("b", si.Unsigned(bits))
        return f"Pixel_{bits}", bits
```

This one looks a bit strange, so let's go through it. `net_type=si.Struct` says what kind of type this factory makes. `construct` has the parameters, just as for a module, but it has two jobs. If `net_type` isn't `None`, it's the new, empty `Struct`, and you have to add the members to it. Either way, you return the name of the type, and a key that identifies it. If you have more than one parameter, use a tuple with all of them for the key.

From here on, `Pixel(8)` and `Pixel(10)` are types like any other:

```python
class PickPixel(si.Module):
    choose_logo = si.Input(si.logic)
    background = si.Input(Pixel(10))
    logo = si.Input(Pixel(10))
    result = si.Output(Pixel(10))

    def body(self):
        self.result <<= si.Select(self.choose_logo, self.background, self.logo)
```

Why is there a key? Couldn't you just write a function that returns a `Struct`? You could, but there's a trap: every time you execute a `class` statement, Python creates a *new* class. So this example has three different types, even though they all look the same:

<!-- error: only supported on structs of the same type -->
```python
def make_pixel(bits):
    class SimplePixel(si.Struct):
        r = si.Unsigned(bits)
        g = si.Unsigned(bits)
        b = si.Unsigned(bits)
    return SimplePixel

class PickSimplePixel(si.Module):
    choose_logo = si.Input(si.logic)
    background = si.Input(make_pixel(10))
    logo = si.Input(make_pixel(10))
    result = si.Output(make_pixel(10))

    def body(self):
        self.result <<= si.Select(self.choose_logo, self.background, self.logo)
```

A `NetTypeFactory` remembers what it has made. If it gets the same key again, it returns the same type.

You don't need to know the parameters to work with such a type. A port without a type accepts any `Pixel`, and `get_net_type` tells you which one it is:

```python
class SwapColors(si.Module):
    pixel = si.Input()
    swapped = si.Output()

    def body(self):
        pixel_type = self.pixel.get_net_type()
        self.swapped <<= pixel_type(r=self.pixel.b, g=self.pixel.g, b=self.pixel.r)

class SwapSmallPixel(si.Module):
    pixel = si.Input(Pixel(5))
    swapped = si.Output(Pixel(5))

    def body(self):
        self.swapped <<= SwapColors(self.pixel)
```

## Composite members without a type

For `Struct`s and `Interface`s, there's also the equivalent of a typeless port: a `GenericMember` gets its type from whatever is connected to it. That's useful if you want to add something to values that you know nothing about:

```python
class Tagged(si.Struct):
    tag = si.Unsigned(4)
    data = si.GenericMember

class AddTag(si.Module):
    data = si.Input()
    tag = si.Input(si.Unsigned(4))
    result = si.Output(Tagged)

    def body(self):
        self.result.data <<= self.data
        self.result.tag <<= self.tag

class TagByte(si.Module):
    value = si.Input(si.Unsigned(8))
    tag = si.Input(si.Unsigned(4))
    result = si.Output(Tagged)

    def body(self):
        self.result <<= AddTag(self.value, self.tag)
```

```verilog
module AddTag (
	input logic [7:0] data,
	input logic [3:0] tag,
	output logic [3:0] result_tag,
	output logic [7:0] result_data
);
```

As with typeless ports, the inputs of the top level can't have any of these.

# Summary

1. Parameters are the arguments of `construct`. The module has to be a `GenericModule`, and an instance needs two pairs of parentheses: one for the parameters, one for the inputs.
2. Create ports in `construct` and logic in `body`. Only `body` knows the types of the inputs.
3. Don't use a parameter for something that you can find out from the inputs.
4. An input with a `default_value` can be left unconnected. One with `can_be_deleted` disappears, and `has_driver` tells `body` about it.
5. `@si.module` turns a function into a module. Nets become inputs, everything else is a parameter.
6. Use a `NetTypeFactory` for types with parameters. A function that returns a new class every time creates types that don't match each other.
