# Enums

State machines and multiplexers are easier to read if their values have names. An enum describes these, and `EnumNet` turns it into a net type:

```python
class Blinker(si.Module):
    clk = si.ClkPort()
    rst = si.RstPort()
    toggle = si.Input(si.logic)
    led = si.Output(si.logic)

    def body(self):
        class States(si.Enum):
            off = 0
            on = 1

        self.state = si.Wire(si.EnumNet(States))
        next_state = si.Select(self.state == States.off, States.off, States.on)
        self.state <<= si.Reg(si.Select(self.toggle, self.state, next_state))
        self.led <<= self.state == States.on
```

The restriction is that the values of the underlying `Enum` must be integers; in the end they will be represented by those numbers in the generated RTL. The names don't get lost though: you'll find them there as well, as `` `States__off `` and `` `States__on ``.

# The tale of two `Enum`s

**Use Silicon's `Enum` whenever possible, not the one from Python's `enum` module.** If you use `from silicon import *`, you already have the right one, as long as there's no `from enum import Enum` after it.

There are two differences. The first one is about enums that are defined inside a function, such as `body` in the example above. Python creates a new class every time it gets to a `class` statement. With Python's `Enum`, every instance of `Blinker` has a different type for its state. Because of that, the instances can't share a module in the generated code: you get `Blinker`, `Blinker_2`, `Blinker_3` and so on, each with its own copy of the enum. That's correct, but the generated code can get a lot longer.

Silicon's `Enum` returns the existing class instead, if the same `class` statement is executed again with the same names and values. All the instances have the same type then, and there's a single `Blinker` module.

This doesn't work for enums that also have methods or other attributes. These could depend on the variables of the function, so every instance gets its own. If you need such an enum, or one that's derived from Python's `Enum`, define it outside of `body`.

The second difference is that Silicon's `Enum` is read-only: you can't add or change attributes after the `class` statement, neither on the enum nor on its values. The body of a module is executed a lot later than the module is created, so it would see all the changes that were made in the meantime. That's why everything has to be inside the `class` statement: the values, and the methods and other attributes too, if you need any.
