# To do

Problems that we know about, and want to fix.

## Operators of a type can't be used if the type isn't known yet

A net type can have its own operators. They only work if the type of at least one of the operands is known when the operator is called. Inside `body`, that's often not the case: the result of a `Reg`, a `Select` or any gate has no type until later.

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

This is an error, see "Performing an operation" in the chapter about [net types](../internals/types.md#performing-an-operation). (It used to be worse: the normal gate compared `age` as well, without any warning.) You have to use a `Wire` with a type.

Idea, not tried yet: instead of raising an error, the gate could call the operator of the type in its `body`, and pass on the result. `DelayedAdaptor` does the same thing for conversions. Questions to answer first:

- The operator would be called inside the gate, and not in the module of the user. Does a `Reg` in there still find its clock? What happens to the names, and to the generated code?
- What if the operator returns something that's not a net?
- This can only solve the problem for operators. Methods and members still need a type.

## Unary plus is ignored if the type isn't known yet

The same problem, but without an error: if a type has its own `__pos__`, and the type of `x` isn't known yet, then `+x` is simply `x`. There's no gate for it, so nobody can check it later.

## Nets in a with block ignore the operators of their type

If a type has its own operators, they aren't called for the nets of a `with` block (`ScopedPort`), even if the type is known. In this snippet, `x == y` is an error that says that the type isn't known, which isn't even true:

```python
with a as x:
    with b as y:
        same = x == y
```
