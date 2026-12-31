# Types

In the [previous chapter](nets.md) we've seen how nets connect the modules of a design. Now it's time to look at what these nets carry: every one of them has a type, and in many cases, you don't even have to say which one.

# Net types

Each net or `XNet` carries a piece of information from the driver to the sink(s). This piece of information is in the end encoded as a binary number on a set of physical wires, but logically, it's just a value. What values are permitted and what are not needs to be specified though. The mechanism for doing so is to assign a 'type' to each net.

These types are described by classes that inherit from the `NetType` baseclass. Every net and `XNet` has exactly one type. This is not to say that type-conversions can't happen, just that such type-conversions break the nets into pieces that indeed share the same type.

In fact, we've come across net types already: all of our input and output ports have their type specified. Those are the `logic` references in the `Input` and `Output` constructs. `logic` in this case simply means a binary value. True or False, 0 or 1. In the physical world, they will be implemented by a single wire; in the generated Verilog RTL, they will be described as 'logic' signals. Silicon uses the same name as Verilog to make the concept familiar.

This of course is just the most primitive type there is and Silicon has a rich set of additional types to work with.

## Signed and Unsigned numbers

The next most important `NetType` is a number. This is a very rich concept and it will take a while to get completely familiar with it.

Let's start simple though. There are two helpers that create familiar types: N-bit integers. These can come in either the unsigned or the (two's complement) signed form. Not surprisingly, they are called `Unsigned` and `Signed`.

They are very close to Verilog and VHDL vectors.

Let's look at another example:

```python
class VectorAdder(si.Module):
    in_a = si.Input(si.Unsigned(8))
    in_b = si.Input(si.Unsigned(8))
    in_c = si.Input(si.logic)
    out_r = si.Output(si.Unsigned(8))
    out_c = si.Output(si.logic)

    def body(self):
        full_result = si.Wire(si.Unsigned(9))

        full_result <<= self.in_a + self.in_b + self.in_c
        self.out_r <<= full_result[7:0]
        self.out_c <<= full_result[8]
```

You see here a vector version of our simple adder. Instead of dealing with single-bit inputs, both 'a' and 'b' are 8-bit integers now. The output is also 8 bits wide. Of course we still have our carry-in and carry-out signals, which are just single-bit wires.

The body also changed. For one, we are using the `+` operator. We also create a result wire, which is 9 bits wide. That of course is the case: adding two 8-bit numbers and a carry produces a 9-bit result. Then, we split this result into two parts, binding the low 8 bits to `out_r` and the MSB to `out_c`.

We can also generate RTL from this and convince ourselves that it does what we expect it to do:

```verilog
////////////////////////////////////////////////////////////////////////////////
// VectorAdder
////////////////////////////////////////////////////////////////////////////////
module VectorAdder (
        input logic [7:0] in_a,
        input logic [7:0] in_b,
        input logic in_c,
        output logic [7:0] out_r,
        output logic out_c
);

        logic [8:0] full_result;

        assign full_result = in_a + in_b + 9'b0 + in_c;
        assign out_r = full_result[7:0];
        assign out_c = full_result[8];

endmodule
```

> Side-bar: There is one weird thing in here, which is the `+ 9'b0` part. While it is not absolutely necessary in this particular instance, Verilog has some really crazy automatic type-conversion rules that can result in an unexpected truncation of the results. This 'trick' forces the Verilog compiler to create 9-bit results.

Numbers are a much richer subject than just `logic`, `Signed` and `Unsigned`, but we'll come back to them in the [next chapter](numbers.md). There are types for [enums](selects.md) as well, and even for [groups of nets](composites.md). For now, let's move on.

# Type determination and propagation

Let's look at our `VectorAdder` a bit closer. There is something rather unsettling happening here and you might have already caught it. Let's re-write the code using explicit instantiation to bring it to the fore:

```python
class VectorAdder(si.Module):
    in_a = si.Input(si.Unsigned(8))
    in_b = si.Input(si.Unsigned(8))
    in_c = si.Input(si.logic)
    out_r = si.Output(si.Unsigned(8))
    out_c = si.Output(si.logic)

    def body(self):
        full_result = si.Wire(si.Unsigned(9))

        full_result <<= si.sum_gate(
            si.sum_gate(self.in_a, self.in_b),
            self.in_c
        )
        self.out_r <<= full_result[7:0]
        self.out_c <<= full_result[8]
```

Notice how we've replaced the '+' operators with an explicit `sum_gate` module. That's the only change and it reflects what the operators do under the hood.

The unsettling part is that we use the same `sum_gate` for inputs of different sizes, and never tell it about any of them.

Now, let's assume you want to declare your own `sum_gate` module. How would you go about it?

<!-- not run -->
```python
class sum_gate(si.Module):
    in_a = si.Input(???)
    ...
```

What would you need to put in as the type of your input ports? You could put in `si.Unsigned(8)`, but that doesn't even work here: the first `sum_gate` adds two 8-bit numbers, but the second one gets the 9-bit result of the first.

The answer is in Silicon's ability to deduce net-types and propagate them through the design. This facility is not infallible: there are cases when you have to help it along (we'll see that later on) but for the vast majority of uses, it 'just works'.

We start by declaring the ports in the following fashion:

```python
class sum_gate(si.Module):
    in_a = si.Input()
    in_b = si.Input()
    result = si.Output()

    def body(self):
        self.result <<= self.in_a + self.in_b
```

Notice that we didn't put any type in the construction arguments. This tells Silicon that we don't wish to assign a type to these ports at this point. A sum_gate module can be instantiated nevertheless and its ports bound. When they are bound (rather, the inputs are bound), their type must match the type of the net they are bound to. Remember, we've started by stating that every net must have one and only one type. So if a port is bound to a net, it must also have the same type. Silicon simply gives any such untyped port the type of the bound net. Easy.

How about the output though? The way this works is that once all inputs have their types assigned, the `body` of the *instance* can be evaluated. During evaluation the same type-assignment process occurs recursively. Eventually we arrive at primitive instances, that know how to figure out their output type from their inputs. They assign types to their output. At this point we can start climbing up the hierarchy, propagating the types from these outputs to nets in the encompassing modules. Eventually this process results in the driver of our `sum_gate.result` port to have an assigned type and Silicon can propagate this type to the output port.

The actual process is a bit more involved but follows the same logic. As long as there are no loops in the data-flow graph, the process is going to succeed. If there are loops, you have to help it along. In some other edge-cases (involving much more complex types) it falls on its face and you have to give it some hints.

Let's look at an example of a loop where you have to help: a counter. The type of the next value depends on the type of the current one, which in turn depends on the type of the next one. There's nothing in this module to get Silicon started:

<!-- error: Can't determine net types for: -->
```python
class Counter(si.Module):
    clk = si.ClkPort()
    value = si.Output()

    def body(self):
        count = si.Wire()
        count <<= si.Reg((count + 1)[3:0])
        self.value <<= count
```

It gives up and tells you which nets it couldn't find a type for. One type anywhere in the loop is enough to fix that:

```python
class Counter(si.Module):
    clk = si.ClkPort()
    value = si.Output()

    def body(self):
        count = si.Wire(si.Unsigned(4))
        count <<= si.Reg((count + 1)[3:0])
        self.value <<= count
```

Notice that the output still doesn't need one.

All of this might sound very complex, but the end result is very simple: in many, many cases, you don't even have to declare types of nets (or wires or ports) and Silicon will figure it out for you. Of course top-level entities need their inputs defined, but even in our `VectorAdder`, we can leave out the type information for our outputs:

```python
class VectorAdder(si.Module):
    in_a = si.Input(si.Unsigned(8))
    in_b = si.Input(si.Unsigned(8))
    in_c = si.Input(si.logic)
    out_r = si.Output()
    out_c = si.Output()

    def body(self):
        full_result = si.Wire(si.Unsigned(9))

        full_result <<= self.in_a + self.in_b + self.in_c
        self.out_r <<= full_result[7:0]
        self.out_c <<= full_result[8]
```

# Cheap generics

This concept of type propagation allows for a very powerful design paradigm: in a very real sense, modules with typeless ports are generic modules. They can be used with varying input and output types and - in many cases - they just work. For instance, one can create a simple ALU:

```python
class Alu(si.Module):
    in_a = si.Input()
    in_b = si.Input()
    operation = si.Input(si.Unsigned(2))
    result = si.Output()

    def body(self):
        width = max(self.in_a.get_num_bits(), self.in_b.get_num_bits())

        self.result <<= si.Select(
            self.operation,
            (self.in_a + self.in_b)[width-1:0],
            self.in_a & self.in_b,
            self.in_a | self.in_b,
            self.in_a ^ self.in_b
        )
```

The `Select` is a multiplexer: it returns the first value if `operation` is 0, the second one if it's 1 and so on.

The interesting part is the calculation of `width`. This is plain old Python code, using Python's own `max` function on plain old integers. We can do this, because by the time Silicon calls `body`, the inputs are all bound and their types are known. So we can simply ask them how many bits they have, and use the answer to describe the rest of the module.

How many bits does our ALU have then? As many as we need. Even in the same design:

```python
class TwoAlus(si.Module):
    byte_a = si.Input(si.Unsigned(8))
    byte_b = si.Input(si.Unsigned(8))
    word_a = si.Input(si.Unsigned(32))
    word_b = si.Input(si.Unsigned(32))
    operation = si.Input(si.Unsigned(2))
    byte_result = si.Output()
    word_result = si.Output()

    def body(self):
        self.byte_result <<= Alu(self.byte_a, self.byte_b, self.operation)
        self.word_result <<= Alu(self.word_a, self.word_b, self.operation)
```

Verilog would need a parameter for this, and somebody to set it right in every instance. Here, the width simply follows from what the ALU is connected to.

That's nice, but Verilog doesn't know about any of this, so how does the generated code look?

```verilog
module TwoAlus (
	input logic [7:0] byte_a,
	input logic [7:0] byte_b,
	input logic [31:0] word_a,
	input logic [31:0] word_b,
	input logic [1:0] operation,
	output logic [7:0] byte_result,
	output logic [31:0] word_result
);

	Alu u (
		.in_a(byte_a),
		.in_b(byte_b),
		.operation(operation),
		.result(byte_result)
	);

	Alu_2 u1 (
		.in_a(word_a),
		.in_b(word_b),
		.operation(operation),
		.result(word_result)
	);

endmodule
```

Silicon has generated two modules from our single `Alu` class: `Alu` for the 8-bit version, and `Alu_2` for the 32-bit one. Here's the latter:

```verilog
module Alu_2 (
	input logic [31:0] in_a,
	input logic [31:0] in_b,
	input logic [1:0] operation,
	output logic [31:0] result
);

	logic [32:0] u_output_port;

	always @(*) begin
		unique case (operation)
			2'd0: result = u_output_port[31:0];
			2'd1: result = in_a & in_b;
			2'd2: result = in_a | in_b;
			2'd3: result = in_a ^ in_b;
			default: result = 32'hx;
		endcase
	end

	assign u_output_port = in_a + in_b + 33'b0;
endmodule
```

If we added another 8-bit ALU to the design, it would use the same `Alu` module as the first one. You only get a new module if there's something different in it.

There's a price to pay for all this flexibility: an `Alu` can't be the top level of a design, because there's nothing around it to provide the missing types. If you try, Silicon tells you which inputs need one. The solution is what we did above: wrap it into a module that has a type for every input.

# Summary

There was a lot to unpack here, so let's recap what's worth remembering:

1. Every net has exactly one type, which determines the values it can have.
2. Silicon can figure out most of the types. The inputs of the top level always need one, and so does at least one net in every loop.
3. When `body` is called, the types of all the inputs are known. This is what makes a module generic, without any special syntax for it.
