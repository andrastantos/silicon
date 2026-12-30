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

This generates `assign bits = {pixel_b, pixel_g, pixel_r};`. For `r=1`, `g=2` and `b=3`, these are the results:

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
