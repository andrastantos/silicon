# To do

Problems that we know about, and want to fix.

## An operator of a type can't use the members of an operand without a type

A net type can have its own operators. If no operand has a type when the operator is used in `body`, Silicon calls it later, when the types are known. But if only one of them has a type, the operator is called right away. In this example, `other` has no type, so `other.id` is an error:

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
        self.same <<= self.a == si.Reg(self.b)
```

Always waiting for both types isn't a solution: the result wouldn't have a type in `body` then, so `(vector * (number + 1)).x` wouldn't work anymore.

## Unary plus is ignored if the type isn't known yet

If a type has its own `__pos__`, and the type of `x` isn't known yet, then `+x` is simply `x`. There's no gate for it, so nothing can be replaced later, as it's done for the other operators.

## The types of most nets could be known earlier

Silicon works out the types after `body` is done. Until then, the result of a `Reg`, a `Select` or any other gate has no type, even if all of its inputs do. Everything that can be turned into a module works anyway, because that learns the type later. But whenever Python itself needs the type during `body`, there's an error: for `si.Reg(pixel).r`, for the methods of a `Struct`, for `len`, or for a loop over a net. The problem with the operators above has the same cause.

Idea, not tried yet: a gate could work out the type of its output as soon as it's created, if the types of its inputs are known. Nets that depend on something that isn't connected yet, such as typeless wires and loops, still wouldn't have a type. Things to look out for:

- This is only possible for gates and primitives. The `body` of a normal module can't be called early, because its parent can still connect more inputs, and `has_driver` would give the wrong answer.
- Even the ports of a `Reg` can be connected after it was created.
- The order in which modules are created could change, and with it the names and the order of the lines in the generated code.
