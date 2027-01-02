# The simulator

The simulator takes the netlist and plays it in time. It doesn't need a lot for that: a value for every XNet, a list of things that have to happen, and a good idea about the order.

It's an *event-driven* simulator. It doesn't calculate the whole design for every clock cycle, it doesn't even know what a clock is. If a value changes, everything that depends on it has to run again, and nothing else does.

You should have read the chapter about [simulation](../guide/simulation.md) in the user guide before this one. It has the rules for writing a `simulate` method. Here, we'll see where these rules come from.

# Values and events

While a simulation is running, every XNet has a `sim_state`, a `SimXNetState` object. The most important things in it are the current value of the net, and the list of who wants to know if it changes. That's also why you can have several names for the same net, and it still changes everywhere at once: there's only a single value. Composites don't have a value of their own, only their members do.

The `timeline` is the list of everything that's going to happen, sorted by time. Each entry is an `Event`. In spite of its name, it's not a single thing, but everything that happens at the same point in time. There are two kinds of things in it:

- **Value changes**: a net gets a new value.
- **Generators**: a `simulate` method continues from its last `yield`.

The main loop is very simple: take the first `Event` from the `timeline`, set the time to what it says, call its `trigger` method, and start over. It ends when there are no more events. If nothing happens for a million nanoseconds, there's no event for that either, so waiting doesn't cost anything.

# What yield and <<= do

Every module has a `simulate` method, because it inherits one from `Module`. But that one is empty: it returns immediately, and the simulator never hears from the module again. In most designs, only the primitives and the test-benches have something to do in a simulation. All the other modules are just a way to organize them.

At the start, the simulator calls all of these methods. (Many primitives have a faster way, which we'll get to [later](#compiled-functions).) If there's a `yield` in the method, Python returns a generator object. The simulator runs each of them up to the first `yield`, and looks at what it gets from there (`_process_yield`):

- For a number, the generator goes into the `Event` at that time.
- For a net, it's added to the `listeners` of its `sim_state`. If the net changes, all its listeners are moved to the current `Event`, and the list is empty again. This is why you have to `yield` the same net over and over in a loop.

`<<=` is the same operator as in a `body`, but it can't create a connection anymore. `Context.current()` tells it that there's a simulation going on, so it only adds a value change to the current `Event`. All the other operators look at the context as well: in a `simulate` method, `self.a + 1` is an addition of two values, and not a new gate.

A new value has to get through `validate_sim_value` of the [type](types.md#values-in-simulation) first. Then it's compared with the old one. If it's the same, that's the end of it, and nobody is woken up. This is important for speed: usually, most of the things that are calculated don't change.

There's a special object for everything that has a clock. `EdgeTrigger` lets you wait for a single edge of a net. It needs a tuple, even if it's the only thing that you're waiting for:

```python
class Toggle(si.Module):
    clk = si.ClkPort()
    y = si.Output(si.logic)

    def body(self):
        pass

    def simulate(self):
        rising_edge = si.utils.EdgeTrigger(self.clk, si.EdgeType.Positive)
        self.y <<= 0
        while True:
            yield (rising_edge, )
            if self.clk.get_sim_edge() is si.EdgeType.Positive:
                self.y <<= not self.y.sim_value
```

You still have to check the edge, because the generator is also called if the clock changes from or to an unknown value. Create the `EdgeTrigger` only once, before the loop: the simulator remembers every one of them.

# The order matters

Let's look at a small problem. We have two primitives, and `Sum` prints a line every time it has something to do:

```python
class AddOne(si.Module):
    a = si.Input()
    y = si.Output(si.Unsigned(8))

    def body(self):
        pass

    def simulate(self):
        while True:
            yield self.a
            a = self.a.sim_value
            self.y <<= None if a is None else (a + 1) % 256

    def is_combinational(self):
        return True

class Sum(si.Module):
    a = si.Input()
    b = si.Input()
    y = si.Output(si.Unsigned(8))

    def body(self):
        pass

    def simulate(self, simulator):
        while True:
            yield self.a, self.b
            a, b = self.a.sim_value, self.b.sim_value
            simulator.log(f"{a} + {b}")
            self.y <<= None if a is None or b is None else (a + b) % 256

    def is_combinational(self):
        return True

class Shortcut(si.Module):
    value = si.Input(si.Unsigned(8))
    result = si.Output()

    def body(self):
        self.result <<= Sum(self.value, AddOne(self.value))

    def simulate(self):
        self.value <<= 1
        yield 10
        self.value <<= 5
        yield 10

si.Build.simulation(Shortcut, False)
```

```text
    0:0 1 + 2
   10:0 5 + 6
```

`value` goes to both modules, so if it changes, both of them have to run. If `Sum` went first, it would use the old output of `AddOne`. Then, `AddOne` would run and change its output, and `Sum` would have to run again. The result would be right in the end, but it takes longer, and there's a wrong value for a moment. In a large design, it gets a lot worse. These strings of change get very long.

This is what the [ranks](names.md#ranks) are for. `AddOne` has rank 1, and `Sum` has rank 2, as it needs the output of `AddOne`. If the lower ranks always go first, all the inputs of a module have their final value by the time it runs, and everything runs only once.

The ranks depend on `is_combinational`, and nobody checks if that's true. So let's see what happens if the modules say that they aren't:

```python
class SlowAddOne(AddOne):
    def is_combinational(self):
        return False

class SlowSum(Sum):
    def is_combinational(self):
        return False

class SlowShortcut(Shortcut):
    def body(self):
        self.result <<= SlowSum(self.value, SlowAddOne(self.value))

si.Build.simulation(SlowShortcut, False)
```

```text
    0:0 1 + None
    0:1 1 + 2
   10:1 5 + 2
   10:2 5 + 6
```

Now everything has rank 0, and `Sum` runs twice every time. At 10, it calculates `5 + 2` first, and that's wrong. The result is still right in the end, but we've lost more than some time: nothing would find a combinational loop through these modules. If such a loop never settles, time stands still, and the values change forever. The simulator gives up after 10,000 rounds (`max_deltas`) at the same point in time, and raises an exception with the names of the nets that are still changing.

So if you forget `is_combinational` in a primitive, you won't get an error. It just gets slower, and you lose the check for loops.

# What happens at the same time

The numbers in front of the messages are the time and the *delta*. `Event.trigger` works in rounds, and the delta is the number of the round:

1. Apply the value changes that are already there. Everything that listens to these nets has to run now.
2. Take the lowest rank that has something to do. Run all of its generators, and *then* apply the value changes that they've made. This gives the higher ranks more work.
3. Repeat that until there's nothing left in the higher ranks.
4. If something in rank 0 was woken up on the way, or if somebody has yielded 0, the round is over, and the next one starts with these. If not, we're done with this point in time.

Look at the second step again: the values only change after *all* generators of the same rank have run. It's the reason for the rule that an assignment has no effect until the next `yield`. It's also what makes registers work:

```python
class Shift(si.Module):
    clk = si.ClkPort()
    a = si.Input(si.Unsigned(4))
    first = si.Output()
    second = si.Output()

    def body(self):
        self.first <<= si.Reg(self.a)
        self.second <<= si.Reg(self.first)

    def simulate(self):
        self.clk <<= 0
        self.a <<= 7
        for _ in range(2):
            yield 5
            self.clk <<= 1
            yield 0
            print("With the edge:", self.first.sim_value, self.second.sim_value)
            yield 5
            print("Later:", self.first.sim_value, self.second.sim_value)
            self.clk <<= 0

si.Build.simulation(Shift, False)
```

```text
With the edge: None None
Later: 7 None
With the edge: 7 None
Later: 7 7
```

All the registers have rank 0, so at a clock edge, they all run in the same round. Each of them sees the value that the others had before the edge, no matter which one goes first. The test-bench is in rank 0 as well. After `yield 0`, it runs in the same round as the registers, so it also sees what they see: the values before the edge.

The generators within the same rank run in the order in which they were added. It doesn't matter for the values, but if two test-benches print something at the same time, or use the same Python list, the result has to be the same every time. That's why the simulator keeps them in an `OrderedSet`: a normal `set` is sorted by the addresses of the objects, and those can be different each time you run Python. Still, it's better not to depend on one of them being first. If you change your design, the order can change as well.

A combinational module in the path of a clock isn't a problem. It runs in the same round in which the clock changes, so the registers behind it don't wake up any later than the others.

There's one thing that could get in the way. During elaboration, a net is sometimes split up with a `TrivialAdaptor`, a module that does nothing, only because the generated code needs two names. In simulation, a second net would be an additional step for no reason. So the simulator lets both nets share the same `sim_state` (`_merge_buffered_nets`), and the adaptor isn't simulated at all.

# Unknown values and edges

At the beginning, all nets are unknown. That's a value like any other one, `None`, and it's up to the modules what they make of it. If you write a primitive, think about it: `None + 1` is an exception in Python. And don't return `None` too easily either. `and_gate` knows that the result is 0 if a single one of its inputs is 0, and a register with an unknown enable still has a known value if its input is the same as what it already stores.

Registers have one more reason for an unknown value. `get_sim_edge` tells if a net has changed in this very round. If the input of a register changes together with its clock, we can't know which value a real one would store, so it stores `None`. This doesn't happen between two registers: the output of the first one only changes at the end of the round, and by then, the second one is done.

# Compiled functions

Generators are nice to write, but they are slow. Every time a gate has to run, the simulator has to continue the generator, add it to the lists of its inputs again, collect its assignment, check it and apply it. Compared to that, a single addition is nothing.

That's why primitives can describe their outputs as Python expressions:

```python
class FastSum(Sum):
    def get_sim_expressions(self, value_of):
        return {self.y: f"({value_of(self.a)} + {value_of(self.b)}) % 256"}

class FastShortcut(Shortcut):
    def body(self):
        self.result <<= FastSum(self.value, AddOne(self.value))

    def simulate(self):
        yield from super().simulate()
        print("The result is", self.result.sim_value)

si.Build.simulation(FastShortcut, False)
```

```text
The result is 11
```

The messages are gone, which shows that `simulate` wasn't used. `sim_compiler.py` has made this function out of the expression:

<!-- not run -->
```python
def create(get_unknown_sim_value, s0, s1, port0, s_out0, validate0):
  def run(now, delta):
    v0 = s0.value
    v1 = s1.value
    if v0 is None or v1 is None:
        out = validate0(get_unknown_sim_value(port0), port0)
    else:
        out = (v0 + v1) % 256
    if out != s_out0.value:
        if out is not None and not (type(out) is int and 0 <= out <= 255): out = validate0(out, port0)
        s_out0.change_value(out, now, delta)
  return run
```

It reads the values from the `sim_state` of the inputs (`s0` and `s1`), calculates the result, and changes the output right away. There's no generator and no list of value changes. It never has to start listening again either: these functions stay in `compiled_listeners` of their inputs for the whole simulation.

But didn't we just say that values must only change after the whole rank has run? For registers, yes. But two *combinational* modules with the same rank can't depend on each other, so it makes no difference if the change comes a bit earlier. It gets difficult in rank 0, though. A combinational module can end up there if nothing drives its inputs, and it would be among the registers. So compiled functions have a rank of at least 0.5, and run after them.

The source code only has names such as `s0` in it, and the objects are passed to `create`. So all the sums with two inputs and the same range have the same source, and it only has to be compiled once. This matters, because creating a function takes a lot longer than calling it.

## Who uses it

A module doesn't have to do anything else. If it has `get_sim_expressions`, and if all its ports are suitable, the expressions are used. Inputs have to be integers or enums, outputs have to be integers, and nothing can be a composite. Otherwise, `simulate` is used, so you need both methods if your primitive has to work with every type.

An expression isn't used with an unknown input. `get_unknown_sim_value` is called instead, and it returns `None` unless you override it. `and_gate` does, because of the 0.

What if somebody derives a class from `FastSum`, and overrides `simulate`? The expression would still be there, but it describes the old behavior. That's why the simulator checks which class has defined what: if `simulate` was overridden later than `get_sim_expressions`, the expressions are ignored. If your `simulate` calls other methods that could be overridden as well, list them in `sim_expressions_describe`.

## Registers

Registers have a method of their own, `_get_clocked_sim_expressions`. Their functions don't change the outputs, they only add to the list of value changes, because for them, the order matters. There's another trick: all the registers with the same clock and the same edge are called from a single generator (`_run_clocked_modules`). So a clock edge doesn't wake up a thousand generators, but only one, which calls a thousand functions.

It starts with an underscore because it's not meant for your own modules, at least not yet.

## Who still yields?

Almost nobody. Nearly all the gates, selectors and slices have expressions, and so do the registers. Constants don't need any: they set their value once at the beginning, and that's it. So in a typical design, almost everything takes the fast path, and the test-bench is the only one that yields.

There are a few exceptions, which still have a generator:

- memories and latches
- everything with fractional bits, and gates and selectors that work on a whole composite
- conversions between composites and numbers, and conversions to enums
- `AssertOnClk`, `AssertAlways`, and the sources and sinks for testing streams

How much is that? In the tests for the FIFOs and the other buffers, it's about 5% of all the primitives. If your simulation is slow, it's a good idea to look for these first, and for primitives of your own that only have a `simulate` method.

## Two versions of the truth

This is a lot of work for the same result. Is it worth it? In a small test with 60 registers and the logic around them, the compiled simulation took a sixth of the time.

The price is that every gate describes its behavior twice, and together with the generated code, that's three times. With `compiled=False`, the simulator uses the `simulate` methods of all the modules that have one. That's useful if you want to set a breakpoint, and it makes it easy to test if both versions do the same:

```python
with si.Netlist().elaborate() as netlist:
    FastShortcut()
netlist.simulate(False, compiled=False)
```

```text
    0:0 1 + 2
   10:0 5 + 6
The result is 11
```

`test_sim_compiler.py` does this for the modules in Silicon, and `test_verilog_semantics.py` compares them with the generated code. If you add a primitive, add it there as well.

# Waveforms

Before the simulation starts, `dump_signals` decides which nets go into the VCD file. It uses the names from the [symbol tables](names.md#symbol-tables). If a net has several names, they share a single variable in the file. After that, every change of such a net is written by `record_change`.

The type has a say in this as well: `vcd_type` is the kind of the variable, and `convert_to_vcd_type` turns a value into something that the file format understands. That's how an enum shows up with the names of its values.

The changes are written to the file after every point in time. If the simulation ends with an exception, or if you stop it, the file has everything up to that point.
