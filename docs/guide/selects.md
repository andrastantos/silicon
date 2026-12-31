# Selects, enums and state machines

Hardware makes a lot of decisions. In Verilog, you'd use `?:`, `if` and `case` for those. In Silicon, you have a family of selectors instead, and like everything else, these are modules that return their output. But first, let's see why you can't just use `if`.

# Why not `if`?

If you're used to Verilog, you'd probably try to write a multiplexer like this example:

<!-- error: Nets don't have a value during elaboration -->
```python
class Mux(si.Module):
    selector = si.Input(si.logic)
    a = si.Input(si.Unsigned(4))
    b = si.Input(si.Unsigned(4))
    y = si.Output(si.Unsigned(4))

    def body(self):
        if self.selector:
            self.y <<= self.a
        else:
            self.y <<= self.b
```

**This doesn't work**, and you get an error that tells you so. The reason is that `body` isn't executed by the hardware. Python executes it, once for each instance, to find out what the hardware looks like. When Python gets to the `if`, it has to decide right there which of the two branches to take. But `selector` is a wire in a circuit that doesn't exist yet: it has no value, and once it does, it's going to change all the time. What we want is a circuit that contains *both* branches, and something that chooses between them. That something is a selector:

```python
class Mux(si.Module):
    selector = si.Input(si.logic)
    a = si.Input(si.Unsigned(4))
    b = si.Input(si.Unsigned(4))
    y = si.Output(si.Unsigned(4))

    def body(self):
        self.y <<= si.Select(self.selector, self.b, self.a)
```

If you compare the two versions, you'll notice a different way of thinking. The first one is *imperative*: it says what to do in each case. The second one is *functional*: it says what `y` *is*, in a single expression. This is the point where Silicon starts to feel much more like a functional language than like Verilog's `always` blocks. You don't assign to something here and there, depending on conditions. Instead, you string expressions together, and connect the result once. It takes some getting used to, but it has a nice side effect: to find out where a value comes from, there's only one place to look at.

The same goes for everything else in Python that needs to make a decision: `x if condition else y`, `while`, `match`, and `and`, `or` and `not`, as we've seen in the chapter on [numbers](numbers.md).

This doesn't mean that `if` is useless in `body`. It works with everything that Python already knows at that point, that is, with normal Python values instead of nets. In this case, it decides what hardware you get, just as `generate if` does in Verilog:

```python
class Stage(si.Module):
    clk = si.ClkPort()
    d = si.Input(si.Unsigned(4))
    q = si.Output(si.Unsigned(4))

    has_register = True

    def body(self):
        if self.has_register:
            self.q <<= si.Reg(self.d)
        else:
            self.q <<= self.d
```

```verilog
	always_ff @(posedge clk) q <= d;
```

There's no trace of the `if` in the generated code, only the branch that was taken.

> Side-bar: In `simulate`, you can use `if` with nets as much as you like. A test-bench runs during the simulation, when the nets do have values.

# Select: choosing by a number

A `Select` takes a selector, and then the choices, numbered from 0:

```python
class Choose(si.Module):
    selector = si.Input(si.Unsigned(2))
    a = si.Input(si.Unsigned(4))
    b = si.Input(si.Unsigned(4))
    c = si.Input(si.Unsigned(4))
    d = si.Input(si.Unsigned(4))
    y = si.Output()

    def body(self):
        self.y <<= si.Select(self.selector, self.a, self.b, self.c, self.d)
```

If the selector is 0, the output is `a`, if it's 1, the output is `b`, and so on. With only two choices, it looks a lot like `?:`, but be careful: **the first choice is the one for 0**. So `sel ? a : b` in Verilog becomes `si.Select(sel, b, a)`. That's why `a` and `b` have changed places in our `Mux`.

What if there are fewer choices than selector values? You can say what should happen in all the other cases:

```python
class ChooseDefault(si.Module):
    selector = si.Input(si.Unsigned(2))
    a = si.Input(si.Unsigned(4))
    b = si.Input(si.Unsigned(4))
    y = si.Output()

    def body(self):
        self.y <<= si.Select(self.selector, self.a, self.b, default_port=9)
```

Without a `default_port`, the output is unknown in simulation for the missing choices. The hardware gives you *something*, but don't count on what it is.

The choices don't have to have the same type. The type of the output is a number with a range that covers all of them.

And since a `Select` can have any number of choices, the `*` trick from the chapter on [numbers](numbers.md) works here too. This example picks one of the four bytes of a word:

```python
class PickByte(si.Module):
    word = si.Input(si.Unsigned(32))
    index = si.Input(si.Unsigned(2))
    picked = si.Output(si.Unsigned(8))

    def body(self):
        self.picked <<= si.Select(self.index, *(self.word[i*8+7:i*8] for i in range(4)))
```

```verilog
		unique case (index)
			2'd0: picked = word[7:0];
			2'd1: picked = word[15:8];
			2'd2: picked = word[23:16];
			2'd3: picked = word[31:24];
			default: picked = 8'hx;
		endcase
```

It's the same story as with `if`: the `for` is not a loop in hardware. Nothing goes through the bytes one by one while the circuit is running. Python executes the loop once, while it builds the circuit, and by the time you see the generated code, all that's left of it is the four choices. That's also why it's allowed: `i` and `range(4)` are normal Python values, which are known at that point. The only thing that isn't known is `index`, and the loop never looks at that. It only gets connected to the `Select`.

# SelectFirst and SelectOne: choosing by conditions

Often, you don't have a number to select with, but a list of conditions. That's what `SelectFirst` is for. Its arguments are pairs of a condition and a value, and the first condition that is true wins. In other words, it's an `if`, `else if`, `else` chain:

```python
class Priority(si.Module):
    urgent = si.Input(si.logic)
    normal = si.Input(si.logic)
    a = si.Input(si.Unsigned(4))
    b = si.Input(si.Unsigned(4))
    c = si.Input(si.Unsigned(4))
    y = si.Output()

    def body(self):
        self.y <<= si.SelectFirst(
            self.urgent, self.a,
            self.normal, self.b,
            default_port=self.c
        )
```

```verilog
	assign y = urgent ? a : normal ? b : c;
```

There's also `SelectOne`, which is called the same way. The difference is a promise that you make: at most one of the conditions is true at any time. In exchange, you get simpler hardware, because there's no need for a priority:

```python
class Exclusive(si.Module):
    use_a = si.Input(si.logic)
    use_b = si.Input(si.logic)
    a = si.Input(si.Unsigned(4))
    b = si.Input(si.Unsigned(4))
    y = si.Output()

    def body(self):
        self.y <<= si.SelectOne(
            self.use_a, self.a,
            self.use_b, self.b
        )
```

```verilog
	assign y = (use_a ? a : 4'b0) | (use_b ? b : 4'b0) ;
```

If you break your promise, the hardware mixes the two values together, as you can see. In simulation, the output becomes unknown, unless the values are the same. So if you aren't sure, use `SelectFirst`.

# Enums: giving names to values

A selector with a value of "2" doesn't tell you much about what's going on. An enum gives names to its values, and `EnumNet` turns it into a net type:

```python
class Operation(si.Enum):
    add = 0
    subtract = 1
    bitwise_and = 2

class Alu(si.Module):
    operation = si.Input(si.EnumNet(Operation))
    a = si.Input(si.Unsigned(8))
    b = si.Input(si.Unsigned(8))
    result = si.Output()

    def body(self):
        self.result <<= si.SelectOne(
            self.operation == Operation.add, self.a + self.b,
            self.operation == Operation.subtract, self.a - self.b,
            self.operation == Operation.bitwise_and, self.a & self.b
        )
```

The values of the enum have to be integers. These are the numbers that end up in the hardware, but the names don't get lost: you'll find them in the generated code as well, as `` `Operation__add `` and so on.

You could have used `si.Select(self.operation, ...)` too, but remember that it goes by the number. That's fine for this enum, but it goes wrong as soon as somebody changes the values. With `SelectOne`, each choice says what it belongs to.

An enum is converted to a number whenever you need one, for instance if you connect it to an `Unsigned(2)` or if you add 1 to it. It doesn't work the other way around, because not every number is a valid value. You need a cast for that: `si.cast(number, si.EnumNet(Operation))`, or the shorter `si.EnumNet(Operation)(number)`, just as with numbers. (`Operation(number)` doesn't work: that's Python's way to look up a member of the enum, and Python needs to know the number for that.) If it isn't a valid value after all, the simulation stops with an error.

## The tale of two Enums

**Use Silicon's `Enum` whenever possible, not the one from Python's `enum` module.** If you use `from silicon import *`, you already have the right one, as long as there's no `from enum import Enum` after it.

There are two differences. The first one is about enums that are defined inside a function, such as `body`. Python creates a new class every time it gets to a `class` statement. With Python's `Enum`, every instance of your module would have a different type for its state. Because of that, the instances couldn't share a module in the generated code: you'd get `Blinker`, `Blinker_2`, `Blinker_3` and so on, each with its own copy of the enum. That's correct, but the generated code can get a lot longer.

Silicon's `Enum` returns the existing class instead, if the same `class` statement is executed again with the same names and values. All the instances have the same type then, and there's a single `Blinker` module.

You can add methods and other attributes to your enum too, but then, it isn't shared any more. A method could depend on the variables of the function it's defined in, so Silicon plays it safe, and every instance gets its own enum again. The same is true for enums that are derived from Python's `Enum`. The solution is simple in both cases: define the enum outside of `body`, so there's only one to begin with.

The second difference is that Silicon's `Enum` is read-only. Whatever is inside the `class` statement, whether it's values, methods or other attributes, can't be changed later, and you can't add anything to it either. The reason is that the body of a module is executed a lot later than the module is created, so it would see all the changes that were made in the meantime.

# State machines

With registers, enums and selectors, we have everything to build a state machine. Here's one that starts working when it's told to, and reports when it's done:

```python
class States(si.Enum):
    idle = 0
    working = 1
    done = 2

class Worker(si.Module):
    clk = si.ClkPort()
    rst = si.RstPort()
    start = si.Input(si.logic)
    finish = si.Input(si.logic)
    is_done = si.Output(si.logic)

    def body(self):
        self.state = si.Wire(si.EnumNet(States))
        self.state <<= si.Reg(si.SelectFirst(
            (self.state == States.idle) & self.start, States.working,
            (self.state == States.working) & self.finish, States.done,
            self.state == States.done, States.idle,
            default_port=self.state
        ))
        self.is_done <<= self.state == States.done
```

It's a register for the state, and a selector for the next one. The `default_port` says that we stay where we are if there's nothing to do. As always, mind the parentheses around the comparisons.

## The FSM class

For small state machines, that's all you need. As they grow, it gets harder to see where you can get from each state. That's why there's a module called `FSM`, which lets you list the transitions one by one. Here's our `Worker` again, this time as an `FsmWorker`:

```python
class FsmWorker(si.Module):
    clk = si.ClkPort()
    rst = si.RstPort()
    start = si.Input(si.logic)
    finish = si.Input(si.logic)
    is_done = si.Output(si.logic)

    def body(self):
        self.fsm = si.FSM()
        self.fsm.reset_value <<= States.idle
        self.fsm.default_state <<= States.idle

        self.fsm.add_transition(States.idle, self.start, States.working)
        self.fsm.add_transition(States.working, self.finish, States.done)
        self.fsm.add_transition(States.done, 1, States.idle)

        self.is_done <<= self.fsm.state == States.done
```

Each transition has the state it starts from, a condition, and the state it goes to. If none of the conditions is true, the state doesn't change. A condition of 1 means that it leaves the state after a single clock cycle.

The clock and the reset are found by their names, just as with a `Reg`. There are two outputs: `state` is the current state, and `next_state` is the one that comes after the next clock edge. The latter comes in handy if you want something to happen at the same time as the state changes.

There are a few things to keep in mind:

- **Only one condition can be true at a time** for each state. It's the same promise as with `SelectOne`. If a state has two transitions, for `a` and for `b`, and `a` is more important, the second condition has to be `~a & b`.
- **`default_state` is for states without any transitions.** These can be numbers that aren't used by your enum, but also states where you've simply forgotten about the way out. If you want to stay in a state forever, say so: `add_transition(States.halted, 1, States.halted)`.
- **Use a reset.** Without one, the state is unknown at the beginning of the simulation, and it stays that way.

Let's see the `FsmWorker` in action. This test-bench prints the name of the state. The simulated value of an enum has an `enum_value`, which is the member of the enum that you've defined:

```python
class FsmWorker_tb(FsmWorker):
    def simulate(self):
        self.clk <<= 0
        for cycle in range(7):
            self.rst <<= cycle == 0
            self.start <<= cycle == 2
            self.finish <<= cycle == 4
            yield 5
            self.clk <<= 1
            yield 5
            print(f"cycle {cycle}: {self.fsm.state.sim_value.enum_value.name}")
            self.clk <<= 0

si.Build.simulation(FsmWorker_tb, False)
```

```text
cycle 0: idle
cycle 1: idle
cycle 2: working
cycle 3: working
cycle 4: done
cycle 5: idle
cycle 6: idle
```

## Drawing the diagram

As the last part of this chapter, here's a feature that you might like: an `FSM` can draw its own state diagram. All you need is an elaborated design. Let's use the `FsmWorker` from [above](#the-fsm-class) again:

```python
with si.Netlist().elaborate():
    worker = FsmWorker()

diagram = worker.fsm.draw()
```

The result is a diagram from the `graphviz` package, which you can save as a picture. (You'll need to install both that package and [Graphviz](https://graphviz.org) itself for this.)

<!-- not run -->
```python
diagram.render("worker", format="png")
```

![The state diagram of FsmWorker](fsm_worker.png)

The transitions with a condition show it next to the arrow, the way it looks in the generated code. The others are always taken. The dot called `others` stands for all the states without transitions, so it points to `default_state`. The diagram is a good way to check if the state machine is what you had in mind.

# Summary

1. `if` decides what hardware you get, so it can't depend on a net. To choose between the values of nets, use a selector.
2. `Select` chooses by a number. The first choice is the one for 0.
3. `SelectFirst` is an `if`, `else if`, `else` chain. `SelectOne` is cheaper, but only one of its conditions can be true.
4. Provide a `default_port`, unless you've covered all the cases.
5. `EnumNet` makes a net type out of an `Enum`. Compare with the names, instead of relying on the numbers.
6. A state machine is a register and a selector. `FSM` puts them together from a list of transitions.
