# Gotchas

This is a collection of the things in Silicon that can bite you, especially if you come from Verilog. All of these work as intended, but not necessarily the way you'd expect.

# The first member of a Struct has the lowest bits

A `Struct` or an `Array` can be converted to a number and back. In Silicon, the first member of a `Struct` gets the *lowest* bits. In SystemVerilog, the first member of a `struct packed` gets the *highest* ones.

```python
class Pixel(si.Struct):
    r = si.Unsigned(4)
    g = si.Unsigned(4)
    b = si.Unsigned(4)

class Convert(si.Module):
    pixel = si.Input(Pixel)
    bits = si.Output(si.Unsigned(12))

    def body(self):
        self.bits <<= si.explicit_adapt(self.pixel, si.Unsigned(12))
```

This generates the following code:

```verilog
assign bits = {pixel_b, pixel_g, pixel_r};
```

For `r=1`, `g=2` and `b=3`, these are the results:

|                                                              | Bits            | Value   |
|--------------------------------------------------------------|-----------------|---------|
| Silicon                                                      | `{b, g, r}`     | `0x321` |
| SystemVerilog: `struct packed {logic [3:0] r, g, b;}`        | `{r, g, b}`     | `0x123` |

`Array`s follow the same rule: `element_0` has the lowest bits. That's the same as a SystemVerilog packed array with a descending range, such as `logic [2:0][3:0]`. Element `i` of an `Array(si.Unsigned(4), 3)` is in bits `4*i+3` to `4*i`, and bit `i` of a number becomes element `i` of an `Array(si.logic, n)`.

If types are nested, the rule applies on every level. The members of a base class come before the ones of the derived class, so they have the lower bits.

This way `Struct`s and `Array`s work the same way, and the layout is the one that C compilers normally use for bit-fields on little-endian processors, such as x86, ARM or RISC-V. The software that reads a register can have the same members in the same order.

You'll have to pay attention to the order, if you

 - exchange the bits of a `Struct` with SystemVerilog code that uses a `struct packed`: one of the two needs its members in reverse order.
 - use `concat` to create the bits of a `Struct`. `concat` works like `{}` in Verilog: its first argument has the highest bits. For a `Pixel`, that's `si.concat(b, g, r)`.
 - load the content of a memory of `Struct`s from a file, or describe the layout of a register in a document.

The order has nothing to do with values that are given by position: `Pixel(1, 2, 3)` sets `r`, `g` and `b`, in the order of their declaration. The order of the ports in the generated code is the order of the declaration as well.

# The first choice of a Select is the one for 0

`Select` looks like the `?:` operator, but its choices are in the opposite order. They are numbered from 0, and the selector is the number of the choice:

```python
class Choose(si.Module):
    sel = si.Input(si.logic)
    a = si.Input(si.Unsigned(4))
    b = si.Input(si.Unsigned(4))
    y = si.Output(si.Unsigned(4))

    def body(self):
        self.y <<= si.Select(self.sel, self.a, self.b)
```

This generates the following code:

```verilog
assign y = sel ? b : a;
```

The reason is that a `Select` can have more than two choices: `Select(sel, a, b, c, d)` works the same way with a 2-bit selector.

# A value is either known or unknown as a whole

In Verilog, every single bit can be X. A number can be `4'b10x1`, with three good bits and a bad one. Silicon doesn't do this. The value of a number is either known, or it's `None`, and then *all* of its bits are unknown. The same is true for enums.

It usually makes no difference, but it does if you put bits together that have nothing to do with each other:

```python
class Status(si.Module):
    error = si.Input(si.logic)
    count = si.Input(si.Unsigned(4))
    status = si.Output(si.Unsigned(5))
    count_again = si.Output(si.Unsigned(4))

    def body(self):
        self.status <<= si.concat(self.error, self.count)
        self.count_again <<= self.status[3:0]

class StatusTest(Status):
    def simulate(self):
        self.count <<= 3 # But nobody sets 'error'
        yield 10
        print(f"status: {self.status}, count_again: {self.count_again}")

si.Build.simulation(StatusTest, False)
```

```text
status: None, count_again: None
```

In a Verilog simulator, `status` is `5'bx0011`, and `count_again` is 3. In Silicon, one unknown bit is enough to make the whole `status` unknown, and `count_again` can't recover from that.

`Struct`s, `Array`s and interfaces are different, because their members are separate nets. If you assign `None` to a `Struct`, that makes every member unknown. After that, each of them is on its own: if one of them gets a value, the others stay unknown. If `status` was a `Struct` with `count` and `error` as its members, `count` would keep its value. But if you convert a `Struct` to a number, a single unknown member makes the entire result unknown.

It also means that the `sim_value` of a `Struct` is never `None`, not even if all of its members are. Check the members instead.

So if something is `None` and you don't understand why, look for a single bit that nobody has set.

# An unknown selector gives an unknown result

If the selector is unknown, the output of a `Select` is unknown in simulation, even if all the choices have the same value. The `?:` operator in Verilog compares the choices in this case, and gives every bit that's the same in both. With `a=2`, `b=2` and an unknown `sel`, the module above has an unknown `y` in Silicon's simulator, while the generated code gives 2 in a Verilog simulator.

The hardware is the same, but a simulation of the generated code can have a value where Silicon has none.

# Results are as wide as they need to be

In Verilog, the width of an operation depends on what its result is assigned to, and the bits that don't fit are lost. In Silicon, the type of a result only depends on the types of the operands, and it can hold every possible value:

```python
class Average(si.Module):
    a = si.Input(si.Unsigned(4))
    b = si.Input(si.Unsigned(4))
    y = si.Output(si.Unsigned(4))

    def body(self):
        self.y <<= (self.a + self.b) >> 1
```

For `a=15` and `b=15`, the result is 15. In Verilog, `assign y = (a + b) >> 1;` gives 7, because the carry of the addition is lost.

The other side of this is that nothing wraps around by itself. The output of a counter would need one more bit after every addition, so this is an error, because the result doesn't fit:

<!-- error: Can't generate adaptor from Number(1...16) to Unsigned(4) -->
```python
class Counter(si.Module):
    clk = si.ClkPort()
    rst = si.RstPort()
    y = si.Output(si.Unsigned(4))

    def body(self):
        self.count = si.Wire(si.Unsigned(4))
        self.count <<= si.Reg(self.count + 1)
        self.y <<= self.count
```

You have to say which bits you want to keep:

```python
class Counter(si.Module):
    clk = si.ClkPort()
    rst = si.RstPort()
    y = si.Output(si.Unsigned(4))

    def body(self):
        self.count = si.Wire(si.Unsigned(4))
        self.count <<= si.Reg((self.count + 1)[3:0])
        self.y <<= self.count
```

Subtraction is similar: the difference of two unsigned numbers can be negative, so its type is signed.

# Signed and unsigned numbers can be mixed

In Verilog, a single unsigned operand makes the whole operation unsigned. In Silicon, every operand keeps its value:

```python
class Compare(si.Module):
    a = si.Input(si.Signed(4))
    b = si.Input(si.Unsigned(4))
    y = si.Output(si.logic)

    def body(self):
        self.y <<= self.a < self.b
```

For `a=-1` and `b=1`, `y` is 1. In Verilog, `assign y = a < b;` gives 0, because -1 is treated as 15. That's why the generated code has casts in it:

```verilog
assign y = a < $signed({1'b0, b});
```

# Registers find their clock and their reset by themselves

`Reg` doesn't need to be told about its clock and its reset: it uses the ones of the module it's in. That means that you can't tell from the `Reg` alone whether it has a reset:

```python
class Store(si.Module):
    clk = si.ClkPort()
    rst = si.RstPort()
    d = si.Input(si.Unsigned(4))
    q = si.Output(si.Unsigned(4))

    def body(self):
        self.q <<= si.Reg(self.d)
```

This generates the following code:

```verilog
always_ff @(posedge clk) q <= rst ? 4'h0 : d;
```

The reset is synchronous, and the register is set to 0, unless there's something else connected to its `reset_value_port`. Without the `rst` port, the same `Reg` has no reset.

Adding a reset to a module therefore gives one to every `Reg` in it. If you don't want that for a register, for example in a wide datapath, connect its reset to a constant: `si.Reg(self.d, reset_port=0)`.

# The type of a net isn't always known in body

Sooner or later, you'll run into this. You put a `Struct` into a register, and want to use one of its members:

<!-- error: Can't access 'r': the type of this net isn't known yet. -->
```python
class RedOnly(si.Module):
    clk = si.ClkPort()
    pixel = si.Input(Pixel)
    red = si.Output(si.Unsigned(4))

    def body(self):
        self.red <<= si.Reg(self.pixel).r
```

This doesn't work, Silicon complains. But it's obvious that a register for a `Pixel` contains a `Pixel`! To you, yes. Silicon however only finds the types of the nets *after* `body` is done, when it knows how everything is connected. While `body` is running, the result of a `Reg` is a net without a type. It could turn out to be a number, and those have no `r`.

These have a type in `body`, so you can use their members right away:

- the inputs of your module, and all the ports, wires and outputs of other modules that were declared with a type
- the members of these, and the elements of an `Array`
- the result of a cast

And these don't:

- the result of a `Reg`, a `Select` or any other gate or operator
- the output of a module that was declared without a type, such as the one that `read` of a memory returns
- your own typeless outputs and wires

It's not only about members. Without a type, there are no methods. You can't loop over the net or ask for its length, and `get_net_type()` returns `None`. What always works are connections, slices, and operators. Silicon simply works out the details later. That includes the operators that you've defined for a `Struct`, with one exception: if only one of the operands has a type, your operator is called right away, and it can't use the members of the other one yet.

There are several ways around it. You can often do things in a different order. This works, because `self.pixel` does have a type, and it even saves some flip-flops:

```python
class RedOnly(si.Module):
    clk = si.ClkPort()
    pixel = si.Input(Pixel)
    red = si.Output(si.Unsigned(4))

    def body(self):
        self.red <<= si.Reg(self.pixel.r)
```

If you need the whole thing, use a `Wire` with a type. This is the safest solution: if it turns out that you were wrong about the type, you get an error.

```python
class Brightness(si.Module):
    clk = si.ClkPort()
    pixel = si.Input(Pixel)
    brightness = si.Output()

    def body(self):
        stored = si.Wire(Pixel)
        stored <<= si.Reg(self.pixel)
        self.brightness <<= stored.r + stored.g + stored.b
```

A cast is shorter, but it trusts you: if the net is a number, it's converted to a `Pixel` without a word.

```python
class GreenOnly(si.Module):
    clk = si.ClkPort()
    pixel = si.Input(Pixel)
    green = si.Output(si.Unsigned(4))

    def body(self):
        self.green <<= Pixel(si.Reg(self.pixel)).g
```

If you don't know the type yourself, because your module has typeless inputs, you can ask one of them: `si.Wire(self.pixel.get_net_type())`.

And finally, you can move the logic into a module. The types of all its inputs are known when its `body` is called, no matter what they are connected to. With [`@si.module`](generics.md), it doesn't take more than a line:

```python
@si.module(1)
def brightness_of(pixel):
    return pixel.r + pixel.g + pixel.b

class StoredBrightness(si.Module):
    clk = si.ClkPort()
    pixel = si.Input(Pixel)
    brightness = si.Output()

    def body(self):
        self.brightness <<= brightness_of(si.Reg(self.pixel))
```

# Names can start with one underscore, but not with two

It's common to mark active-low signals with an underscore at the beginning of their name. That works for everything in Silicon: ports, wires, instances and the members of a `Struct`. In Python, such a name usually means "private, keep your hands off", but that's only a convention. Python doesn't change the name, and it doesn't stop you from using it either, though your editor might complain.

There's a single exception: `from my_modules import *` skips the names that start with an underscore. That's about the things in the file itself, such as a module called `_Decoder`, and not about the ports or members inside of them. Import those by their name: `from my_modules import _Decoder`.

The underscore doesn't mean anything to Silicon either, so it won't invert anything for you. This matters most for the reset, which is active-high for a `Reg`. If yours is active-low, invert it first:

```python
class StoreActiveLow(si.Module):
    clk = si.ClkPort()
    _rst = si.Input(si.logic)
    d = si.Input(si.Unsigned(4))
    q = si.Output(si.Unsigned(4))

    def body(self):
        rst = si.Wire(si.logic)
        rst <<= ~self._rst
        self.q <<= si.Reg(self.d)
```

`Reg` finds the wire called `rst`, just as it would find a port with that name. It would not have found `_rst`: without the wire, the register has no reset at all.

```verilog
assign rst =  ~ _rst;
always_ff @(posedge clk) q <= rst ? 4'h0 : d;
```

*Two* underscores are a different story. This is where Python has real support for private names, called *name mangling*. Inside a class, it quietly puts an underscore and the name of the class in front of every name that starts with two underscores (and doesn't end with two):

```python
class Mangled(si.Module):
    __cs = si.Input(si.logic)
    selected = si.Output(si.logic)

    def body(self):
        self.selected <<= ~self.__cs
```

The port is not what you've asked for:

```verilog
input logic _Mangled__cs,
```

What's worse, if another module has an instance of this one, called `self.sub`, it can't use `self.sub.__cs`: Python puts the name of the *other* class in there. The same happens in a class that inherits from this one. That's the whole point of the feature: nobody else is supposed to get to these names, not even by accident. It's not what you want for a port, so stick to a single underscore.
