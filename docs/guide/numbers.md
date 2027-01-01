# Numbers

In the [previous chapter](types.md), we've used `Unsigned` and `Signed`, and I've promised that there's more to numbers than that. It's time to deliver. If you come from Verilog, this is probably the chapter with the most surprises, but I hope that they are of the pleasant kind.

# It's all about the range

In Verilog, a number is a bunch of bits. In Silicon, it's a range of values: the smallest one and the largest one it can have. Let's say you want to describe a decimal digit:

```python
digit = si.Number(min_val=0, max_val=9)

print(digit.get_num_bits(), "bits")
```

You don't have to figure out how many bits that takes, Silicon does it for you:

```text
4 bits
```

A type like this can be used just as any other, for instance for a port: `si.Input(digit)`. If the smallest value is negative, the number is signed; if it isn't, it's unsigned.

So, what are `Unsigned` and `Signed` then? They are shortcuts for the most common ranges. The same goes for `logic`:

| Type | Range |
|---|---|
| `si.logic` | 0 to 1 |
| `si.Unsigned(8)` | 0 to 255 |
| `si.Signed(8)` | -128 to 127 |

It really is the same type, no matter how you write it:

```python
print(si.Number(min_val=0, max_val=255) is si.Unsigned(8))
print(si.Number(min_val=0, max_val=1) is si.logic)
```

```text
True
True
```

The range isn't just documentation. If a test-bench tries to set a digit to 12, the simulation stops with an error, even though 12 would fit into the four bits.

# Doing the math

This is where the ranges start to pay off. The result of an operation has its own range, and Silicon calculates it from the ranges of the operands. Let's turn two decimal digits into a number:

```python
class DecimalToBinary(si.Module):
    tens = si.Input(digit)
    ones = si.Input(digit)
    result = si.Output()

    def body(self):
        self.result <<= self.tens * 10 + self.ones
```

```verilog
module DecimalToBinary (
	input logic [3:0] tens,
	input logic [3:0] ones,
	output logic [6:0] result
);

	assign result = tens * 4'ha + 7'b0 + ones;

endmodule
```

The largest possible result is 9 * 10 + 9, which is 99, so 7 bits are enough. If we had used `Unsigned(4)` for the digits, the largest one would be 15 * 10 + 15, or 165, and we would need 8. Not a big deal here, but these bits add up in a long calculation, and you don't have to count a single one of them.

Here are the rules for the most common operations. In all of these, `a` and `b` are `Unsigned(8)`:

| Expression | Range of the result | |
|---|---|---|
| `a + b` | 0 to 510 | |
| `a - b` | -255 to 255 | The result is signed. |
| `a * b` | 0 to 65025 | |
| `-a` | -255 to 0 | |
| `abs(a - b)` | 0 to 255 | |
| `a << 2` | 0 to 1020 | The bits are not lost at the top. |
| `a >> 2` | 0 to 63 | If `a` is signed, this keeps the sign. |
| `a & 15` | 0 to 15 | |
| `a < b`, `a == b` | 0 to 1 | |

The nice thing about this is that **an operation never overflows**: there's always enough room for the result. The price is that nothing wraps around by itself either. A counter needs a slice, or the `increment` function, which returns a result with the same number of bits:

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

This one counts from 0 to 15, and starts over. Be careful with ranges that don't use all the values of their bits though: an incremented `digit` doesn't go from 9 to 0. It becomes 10, because that still fits into four bits. But it doesn't fit into a `digit`, so you get an error if `count` is one. If you want it to start over at 9, you'll have to say so.

The other thing to watch out for is that the operand can have fewer bits than you think. If `a` is an `Unsigned(8)`, what's `increment(a & 0x7f)` when `a` is 127? It's 0, not 128! The range of `a & 0x7f` is 0 to 127. That takes only 7 bits, so the result has 7 bits as well. If you don't want to lose anything, use `+ 1` instead: `(a & 0x7f) + 1` is 128, just as you'd expect.

There's no division and no remainder. You'd be surprised by how much hardware these take, so Silicon doesn't hide them behind an innocent-looking operator. And even if it did, what would be the type of the result? 1/3 would need an endless number of bits for its fraction.

## Expressions are still Python

Your expressions look a lot like Verilog, but they follow the rules of Python. There are two things you should know about that.

First, the precedence is different. In Python, `&`, `|` and `^` come *before* comparisons, while in Verilog, it's the other way around. So you'll need parentheses here:

```python
class Match(si.Module):
    a = si.Input(si.Unsigned(4))
    b = si.Input(si.Unsigned(4))
    both = si.Output(si.logic)

    def body(self):
        self.both <<= (self.a == 3) & (self.b == 5)
```

Without them, Python would first calculate `3 & self.b`. If you're lucky, you get an error. If you aren't, as with `self.a | self.b == 5`, you'd get `(self.a | self.b) == 5`, which is probably not what you wanted.

Second, `if`, `and`, `or` and `not` don't work with nets, and neither does `0 < a < 9`:

<!-- error: Nets don't have a value during elaboration -->
```python
class Wrong(si.Module):
    a = si.Input(si.logic)
    b = si.Input(si.logic)
    result = si.Output(si.logic)

    def body(self):
        self.result <<= self.a and self.b
```

Python wants to know if `self.a` is true, right now, when `body` is called. But `body` only describes the hardware, there's no value yet. Use `&`, `|` and `~` for logic, and `Select` for choices.

# Getting to the bits: slices

Numbers may be ranges, but sometimes you still need the bits. You can get to them the same way as in Verilog:

```python
class Pieces(si.Module):
    value = si.Input(si.Unsigned(8))
    single = si.Output()
    upper = si.Output()
    swapped = si.Output()

    def body(self):
        self.single <<= self.value[3]
        self.upper <<= self.value[7:4]
        self.swapped <<= si.concat(self.value[3:0], self.value[7:4])
```

```verilog
	assign single = value[3];
	assign upper = value[7:4];
	assign swapped = {value[3:0], value[7:4]};
```

The result of a slice is always unsigned, even if the number was signed: these are just bits. `concat` is the equivalent of `{}` in Verilog, so its first argument has the highest bits.

You can leave out one end of the slice: `value[:4]` is `value[7:4]`, and `value[4:]` is `value[4:0]`.

> Side-bar: You can write slices the Python way as well, with the lower number first. But then, they also follow Python's rule that the end is *not* included: `value[4:7]` has only three bits, 4, 5 and 6. I'd suggest sticking with the Verilog way.

Slices work on the other side as well, if you want to put a wire together piece by piece. You have to provide every bit though:

```python
class Join(si.Module):
    lower = si.Input(si.Unsigned(4))
    upper = si.Input(si.Unsigned(4))
    result = si.Output(si.Unsigned(8))

    def body(self):
        self.result[3:0] <<= self.lower
        self.result[7:4] <<= self.upper
```

What doesn't work is to use a net as an index. A slice is just a selection of wires, so it can't change while the circuit is running. What you need for that is a shifter:

```python
class PickBit(si.Module):
    value = si.Input(si.Unsigned(8))
    index = si.Input(si.Unsigned(3))
    result = si.Output(si.logic)

    def body(self):
        self.result <<= (self.value >> self.index)[0]
```

# Constants

You've already seen that you can use Python numbers in expressions, such as `self.tens * 10`. Python has its own notation for the other bases: `0xff` is hexadecimal and `0b1010` is binary. Most of the time, that's all you need. You don't have to specify a size, because the range of the constant 10 is, well, 10 to 10.

This is not enough if you care about the bits and not only about the value. The most common case is `concat`. It needs to know how many bits to put there, and for a Python number, that's as many as the value needs. `0` and `0b00` are the same thing for Python, so you get a single bit for both. If you want two of them, you can write the constant the same way as in Verilog, but as a string:

```python
class Append(si.Module):
    value = si.Input(si.Unsigned(4))
    one_zero = si.Output()
    two_zeros = si.Output()

    def body(self):
        self.one_zero <<= si.concat(self.value, 0b00) # Probably not what you want
        self.two_zeros <<= si.concat(self.value, "2'b00")
```

```verilog
	assign one_zero = {value, 1'h0};
	assign two_zeros = {value, 2'h0};
```

The base can be `b`, `o`, `d` or `h`, and you can use `_` to make long ones easier to read: `"8'b1010_0101"`. The type of a constant like this is `Unsigned` with the given number of bits. With a minus sign in front of it, such as `"-4'd3"`, it's `Signed`. There's no way to have an X in just some of the digits.

The other way is to use a type as if it was a function: `si.Unsigned(2)(0)`. This is the better choice if the size is not a fixed number, in a [generic module](generics.md) for example: `si.Unsigned(self.width)(0)`.

There's a difference between the two if the value doesn't fit. `"2'd4"` is an error. `si.Unsigned(2)(4)` is a cast, which only keeps the lower two bits, so you get a 0. There's more about casts [below](#from-one-type-to-another).

Don't use a size if you don't need one, though. A constant with a size could have any value as far as its type is concerned, so Silicon has to be prepared for the worst. For an `Unsigned(4)` number, the range of `self.value + 1` is 1 to 16, which is five bits. The range of `self.value + "8'd1"` is 0 to 270, and that's nine.

# Gates with a lot of inputs

Verilog has reduction operators: `|value` is 1 if any of the bits is 1. Silicon doesn't have these, because it doesn't need them. To see why, we have to take a short detour to Python.

The gates behind the operators can have as many inputs as you want. This is an AND gate with three inputs:

<!-- not run -->
```python
si.and_gate(self.a, self.b, self.c)
```

Now, if there's a `*` in front of an argument in a function call, Python loops over it, and passes every element as an argument of its own. This is mostly used with lists, but it works with anything that Python can loop over. And here's the trick: that includes the bits of a number, starting with the lowest one. So all you have to do is to put a `*` in front of the number:

```python
class Reduce(si.Module):
    value = si.Input(si.Unsigned(4))
    all_ones = si.Output(si.logic)
    any_one = si.Output(si.logic)
    parity = si.Output(si.logic)
    how_many = si.Output()

    def body(self):
        self.all_ones <<= si.and_gate(*self.value)
        self.any_one <<= si.or_gate(*self.value)
        self.parity <<= si.xor_gate(*self.value)
        self.how_many <<= si.sum_gate(*self.value)
```

```verilog
	assign all_ones = value[0] & value[1] & value[2] & value[3];
	assign any_one = value[0] | value[1] | value[2] | value[3];
	assign parity = value[0] ^ value[1] ^ value[2] ^ value[3];
	assign how_many = value[0] + value[1] + value[2] + value[3];
```

The last one doesn't even have an equivalent among the reduction operators: it counts the ones. Since there can't be more than four, the type of `how_many` is a number between 0 and 4.

This gets really useful when you don't even know how many inputs you'll have. We'll get back to that when we talk about generic modules.

Here's a small puzzle to see if you've been paying attention: what does `si.concat(*self.value)` do? The loop starts with the lowest bit, but the first argument of `concat` is the highest one. So you get all the bits in reverse order!

# Fractions

Numbers don't have to be integers. You can use some of the bits for a fraction, and Silicon keeps track of the binary point:

```python
class Volume(si.Module):
    sample = si.Input(si.Signed(8))
    gain = si.Input(si.Number(length=4, signed=False, precision=2))
    exact = si.Output()
    result = si.Output(si.Signed(10))

    def body(self):
        self.exact <<= self.sample * self.gain
        self.result <<= si.cast(self.exact, si.Signed(10))
```

The `gain` has four bits, and two of these are for the fraction. That makes its range 0 to 3.75, in steps of 0.25. The type is described by its length this time, which is often easier for fractional numbers.

In simulation, you can use normal Python numbers for these:

```python
class Volume_tb(Volume):
    def simulate(self):
        for sample, gain in ((10, 1.25), (-10, 1.25), (100, 0.5)):
            self.sample <<= sample
            self.gain <<= gain
            yield 10
            print(f"{sample} * {gain} = {self.exact.sim_value}, without the fraction: {self.result.sim_value}")

si.Build.simulation(Volume_tb, False)
```

```text
10 * 1.25 = 12.5, without the fraction: 12
-10 * 1.25 = -12.5, without the fraction: -13
100 * 0.5 = 50.0, without the fraction: 50
```

As you can see, if you convert a number to one without a fraction, it's rounded down. The bits after the binary point are simply dropped.

There are two more things that are good to know:

- **Slices** start counting at the binary point: bit 0 is the lowest bit of the integer part, and the fraction has negative indices. For our gain, `gain[1:0]` is the integer part and `gain[-1:-2]` is the fraction.
- **Constants** need a type if they have a fraction, because Silicon can't know how many bits you'd like to spend on it. So it's `si.Number(length=4, signed=False, precision=2)(0.5)` instead of just `0.5`.

# From one type to another

We've said that a net has a single type. So what happens if you connect two ports with different ones?

If every value of the source fits into the sink, there's nothing to worry about. Silicon converts it for you, and the value stays the same. You can connect an `Unsigned(8)` to an `Unsigned(10)` or to a `Signed(9)`. You can do the same with our `digit` and an `Unsigned(4)`.

If there's even a single value that doesn't fit, it's an error:

<!-- error: Can't generate adaptor from Unsigned(8) to Unsigned(4) -->
```python
class TooNarrow(si.Module):
    value = si.Input(si.Unsigned(8))
    result = si.Output(si.Unsigned(4))

    def body(self):
        self.result <<= self.value
```

Verilog would silently drop the upper bits here. If that's what you want, you have to say so, and there are two ways to do it:

- **A slice**, if you think about it in terms of bits: `self.value[3:0]`
- **A cast**, if you think about it in terms of types: `si.cast(self.value, si.Unsigned(4))`. There's a shorter way to write the same: `si.Unsigned(4)(self.value)`

A cast doesn't care if the value fits. It keeps the lower bits and gives them the new type, so 200 becomes 8 in this case, and as a `Signed(8)`, it would be -56. That makes it a sharp tool: you're telling Silicon that you know what you're doing.

You might also come across `explicit_adapt`. For numbers, it does the same as a simple binding with `<<=`, including the error, but for other types, there's a difference: it's how you turn a [`Struct`](composites.md) into a number, for instance.

# Summary

1. A number type is a range. `Unsigned`, `Signed` and `logic` are shortcuts for common ones.
2. The range of a result follows from the ranges of the operands. Nothing overflows, but nothing wraps around either.
3. Expressions follow the rules of Python: mind the parentheses around comparisons, and don't use `if`, `and`, `or` and `not` for nets.
4. Slices work like in Verilog, but their index has to be a constant.
5. Constants rarely need a size. If they do, as in `concat`, you can write them as in Verilog: `"2'b00"`.
6. A `*` in front of a number turns its bits into the inputs of a gate. That's how you reduce a number to a single bit.
7. Conversions that can't change the value happen by themselves. For all the others, you need a slice or a cast.

If you're curious where else Silicon differs from Verilog, have a look at the [gotchas](gotchas.md).
