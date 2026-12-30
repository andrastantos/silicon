# Ports, wires and nets

In the [previous chapter](introduction.md) we familiarized ourselves with `Module`s, one of the key concepts in Silicon. We've talked about various ways of instantiating sub-modules, building a hierarchy of them, even looked at RTL generation and simulation briefly.

However, we've skipped over the other big part of any digital design, the connection between the various module instances: the wires that create the connectivity and the ports that allow us to differentiate the various ways modules can be connected together. In this chapter we will fill that hole.

# Creating nets

Modules have ports. Ports can be inputs or outputs; no bidirectional ports are supported in Silicon. Modules are instantiated in a hierarchy, and their ports are connected to one another as well.

The most natural way to create ports - and the one we've seen in the previous chapter already - is to add class attributes to the module. Let's pick up from our last example in the previous chapter:

```python
class FullAdder(si.Module):
    in_a = si.Input(si.logic)
    in_b = si.Input(si.logic)
    in_c = si.Input(si.logic)
    out_r = si.Output(si.logic)
    out_c = si.Output(si.logic)

    def body(self):
        xor1 = si.xor_gate()
        xor2 = si.xor_gate()
        and1 = si.and_gate()
        and2 = si.and_gate()
        and3 = si.and_gate()
        or1 = si.or_gate()

        xor1.input_port_0 <<= self.in_a
        xor1.input_port_1 <<= self.in_b
        xor2.input_port_0 <<= xor1.output_port
        xor2.input_port_1 <<= self.in_c
        self.out_r <<= xor2.output_port

        and1.input_port_0 <<= self.in_a
        and1.input_port_1 <<= self.in_b
        and2.input_port_0 <<= self.in_b
        and2.input_port_1 <<= self.in_c
        and3.input_port_0 <<= self.in_c
        and3.input_port_1 <<= self.in_a
        or1.input_port_0 <<= and1.output_port
        or1.input_port_1 <<= and2.output_port
        or1.input_port_2 <<= and3.output_port

        self.out_c <<= or1.output_port
```

Here, you see three input and two output port declarations.

Connecting ports together is called 'binding'. This is chiefly achieved by the `<<=` operator. You can see a lot of them here as well. If ports are bound to one another, they form a net. Each net can have at most a single driver, or source, but can have any number of sinks.

For instance, this line of our code created a single net:

<!-- not run -->
```python
xor1.input_port_0 <<= self.in_a
```

We can also explicitly create nets in our design, using instances of the `Wire` class. To keep it short, let's go back to the version with the expressions:

```python
class FullAdder(si.Module):
    in_a = si.Input(si.logic)
    in_b = si.Input(si.logic)
    in_c = si.Input(si.logic)
    out_r = si.Output(si.logic)
    out_c = si.Output(si.logic)

    def body(self):
        xor2_result = si.Wire()

        xor2_result <<= self.in_a ^ self.in_b ^ self.in_c
        self.out_r <<= xor2_result
        self.out_c <<= (self.in_a & self.in_b) | (self.in_b & self.in_c) | (self.in_c & self.in_a)
```

It is important to note though that you don't have to do this: the code we've started with is perfectly functional, even though it didn't define a single net. That doesn't mean those nets didn't get created, just that they are created implicitly. Or, to turn it around, all we did with the creation of the `xor2_result` object was to give a name to the otherwise already existing net. We can check that by looking at the generated code:

```verilog
////////////////////////////////////////////////////////////////////////////////
// FullAdder
////////////////////////////////////////////////////////////////////////////////
module FullAdder (
        input logic in_a,
        input logic in_b,
        input logic in_c,
        output logic out_r,
        output logic out_c
);

        logic xor2_result;

        assign xor2_result = in_a ^ in_b ^ in_c;
        assign out_c = in_a & in_b | in_b & in_c | in_c & in_a;

        assign out_r = xor2_result;
endmodule
```

Really, the change is only the naming of that net.

Nets exist strictly within a single level in the module instantiation hierarchy. This means that they are driven either by an input of the enclosing module or by an output of a submodule. Sinks can be outputs of the enclosing module or inputs of submodules.

Of course nets (through the module hierarchy) form larger constructs. For instance, a net driven by an input of the enclosing module will have a driver in the module one level up in the hierarchy. Nets that are connected together and form the same physical connectivity tree are called `XNet`s. Just like nets, `XNet`s can have only one driver and as many sinks as necessary, but they can also have 'pass-through' nodes in them; these are module ports that establish the connectivity between the nets that make up the `XNet`.

# Nets in a hierarchy

Let's see how this looks in practice, and build our full adder out of two half adders:

```python
class HalfAdder(si.Module):
    a = si.Input(si.logic)
    b = si.Input(si.logic)
    s = si.Output(si.logic)
    c = si.Output(si.logic)

    def body(self):
        self.s <<= self.a ^ self.b
        self.c <<= self.a & self.b

class FullAdder(si.Module):
    in_a = si.Input(si.logic)
    in_b = si.Input(si.logic)
    in_c = si.Input(si.logic)
    out_r = si.Output(si.logic)
    out_c = si.Output(si.logic)

    def body(self):
        ha1 = HalfAdder()
        ha2 = HalfAdder()

        ha1.a <<= self.in_a
        ha1.b <<= self.in_b
        ha2.a <<= ha1.s
        ha2.b <<= self.in_c
        self.out_r <<= ha2.s
        self.out_c <<= ha1.c | ha2.c
```

The two instances show up in the generated code the way you'd expect:

```verilog
	HalfAdder ha1 (
		.a(in_a),
		.b(in_b),
		.s(ha1_s),
		.c(ha1_c)
	);

	HalfAdder ha2 (
		.a(ha1_s),
		.b(in_c),
		.s(out_r),
		.c(ha2_c)
	);
```

Now, let's follow the sum of the first half adder, `ha1.s`, to see the difference between a net and an `XNet`:

1. It starts inside `ha1`, at the output of an `xor_gate`. A net connects that to the port `s`.
2. In `FullAdder`, another net connects `ha1.s` to `ha2.a`. That's the one that's called `ha1_s` in the generated code.
3. Inside `ha2`, a third net connects the port `a` to the inputs of the gates.

That's three nets, one for each module they go through, but electrically, it's all the same wire: a single `XNet`. The driver is the `xor_gate`, the sinks are the gates in `ha2`, and the ports `s` and `a` are the 'pass-through' nodes on the way.

In most cases, you don't have to think about any of this. It helps to know the term though, because you'll come across it in Silicon's documentation and code.

# Three ways to connect a module

We've bound the ports of the half adders one by one. Usually, there's a shorter way: just call the module with its inputs, as if it were a function. We've done that with the gates in the introduction already, but it works for our own modules too:

```python
class FullAdder(si.Module):
    in_a = si.Input(si.logic)
    in_b = si.Input(si.logic)
    in_c = si.Input(si.logic)
    out_r = si.Output(si.logic)
    out_c = si.Output(si.logic)

    def body(self):
        s1, c1 = HalfAdder(self.in_a, self.in_b)
        s2, c2 = HalfAdder(s1, b=self.in_c)

        self.out_r <<= s2
        self.out_c <<= c1 | c2
```

You can see two ways of doing it here:

- **By position:** the values are bound to the inputs in the order of their declaration.
- **By name:** `b=self.in_c` binds that specific input. You can mix the two, as long as the ones with a name come last. That's a rule of Python, not of Silicon.

What you get back is the output of the module, or, if there are several of them, a tuple with all the outputs, again in the order of their declaration.

This is also the thing to watch out for: **a call with arguments returns the outputs, a call without any returns the instance.** If you need the instance itself, for example to get to its outputs by name, use the third way, the one we've started with: create it with an empty pair of parentheses and bind the ports one by one.

This gets a bit more refined once we get to generic modules, but it's a good enough rule for now.

Which one's the best? For something small, with a few obvious inputs, a call by position is the easiest to read. If there are a lot of ports, it's safer to use their names.

# One driver, no more, no less

We've seen that a net can't have more than a single driver. If you try to add a second one, Silicon doesn't let you:

<!-- error: is already bound to -->
```python
class TwoDrivers(si.Module):
    in_a = si.Input(si.logic)
    in_b = si.Input(si.logic)
    result = si.Output(si.logic)

    def body(self):
        self.result <<= self.in_a
        self.result <<= self.in_b
```

If you come from a programming background, this might be surprising. `<<=` looks like an assignment, so shouldn't the second one simply win? It isn't an assignment though: it connects two things, and here you'd be connecting two outputs together. If you want to choose between them, you need a multiplexer.

What about a net without a driver? This is where **you have to be careful**, because Silicon doesn't complain. In the example below, we forgot to connect one of the inputs of our half adder:

```python
class Forgetful(si.Module):
    in_a = si.Input(si.logic)
    result = si.Output(si.logic)
    carry = si.Output(si.logic)

    def body(self):
        ha = HalfAdder()
        ha.a <<= self.in_a
        self.result <<= ha.s
        self.carry <<= ha.c
```

This generates a net that nobody drives:

```verilog
	logic ha_b;

	HalfAdder ha (
		.a(in_a),
		.b(ha_b),
		.s(result),
		.c(carry)
	);
```

In simulation, the value of `ha.b` is unknown, and so is `result`. This is usually the way you'll find out: if a value is unknown for no apparent reason, look for an input or a wire that isn't connected.

# What's in a name

Did you notice that the nets and the instances in the generated code have the same names as the variables in Python? Silicon goes to great lengths to find out what you called something, because this is what makes the generated code readable:

- **Ports** keep their name.
- **Wires and instances** are named after the variable they are assigned to. It doesn't matter if that's a local variable, such as `ha1`, or an attribute, such as `self.ha1`.
- **Expressions** get a wire if there's a variable for them.
- **Everything else** gets a generated name, such as `u` or `u1_output_port`, if it needs one at all.

So if you want to find something in the generated code or in a waveform, give it a name:

```python
class Parity(si.Module):
    in_a = si.Input(si.logic)
    in_b = si.Input(si.logic)
    in_c = si.Input(si.logic)
    result = si.Output(si.logic)

    def body(self):
        partial = self.in_a ^ self.in_b
        self.result <<= partial ^ self.in_c
```

```verilog
	logic partial;

	assign partial = in_a ^ in_b;
	assign result = partial ^ in_c;
```

There are some names that you can't use, because they mean something in Verilog or VHDL. Silicon reserves the keywords of both languages, so there are some that you might not expect if you only know one of them. `out` is an especially tempting name for an output:

<!-- error: uses reserved name as port definition out -->
```python
class Buffer(si.Module):
    a = si.Input(si.logic)
    out = si.Output(si.logic)

    def body(self):
        self.out <<= self.a
```

The same goes for the attributes of a module, such as `self.out = si.Wire()`. Local variables are more forgiving: a wire called `reg` simply becomes `reg_1` in the generated code.

Finally, an instance can have only one name. If you assign it to two variables, Silicon can't know which one you'd like to see in the generated code, so it's an error.

# Summary

1. Binding ports to one another creates nets. You can create them explicitly as well, using `Wire`, but that's mostly just a way of giving them a name.
2. A net can have only a single driver, but any number of sinks. A second driver is an error, but a missing one isn't.
3. Nets live on a single level of the hierarchy. The ones that are connected through the ports of modules form an `XNet`.
4. If you call a module with its inputs, you get its outputs. If you call it without any, you get the instance.
5. The names of your variables end up in the generated code, so choose them well.

We haven't talked about what these nets carry yet. That's what the [next chapter](types.md) is about.
