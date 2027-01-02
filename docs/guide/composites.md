# Structs, Arrays and interfaces

So far, every net has carried a single value. In a real design, many of those belong together: the red, green and blue parts of a pixel, the address and the data of a bus, or the 32 registers of a processor. You could pass them around one by one, but that gets old very quickly, and it's easy to mix them up. In this chapter, we're going to look at the types that keep them together.

# Structs

A `Struct` is a type with named members. You describe it with a class, in which each member has a type:

```python
class Pixel(si.Struct):
    r = si.Unsigned(8)
    g = si.Unsigned(8)
    b = si.Unsigned(8)
```

From here on, `Pixel` is a net type, just as `logic` or `Unsigned(8)`. You can use it for ports and wires, and you get to the members with a `.`:

```python
class SwapColors(si.Module):
    pixel = si.Input(Pixel)
    swapped = si.Output(Pixel)

    def body(self):
        self.swapped.r <<= self.pixel.b
        self.swapped.g <<= self.pixel.g
        self.swapped.b <<= self.pixel.r
```

SystemVerilog has structs too, but if you look at the generated code, you won't find any:

```verilog
module SwapColors (
	input logic [7:0] pixel_r,
	input logic [7:0] pixel_g,
	input logic [7:0] pixel_b,
	output logic [7:0] swapped_r,
	output logic [7:0] swapped_g,
	output logic [7:0] swapped_b
);

	assign swapped_b = pixel_r;
	assign swapped_g = pixel_g;
	assign swapped_r = pixel_b;
endmodule
```

Each member becomes a port or a wire of its own. This way, you don't have to worry about how well your tools support structs, and it's easy to connect the module to something that was written in Verilog.

## Creating a Struct

You can also use the type to put a `Struct` together from its members, either by position or by name. Here's the same module again, in a single line:

```python
class SwapColors(si.Module):
    pixel = si.Input(Pixel)
    swapped = si.Output(Pixel)

    def body(self):
        self.swapped <<= Pixel(r=self.pixel.b, g=self.pixel.g, b=self.pixel.r)
```

Using the names is a bit more to type, but you can't get the order wrong. It's also safer than connecting the members one by one, because you can't forget any of them. This example is an error:

<!-- error: There's no value for member b of Pixel -->
```python
class NoBlue(si.Module):
    pixel = si.Input(Pixel)
    result = si.Output(Pixel)

    def body(self):
        self.result <<= Pixel(r=self.pixel.r, g=self.pixel.g)
```

If you really don't care about the value of `b`, you can say so with `b=None`.

**You have to be careful** if you connect the members one by one, as in the first `SwapColors`. If you forget one there, it's the same as with any other net without a driver: Silicon doesn't complain, and the value is unknown.

## All members at once

The main benefit of a `Struct` is that most of the time, you don't have to deal with the members at all. Registers and selectors work with the whole thing:

```python
class PixelMux(si.Module):
    clk = si.ClkPort()
    show_logo = si.Input(si.logic)
    background = si.Input(Pixel)
    logo = si.Input(Pixel)
    result = si.Output(Pixel)

    def body(self):
        self.result <<= si.Reg(si.Select(self.show_logo, self.background, self.logo))
```

```verilog
	always_ff @(posedge clk) result_r <= (show_logo ? logo_r : background_r);
	always_ff @(posedge clk) result_g <= (show_logo ? logo_g : background_g);
	always_ff @(posedge clk) result_b <= (show_logo ? logo_b : background_b);
```

If you add another member to `Pixel` later on, there's nothing to change here.

You can compare them as well. Two `Struct`s are equal if all of their members are:

```python
class IsTransparent(si.Module):
    pixel = si.Input(Pixel)
    result = si.Output(si.logic)

    def body(self):
        self.result <<= self.pixel == Pixel(r=255, g=0, b=255)
```

There's no `<` or `>` though, and no arithmetic either: what would the product of two pixels be? If you know the answer for your own type, you can define the operator yourself, as we'll see below.

Selecting and comparing only works with values of the same type. Two `Struct`s are different types, even if they have the same members. Connecting them with `<<=` is more relaxed: that's allowed if the members have the same names and types. So you can't connect a color to a position by accident, even if both have three 8-bit members.

## Structs in Structs

The type of a member can be anything, including another `Struct`:

```python
class Point(si.Struct):
    x = si.Unsigned(12)
    y = si.Unsigned(12)

class Dot(si.Struct):
    position = Point
    color = Pixel

class MoveRight(si.Module):
    dot = si.Input(Dot)
    moved = si.Output(Dot)

    def body(self):
        self.moved.color <<= self.dot.color
        self.moved.position.x <<= si.increment(self.dot.position.x)
        self.moved.position.y <<= self.dot.position.y
```

There's one thing to watch out for with [enums](selects.md): a member needs a net type, and an enum isn't one. You have to write `state = si.EnumNet(States)`, and not `state = States`. The latter is legal Python, so it's not an error, but it's not a member either. Silicon prints a warning if you do that.

If you want to add members to an existing `Struct`, you can inherit from it:

```python
class PixelWithAlpha(Pixel):
    alpha = si.Unsigned(8)
```

This has four members, starting with `r`, `g` and `b`. It's a type of its own though, and since it has one more member, you can't connect it to a `Pixel` directly.

## Methods and operators

A `Struct` is a class, so it can have methods too. They work on the nets of that type, which makes them a nice place for the things that you do with your type all the time:

```python
class Vector(si.Struct):
    x = si.Unsigned(8)
    y = si.Unsigned(8)

    def dot_product(self, other):
        return self.x * other.x + self.y * other.y

    def __add__(self, other):
        return Vector((self.x + other.x)[7:0], (self.y + other.y)[7:0])

class VectorMath(si.Module):
    a = si.Input(Vector)
    b = si.Input(Vector)
    total = si.Output(Vector)
    product = si.Output()

    def body(self):
        self.total <<= self.a + self.b
        self.product <<= self.a.dot_product(self.b)
```

```verilog
	assign product = {a_x * b_x + 16'b0} + {a_y * b_y + 16'b0};
```

A method is only a shorter way to write the same expressions: when `body` calls it, it creates the gates as if they were written there. There's no trace of it in the generated code.

The operators work the same way as in any other Python class. `a + b` calls `__add__`, and it's up to you what that means for your type. If you also want to write `3 * vector` and not only `vector * 3`, you need `__rmul__` as well as `__mul__`. And if you define your own `==`, `!=` becomes the opposite of it.

> Side-bar: The [type](types.md) of a net isn't always known inside of `body`. If it's not, you can't call its methods. Operators are fine in most cases, because Silicon can call them later. The [gotchas](gotchas.md) have a longer explanation, and a few ways around it.

## Structs in a test-bench

In simulation, you can drive the members one by one, or use a tuple or a dictionary for all of them. (`Pixel(1, 2, 3)` doesn't work here, because it would create new nets, and it's too late for that.) Reading works the same way:

```python
class SwapColors_tb(SwapColors):
    def simulate(self):
        self.pixel <<= (1, 2, 3)
        yield 10
        print(f"r={self.swapped.r} g={self.swapped.g} b={self.swapped.b}")
        assert self.swapped == (3, 2, 1)

        self.pixel <<= {"r": 10, "g": 20, "b": 30}
        self.pixel.g <<= 25
        yield 10
        print(f"r={self.swapped.r} g={self.swapped.g} b={self.swapped.b}")

si.Build.simulation(SwapColors_tb, False)
```

```text
r=3 g=2 b=1
r=30 g=25 b=10
```

# Arrays

If you need several values of the same type, use an `Array`. It takes the type of its elements and their number:

```python
class Reverse4(si.Module):
    values = si.Input(si.Array(si.Unsigned(8), 4))
    result = si.Output(si.Array(si.Unsigned(8), 4))

    def body(self):
        for i in range(4):
            self.result[i] <<= self.values[3-i]
```

```verilog
	assign result_element_3 = values_element_0;
	assign result_element_2 = values_element_1;
	assign result_element_1 = values_element_2;
	assign result_element_0 = values_element_3;
```

Think of it as a `Struct` with members called `element_0`, `element_1` and so on, that you can get to by their index. Everything we've said about `Struct`s is true for `Array`s: you can put them in registers, select between them, compare them, and the elements can be `Struct`s or other `Array`s.

> Side-bar: `Array` is a type with parameters, just like `Unsigned`. You can create your own types like that, for example a `Pixel` with any number of bits per color. See the chapter about [generic modules](generics.md).

> Side-bar: An `Array` is not a memory. Each element is a separate net, and a register for an `Array` has flip-flops for all of its bits. That's fine for a few elements, but not for a few thousand. [Memories](memories.md) have their own chapter.

The index has to be something that Python knows while it executes `body`. It can't be a net, for the same reason that `if` doesn't work with nets. To choose an element with a net, you need a selector. Luckily, you can go through the elements of an `Array` as if it was a list, so the `*` trick does the job once more:

```python
class PickElement(si.Module):
    values = si.Input(si.Array(si.Unsigned(8), 4))
    index = si.Input(si.Unsigned(2))
    picked = si.Output()

    def body(self):
        self.picked <<= si.Select(self.index, *self.values)
```

And how do you *write* the element that a net selects? Turn the question around: instead of looking for the right element, let every element decide if it's the one. A small register file shows how both directions work:

```python
class RegisterFile(si.Module):
    clk = si.ClkPort()
    write_enable = si.Input(si.logic)
    write_index = si.Input(si.Unsigned(2))
    write_value = si.Input(si.Unsigned(8))
    read_index = si.Input(si.Unsigned(2))
    read_value = si.Output(si.Unsigned(8))

    def body(self):
        self.registers = si.Wire(si.Array(si.Unsigned(8), 4))
        for i in range(4):
            self.registers[i] <<= si.Reg(self.write_value, clock_en=self.write_enable & (self.write_index == i))
        self.read_value <<= si.Select(self.read_index, *self.registers)
```

```verilog
	always_ff @(posedge clk) registers_element_0 <= (write_enable & write_index == 1'h0 ? write_value : registers_element_0);
	always_ff @(posedge clk) registers_element_1 <= (write_enable & write_index == 1'h1 ? write_value : registers_element_1);
	always_ff @(posedge clk) registers_element_2 <= (write_enable & write_index == 2'h2 ? write_value : registers_element_2);
	always_ff @(posedge clk) registers_element_3 <= (write_enable & write_index == 2'h3 ? write_value : registers_element_3);
```

There are four registers with the same input. Each of them has its own enable, and that's only active if the index is right.

# From Structs to numbers and back

Sooner or later, you'll need the bits of a `Struct`: to send them through a cable, or to connect them to a module that only knows about numbers. That's what `explicit_adapt` is for. It takes a net and the type that you want:

```python
class PackPixel(si.Module):
    pixel = si.Input(Pixel)
    bits = si.Output(si.Unsigned(24))
    copy = si.Output(Pixel)

    def body(self):
        self.bits <<= si.explicit_adapt(self.pixel, si.Unsigned(24))
        self.copy <<= si.explicit_adapt(self.bits, Pixel)
```

```verilog
	assign bits = {pixel_b, pixel_g, pixel_r};
```

If you look at the order, you'll notice that **the first member has the lowest bits**. If you come from SystemVerilog, that's the opposite of what you're used to from `struct packed`. `Array`s follow the same rule: element 0 has the lowest bits. There's more about this in the [gotchas](gotchas.md).

You can get the total number of bits from the type: `Pixel.get_num_bits()` is 24. That's better than counting, especially if somebody adds a member next month.

# Interfaces

In a `Struct`, everything goes in the same direction: if it's an input, all of its members are. Often, that's not what you need. When two modules talk to each other, one of them usually asks, and the other one answers. For that, you need an `Interface`, where members can go backwards:

```python
class Query(si.Interface):
    question = si.Unsigned(8)
    answer = si.Reverse(si.Unsigned(8))
```

`question` goes from the output to the input, as usual. `answer` is a `Reverse` member, so it goes from the input to the output. If a module has an *input* of this type, it can read the question, and has to provide the answer:

```python
class Doubler(si.Module):
    query = si.Input(Query)

    def body(self):
        self.query.answer <<= (self.query.question * 2)[7:0]
```

```verilog
module Doubler (
	input logic [7:0] query_question,
	output logic [7:0] query_answer
);
```

On the other side, it's all reversed. This module has an *output*, so it drives the question, and reads the answer:

```python
class Asker(si.Module):
    value = si.Input(si.Unsigned(8))
    result = si.Output(si.Unsigned(8))
    query = si.Output(Query)

    def body(self):
        self.query.question <<= self.value
        self.result <<= self.query.answer
```

The nice part comes when you connect the two. You don't have to think about directions at all, a single `<<=` takes care of both:

```python
class Conversation(si.Module):
    value = si.Input(si.Unsigned(8))
    result = si.Output(si.Unsigned(8))

    def body(self):
        self.asker = Asker()
        self.doubler = Doubler()
        self.asker.value <<= self.value
        self.doubler.query <<= self.asker.query
        self.result <<= self.asker.result
```

In SystemVerilog, you'd use an `interface` with two `modport`s for this. Here, the type of the port says it all: an `Output` is the side that asks, and an `Input` is the one that answers.

There are limits to what you can do with an `Interface` that has `Reverse` members. A register, for example, stores what comes in and presents it on its output, but it wouldn't know what to do with something that goes the other way. The same is true for selectors, comparisons and conversions to numbers. This example is an error:

<!-- error: it has reversed members -->
```python
class Delay(si.Module):
    clk = si.ClkPort()
    query_in = si.Input(Query)
    query_out = si.Output(Query)

    def body(self):
        self.query_out <<= si.Reg(self.query_in)
```

You can still do all of these with the individual members. Just make sure that you connect every one of them, including the `Reverse` ones.

The most important interface comes with Silicon: `ReadyValid` is for streams of data between modules that can't always send or receive. It has a whole family of modules around it, such as FIFOs and arbiters, so it deserves [a chapter of its own](streams.md).

# Summary

1. A `Struct` keeps values together that have different meanings, an `Array` is for several values of the same kind. In the generated code, every member has its own port or wire.
2. Registers, selectors, `==` and `!=` work with all the members at once.
3. Put a `Struct` together from all of its members at once if you can. If you connect them one by one, Silicon doesn't complain if you forget one.
4. An index has to be known during elaboration. To read an element that's selected by a net, use a `Select`.
5. `explicit_adapt` converts to numbers and back. The first member has the lowest bits.
6. In an `Interface`, `Reverse` members go from the input to the output. A single `<<=` connects both directions.
