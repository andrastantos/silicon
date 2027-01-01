# Elaboration

The [overview](overview.md#elaboration) has the short version of what happens between `class Average(si.Module)` and the finished netlist. This chapter has the long one, for the first half of it: how modules are created, what `<<=` really does, and how every net finds its type. Names and XNets have a chapter of their own.

We'll use this little helper to elaborate something and get the top level back:

```python
def elaborate(top_class):
    with si.Netlist().elaborate():
        top = top_class()
    return top
```

# Creating a module

This is the module that we'll create. Its input has no type, so it works with any number. The `print` is there to show us when `body` is called, and what the type of the input is by then:

```python
class Double(si.Module):
    value = si.Input()
    result = si.Output()

    def body(self):
        print("Double has a", self.value.get_net_type().__name__)
        self.result <<= self.value + self.value
```

An instance of it goes through two stages. When you write `Double()` in the `body` of another module, you get an object with ports, which can be connected. Its own `body` is called a lot later, once it's known what the ports are connected to.

The first stage is in `Module.__init__`. It creates the `_impl` object, and that does the following:

1. **Register the instance** in the netlist, and as a sub-module of the module whose `body` is running at the moment. The netlist has a stack for that: see `set_current_scope` and `get_current_scope`. An instance without a parent is the top level.
2. **Find the caller**, by walking up the stack until it finds a function that isn't part of Silicon. That's where the file name and the line number in the error messages come from.
3. **Create the ports.** The ones in the class are shared by all the instances, so every instance gets a copy. This is done by `deepcopy`, which means that the `__init__` of these ports is *not* called. If you add something to a port that every instance needs, it belongs in `_init_phase2`.
4. **Call `construct`** with the parameters of a generic module. `construct` can create more ports.
5. **Look for something to connect to**, if there are ports such as `ClkPort`. It only takes a note of it, because you could still connect the port to something else. At the end of `body`, `auto_bind` makes the connection if nobody else did.

This is why you can't use the `__init__` of a module for your own purposes, and why there's `construct`.

## Modules that look like functions

There's some magic in `Module.__new__`:

- `si.and_gate()` returns a module.
- `si.and_gate(a, b)` returns its *output*.

Python allows `__new__` to return anything it likes. If there are arguments, it creates the module, calls it with these arguments, and returns the result of that. Calling a module connects its inputs, in the order they were declared. If there are several outputs, they are returned as a tuple.

Generic modules don't do this, because their arguments are the parameters. So these need a second pair of parentheses. If there was a generic module `Gain`, with the factor as its parameter, it would be `Gain(3)(sample)`: the first pair creates the instance, the second one connects it.

# Attributes and ports

`Module` overrides both `__getattr__` and `__setattr__`, because attributes of modules are more than just attributes. If you set one, it depends on the situation what happens. There's a method in `Module.Impl` for each:

| When                                | Method                     | Setting an attribute…                                       |
|-------------------------------------|----------------------------|-------------------------------------------------------------|
| during `construct`                  | `_setattr__construction`   | can create a port                                           |
| during `body`                       | `_setattr__elaboration`    | can add a wire or a normal attribute, but not a port        |
| everywhere else, before simulation  | `_setattr__normal`         | can only change existing attributes, and not ports          |

The last one can be a surprise, but it catches a very common mistake. Say, `double` is an instance of `Double`, and you write `double.valeu = self.value`. In normal Python, that would create a new attribute, and nobody would notice. In Silicon, it's an error.

`__getattr__` is only called if an attribute doesn't exist. It gives the module a chance to create a port with that name, by calling `create_named_port_callback`. This is how `Select` and `Memory` can have ports that depend on how they're used.

That's only possible until the `body` of the instance is called. From then on, its interface is *frozen*.

# Connections

`self.y <<= self.a` is an interesting statement. Python turns it into this:

<!-- not run -->
```python
self.y = self.y.__ilshift__(self.a)
```

So there's a read, a call and an assignment. We're only interested in the call, but we have to deal with the other two as well. `__ilshift__` returns the same port it was called on, so the assignment doesn't change anything. This is the very first thing that `__setattr__` checks.

(This is also why `getattr(self, name) <<= x` is not valid in Python: it can't assign to the result of a function.)

The call ends up in `Junction.set_source`, which does two things:

- It turns the right side into a junction, if it isn't one already (`convert_to_junction` in `utils.py`). For a constant, that's the output of a new `ConstantModule`.
- It stores the connection in both of its ends: the sink knows its source, and the source knows its sinks.

Ports also check the direction here. What's allowed depends on which side we're on: an input can only be driven from the outside, an output only from the inside. That's why connections remember their *scope*, the module that made the connection.

That's all. In particular, nobody looks at the types.

## Slices

What happens with `self.y[7:4] <<= self.a[3:0]`? There's a slice on both sides, but they have nothing in common. On the right side, it's a part of a net. On the left side, it's an assignment to a part of a net. But both of them call `__getitem__`, and at that point, there's no way to know which one it is.

So `__getitem__` returns something that can be both: a `UniSlicer` (`member_access.py`). It remembers the net and the index, and waits for what happens next:

- If it's used as a source, it's converted into a junction. That creates a `Slice` module, and returns its output.
- If it's the target of `<<=`, it tells the net that it has a *partial source*.

The partial sources are collected until `body` is done. Then, `resolve_multiple_sources` creates a single `PhiSlice` module, which has all the pieces as inputs, and the whole net as its output. In compilers, a 'phi' is the place where several possible values of a variable come together. This is where the name comes from.

```python
class Swap(si.Module):
    value = si.Input(si.Unsigned(8))
    result = si.Output(si.Unsigned(8))

    def body(self):
        upper = self.value[7:4]
        print("A slice is a", type(upper).__name__)
        self.result[3:0] <<= upper
        self.result[7:4] <<= self.value[3:0]

print([type(module).__name__ for module in elaborate(Swap).get_sub_modules()])
```

```text
A slice is a UniSlicer
['Slice', 'Slice', 'PhiSlice']
```

There's one exception: a single element of an `Array` that has a type already is not a `UniSlicer`, but the junction of the element itself.

## Slices of slices

Slices can follow each other: `a[7:4][3:2][1]`. Every index is relative to the slice in front of it. `a[7:4]` has the bits 3 to 0, so `[3:2]` is the upper half of that: bits 7 and 6 of `a`. The `[1]` at the end is the upper one of these two, so the whole thing is a complicated way to say `a[7]`. Something like `a[3:2][3]` is an error, because `a[3:2]` has no bit 3.

Python calls `__getitem__` three times, from left to right. Each of them returns a `UniSlicer`, whose parent is the previous one:

```diagram
a  <--  UniSlicer [7:4]  <--  UniSlicer [3:2]  <--  UniSlicer [1]
```

What we have in our hands is the last one. From here, the two sides go different ways:

**On the right side**, the last `UniSlicer` is converted into a junction. It creates a `Slice` with its own index, and uses its parent as the input. That's a `UniSlicer` as well, so it has to be converted first, and so on. We end up with a chain of three modules, each of them with a single index:

```diagram
a  -->  Slice [7:4]  -->  Slice [3:2]  -->  Slice [1]  -->
```

Nobody has to understand what the three indices mean together. Once the type of `a` is known, the first `Slice` can find out what it does and what the type of its output is, then the second one, and then the third. They don't even need to be indices of the same kind of thing: the first one can select an element of an `Array`, and the second one a bit of that element.

**On the left side**, a chain of modules wouldn't work, because all the pieces have to come together in a single place. So the last `UniSlicer` doesn't create anything. Its `set_partial_source` puts its own index at the front of a list, and calls the same method of its parent. That does the same, until the call arrives at `a` itself. By then, the list has all the indices, from left to right. This is the *key chain*: `a` stores it as a single partial source, together with the source.

The `PhiSlice` gets the key chains of all the partial sources. The type decides what to do with them: a `Number` applies the indices one after the other, and finds out that `[7:4][3:2][1]` is bit 7. This is also where it's checked that every bit has exactly one source.

Here are both of them at once:

```python
class TopBit(si.Module):
    value = si.Input(si.Unsigned(8))
    result = si.Output(si.Unsigned(8))

    def body(self):
        self.result[7:4][3:2][1] <<= self.value[7:4][3:2][1]
        self.result[6:0] <<= "7'd0"

for module in elaborate(TopBit).get_sub_modules():
    if type(module).__name__ == "Slice":
        print("Slice:", module.key)
    if type(module).__name__ == "PhiSlice":
        for key_chain in module.key_chains:
            print("PhiSlice input:", [key for key, _ in key_chain])
```

```text
Slice: slice(7, 4, None)
Slice: slice(3, 2, None)
Slice: 1
PhiSlice input: [slice(7, 4, None), slice(3, 2, None), 1]
PhiSlice input: [slice(6, 0, None)]
```

In Python, `slice(7, 4, None)` is what `__getitem__` gets for `[7:4]`. Three modules on the right side, but only one input with three indices on the left.

If you wonder about the assignment that's a part of `<<=`: for slices, it goes to the `__setitem__` of the second `UniSlicer`. There's nothing left to do at this point, so `__ilshift__` returns a special object, `IgnoreMeAfterIlShift`, and `__setitem__` does nothing if it gets that. For anything else, it raises an exception, because somebody wrote `=` instead of `<<=`.

If `a` is an `Array`, there's one more step, because every element is a junction of its own. `resolve_multiple_sources` uses as many of the indices as it needs to find the element, and hands over the rest of the key chain to that. If nothing is left of the chain, it was a normal assignment to the whole element.

# Calling body

With all of that in place, `Module.Impl._elaborate` can call `body`. It's a normal function call, with two things around it: the tracer collects the names, and the netlist knows that this module is the current scope.

Two things are worth knowing about the sub-modules that it creates:

- **Their order changes.** At first, they're in `_unordered_sub_modules`. Once somebody uses an output of a module, it moves to `_sub_modules`. So at the end, the modules are in the order in which their outputs were used, and not in the order in which they were created. This is only for the sake of the generated code: if a value is calculated before it's used, the code needs fewer wires.
- **They are not complete.** All of them have been created, but none of their bodies has been called.

After that, there's some cleaning up to do:

- The pieces of partial assignments are put together, as we've seen.
- Ports such as `ClkPort` are connected, if they aren't yet.
- Wires without any connection are removed, with a warning.

# Finding the types

This is where it gets interesting. We have a bucket of sub-modules and connections, and we know the types of our own inputs. Everything else has to be found out. This is the loop, without the details:

1. Pass on the types: if the source of a junction has a type, and the junction itself doesn't, it gets the type of the source. Repeat this until nothing changes anymore.
2. Find the sub-modules where all the inputs have a type. Call `_elaborate` for each of them. That calls its `body`, does all of this for its own sub-modules, and so on. When it returns, all of its outputs have a type.
3. If there was at least one sub-module called, start again.

If there's no sub-module left, we're done. If there is, but none of them has all of its types, we're stuck.

Here's how that looks in practice, with two instances of the `Double` from above. They are in the wrong order on purpose:

```python
class Quadruple(si.Module):
    value = si.Input(si.Unsigned(4))
    result = si.Output()

    def body(self):
        second = Double()
        first = Double()
        first.value <<= self.value
        second.value <<= first.result
        self.result <<= second.result
        print("Quadruple is done, the result is a", self.result.get_net_type())

top = elaborate(Quadruple)
print("Now it's a", top.result.get_net_type().__name__)
```

```text
Quadruple is done, the result is a None
Double has a Unsigned(4)
Double has a Number(0...30)
Now it's a Number(0...60)
```

`second` had to wait, because its input depends on the output of `first`.

## Primitives: where the recursion ends

If you look at it from a distance, elaboration is a recursion down the design hierarchy: to elaborate a module, all of its sub-modules have to be elaborated, and for those, all of theirs. This can only come to an end if there are modules that don't have any sub-modules. These are the *primitives*: gates, registers, selectors, slices, constants, adaptors, memories.

A normal module doesn't have to know much about itself. Its `body` says what it's made of, and everything else follows from that: the types of its outputs, how it behaves in simulation, and what its code looks like. A primitive isn't made of anything, so there's nothing that these could follow from. It has to answer all of these questions on its own:

| Question                                                | Normal module                | Primitive                                                    |
|---------------------------------------------------------|------------------------------|--------------------------------------------------------------|
| How do the types of the outputs depend on the inputs?   | follows from the sub-modules | `body` calls `set_net_type`                                  |
| What does it do in simulation?                          | follows from the sub-modules | `simulate`, or `get_sim_expressions` for speed               |
| What does its code look like?                           | follows from the sub-modules | `generate`, or `get_inline_block` if it should be inlined    |
| Is there a path from its inputs to its outputs?         | follows from the sub-modules | `is_combinational`                                           |

The last one is there for the ranks and for finding combinational loops. The default is `False`.

This example counts the ones in a number:

```python
class CountOnes(si.Module):
    value = si.Input()
    count = si.Output()

    def body(self):
        self.count.set_net_type(si.Number(min_val=0, max_val=self.value.get_num_bits()))

    def simulate(self):
        while True:
            yield self.value
            value = self.value.sim_value
            if value is None:
                self.count <<= None
            else:
                # Python has no limit for the number of bits, so a negative number would have an infinite number of ones
                self.count <<= (value % 2 ** self.value.get_num_bits()).bit_count()

    def generate(self, netlist, back_end):
        return self.generate_module_header(back_end) + "\n\tassign count = $countones(value);\nendmodule"

    def is_combinational(self):
        return True
```

There's a `body` here as well, but it doesn't create anything. By the time it's called, the type of the input is known, so it can work out the range of the result: a number with five bits has five ones at most. That's the contribution of a primitive to finding the types. In a normal module, types are only passed on. All the *new* ones come from a primitive, or from somebody who wrote them down.

Now it can be used like any other module, and its result has the right type:

```python
class CountSwitches(si.Module):
    switches = si.Input(si.Unsigned(5))
    how_many = si.Output()

    def body(self):
        self.how_many <<= CountOnes(self.switches)

    def simulate(self):
        self.switches <<= 0b10110
        yield 1
        print("Switches that are on:", self.how_many.sim_value)

print(elaborate(CountSwitches).how_many.get_net_type().__name__)
si.Build.simulation(CountSwitches, False)
```

```text
Number(0...5)
Switches that are on: 3
```

```verilog
	assign count = $countones(value);
```

Nothing checks if `simulate` and `generate` describe the same thing. If you add a primitive, you need a test that does.

Almost everything in `gates.py` and `primitives.py` follows this pattern. There's a third kind, somewhere in the middle: `Slice` and `DelayedAdaptor` have to wait for a type before they know which primitive is the right one. They create that in their `body`, and then pass on its code as if it was their own.

## When a junction gets its type

`set_net_type` does something unusual: it replaces the class of the junction.

```python
print(type(Quadruple.value).__name__)
print(type(Double.value).__name__)
print(issubclass(type(Quadruple.value), si.InputPort))
```

```text
Unsigned(4).InputPort
None.InputPort
True
```

The new class is derived from the class of the port *and* gets what the type has to offer. This is how `self.pixel.r` or your own methods in a `Struct` can work. It's also the reason why they don't work before the type is known.

A junction only ever gets a type once. If it has to be a different one, you need an adaptor.

## When type propagation gets stuck

The classic example is a counter:

<!-- error: Can't determine net types for -->
```python
class Counter(si.Module):
    clk = si.ClkPort()
    count = si.Output()

    def body(self):
        self.count <<= si.Reg(si.increment(self.count))

elaborate(Counter)
```

The type of `count` depends on the register, which depends on `increment`, which depends on `count`. None of them can go first. And there's nothing that Silicon could work out here: the result of `increment` has the same type as its input, so *every* number type would be a valid solution. Only you know how far you want to count. Once you say so, there's a place to start from, and the rest follows:

```python
class Counter(si.Module):
    clk = si.ClkPort()
    count = si.Output(si.Unsigned(8))

    def body(self):
        self.count <<= si.Reg(si.increment(self.count))

elaborate(Counter)
```

```verilog
	always_ff @(posedge clk) count <= 8'(count + 8'h1);
```

With `self.count + 1` instead of `increment`, we'd have the opposite problem. The maximum of the result is always one higher than that of `count`, so *no* type is a valid solution. Without a type for `count`, you'd get the same error message as above, but adding one doesn't help: the error is just a different one, `Can't generate adaptor from Number(1...256) to Unsigned(8)`.

## Unconnected inputs

An input that isn't connected to anything would never get a type either. So there are special rules for optional ones:

- An input with a `default_value` is connected to a constant. This happens in the loop above, just before the types are checked.
- An input with `can_be_deleted`, and ports such as `RstPort`, don't count. If nobody drives them, they are left out of the generated code.

# Adaptors

So far, only the sink was missing a type. If both ends of a net have types, but they're not the same, Silicon needs to convert the types, if that's possible. It does so by inserting a module in between: an adaptor. It's the job of the types to come up with one (`adapt` in `utils.py`):

1. It asks the type of the sink first: can you convert *from* this? That's `adapt_from`.
2. If that raises an `AdaptTypeError`, it asks the type of the source: can you convert *to* this? That's `adapt_to`.
3. If neither of them can do it, it's an error.

Both methods have a parameter called `implicit`. It's `True` if nobody asked for a conversion, and it just happened to be needed for a connection. Only harmless conversions are allowed then. `si.explicit_adapt` sets it to `False`, and `si.cast` also sets `force`, which allows to lose bits.

```python
class Widen(si.Module):
    value = si.Input(si.Unsigned(4))
    result = si.Output(si.Signed(9))

    def body(self):
        self.result <<= self.value

print([type(module).__name__ for module in elaborate(Widen).get_sub_modules()])
```

```text
['SizeAdaptor']
```

```verilog
	assign result = $signed({1'b0, value});
```

There wasn't a single sub-module in our `body`, but there's one now. This is something to keep in mind: sub-modules can be added after `body` is done.

If you use `cast` or `explicit_adapt` in `body`, the type of the source is often not known yet. They leave a `DelayedAdaptor` there in this case. It does the same thing in its own `body`, and at that point, the types are known.

## Adaptors that do nothing

There's also a `TrivialAdaptor`. Its input and output have the same type, and it passes on the value as it is:

```python
class PassThrough(si.Module):
    value = si.Input(si.Unsigned(4))
    result = si.Output()

    def body(self):
        self.result <<= self.value

print([type(module).__name__ for module in elaborate(PassThrough).get_sub_modules()])
```

```text
['TrivialAdaptor']
```

Why would anyone need that? Because of the names. Without the adaptor, `value` and `result` would be the same net, and everybody who uses this module would see the two as one. In Verilog, they are two ports, and there must be an `assign` between them.

Silicon adds these where a net would otherwise go through the interface of a module more than once. The conditions are complicated, and the comments in `propagate_net_types` (`module.py`) have drawings to explain them.

# Debugging elaboration

If you're trying to find out why something goes wrong here, these can help:

- Silicon prints `Elaborating …` before it calls the `body` of a sub-module. The last one of these lines tells you where you are.
- `print(self.a)` in `body` shows the name of a net, the place where its module was created, and its type, if it has one.
- `self.a.get_source()` returns what drives the net. You can follow this until you get to something without a source.
- `get_sub_modules()` has a different result during `body`, after it, and at the end of elaboration.
