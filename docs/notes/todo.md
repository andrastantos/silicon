# To do

Problems that we know about, and want to fix.

## Operators of a type are ignored if the type isn't known yet

A net type can have its own operators. They only work if the type of at least one of the operands is known when the operator is called. Inside `body`, that's often not the case: the result of a `Reg`, a `Select` or any gate has no type until later. If neither operand has one, the normal gate is created instead, and nobody checks later if that was the right thing to do.

The worst part is that this can go unnoticed. Here, two packets should be equal if they have the same `id`:

```python
class Packet(si.Struct):
    id = si.Unsigned(4)
    age = si.Unsigned(4)

    def __eq__(self, other):
        return self.id == other.id

class Compare(si.Module):
    clk = si.ClkPort()
    a = si.Input(Packet)
    b = si.Input(Packet)
    same = si.Output()

    def body(self):
        self.same <<= si.Reg(self.a) == si.Reg(self.b)
```

The generated code compares `age` as well, without any warning. With `self.a == self.b`, the result is right.

If the gate can't handle the type at all, there's an exception at least, but not a helpful one. See "Performing an operation" in the chapter about [net types](../internals/types.md#performing-an-operation).

Ideas, none of them tried yet:

1. **Raise an error.** The types of the operands are known in the `body` of the gate. If one of them has its own version of the operator (`_type_operators`), the gate shouldn't have been created. The message could suggest a `Wire` with a type. This is the small solution: it's still inconvenient, but nothing goes wrong silently.
2. **Call the operator later.** Instead of raising an error, the gate could call the operator of the type in its `body`, and pass on the result. `DelayedAdaptor` does the same thing for conversions. Questions to answer first:
   - The operator would be called inside the gate, and not in the module of the user. Does a `Reg` in there still find its clock? What happens to the names, and to the generated code?
   - What if the operator returns something that's not a net?
   - This can only solve the problem for operators. Methods and members still need a type.
