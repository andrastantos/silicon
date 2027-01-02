# Generating code

The netlist is complete: everything has a type and a name. Now we have to turn it into SystemVerilog. The [overview](overview.md#generation) has explained the main idea already: there's no central code generator. Every object writes its own part, and the back-end helps with the things that they have in common.

This chapter is about how these parts become a readable file. Most of the effort goes into one question: how do you get a single line for `(a + b) >> 1`, if it's described as two modules? The second one is harder than it looks: how do you make sure that this line means the same thing in Verilog?

# From the netlist to a file

`Netlist.generate` doesn't do a lot itself:

1. It calls `start_generation` of the back-end. This decides the names of the modules and the enums, and clears everything that the back-end remembers from the last time.
2. It asks for the list of files, with the types and the modules that go into each of them (`generate_order`). At the moment, everything goes into a single file.
3. It calls `generate` for all the types. Most of them have nothing to say, but enums need a definition.
4. It calls `generate` for a single instance of each [variant](names.md#variants), starting with the top level.

Not all modules are generated. A `sum_gate` is a module as well, but you'll never see it in a file. That's because a module only gets its turn if somebody has asked for it. At first, only the top level is in `back_end.modules_to_generate`. When a module generates its code, it adds the sub-modules that it needs an instance of. The ones that it could *inline* don't get on the list.

# A module of its own, or a part of another one

Let's see what the difference is. The parity of a number tells if the number of ones in it is odd. That's an XOR of all the bits, so we don't need anything new for it:

```python
class GateSender(si.Module):
    data = si.Input(si.Unsigned(8))
    key = si.Input(si.Unsigned(8))
    send = si.Input(si.logic)
    line = si.Output()

    def body(self):
        mixed = si.Wire(si.Unsigned(8))
        mixed <<= self.data ^ self.key
        self.line <<= si.xor_gate(*mixed) & self.send
```

```verilog
	assign mixed = data ^ key;
	assign line = (mixed[0] ^ mixed[1] ^ mixed[2] ^ mixed[3] ^ mixed[4] ^ mixed[5] ^ mixed[6] ^ mixed[7]) & send;
```

(The `Wire` is there because we can only go through the bits of a net if its type is known, and the type of `data ^ key` isn't known [inside of `body`](elaboration.md).)

That's correct, and in a real design, we would leave it at that. But nobody would write it like this in Verilog, because there's a *reduction operator* that does the same thing for all the bits of a number: `^mixed`. Silicon never generates that on its own. If we want to have it, we have to write a [primitive](elaboration.md#primitives-where-the-recursion-ends). This one is small enough to see everything that matters for generating code:

```python
class Parity(si.Module):
    value = si.Input()
    parity = si.Output(si.logic)

    def body(self):
        pass

    def simulate(self):
        while True:
            yield self.value
            value = self.value.sim_value
            self.parity <<= None if value is None else value.bit_count() & 1

    def generate(self, netlist, back_end):
        return self.generate_module_header(back_end) + "\n\tassign parity = ^value;\nendmodule"

    def is_combinational(self):
        return True

class Sender(si.Module):
    data = si.Input(si.Unsigned(8))
    key = si.Input(si.Unsigned(8))
    send = si.Input(si.logic)
    line = si.Output()

    def body(self):
        self.line <<= Parity(self.data ^ self.key) & self.send
```

This one has a `generate` method, so it becomes a module, and there's an instance of it:

```verilog
	logic u1_parity;

	assign line = u1_parity & send;

	Parity u1 (
		.value(data ^ key),
		.parity(u1_parity)
	);
```

It works, but it's a lot of text for a single character. If the primitive has a `get_inline_block` instead, it can be a part of the code around it:

```python
class InlineParity(si.Module):
    value = si.Input()
    parity = si.Output(si.logic)

    def body(self):
        pass

    def simulate(self):
        while True:
            yield self.value
            value = self.value.sim_value
            self.parity <<= None if value is None else value.bit_count() & 1

    def get_inline_block(self, back_end, target_namespace):
        precedence = back_end.get_operator_precedence("^", back_end.UNARY)
        value, _ = self.value.get_rhs_expression(back_end, target_namespace, None, precedence)
        yield si.InlineExpression(self.parity, f"^{value}", precedence)

    def is_combinational(self):
        return True

class ShortSender(si.Module):
    data = si.Input(si.Unsigned(8))
    key = si.Input(si.Unsigned(8))
    send = si.Input(si.logic)
    line = si.Output()

    def body(self):
        self.line <<= InlineParity(self.data ^ self.key) & self.send
```

```verilog
	assign line = ^(data ^ key) & send;
```

There are three modules in this line: the two gates and the `InlineParity`.

`target_namespace` is the module that the code goes into. It's necessary because a net can have different names in different modules. `get_inline_block` is a generator, and yields one of these for its outputs:

| Class              | What it is                                                                                             |
|--------------------|--------------------------------------------------------------------------------------------------------|
| `InlineExpression` | an expression without an assignment. Others can use it in their own expressions. Most gates do this     |
| `InlineStatement`  | complete code, such as the `always_ff` of a `Reg`, the `case` of a large `Select`, or an assertion     |
| `InlineComposite`  | a collection of the other two, for the members of a composite                                          |

If it yields nothing, the module can't be inlined. That's what the normal `Module` does.

# What a module writes

A module with a `body` doesn't need to have its own `generate`, the one in `Module` works for all of them. It goes through its sub-modules, and collects the code in several pieces:

1. the header with the ports
2. the declarations of the nets
3. the inlined code
4. the instances
5. assignments for additional names of the same net

They are in this order in the file, but the declarations are the last ones to be created. Why? Because we only know at the end which nets need one.

Let's follow `data ^ key` in the example. When it's the turn of the gate, it yields an `InlineExpression`. Its output has no name of its own, so nothing is written. The expression is only stored, together with the net. Later, `InlineParity` calls `get_rhs_expression` for its input, and gets `data ^ key` back. If we had given it a name, the same call would return that name, and there would be an assignment as well:

```python
class NamedSender(si.Module):
    data = si.Input(si.Unsigned(8))
    key = si.Input(si.Unsigned(8))
    send = si.Input(si.logic)
    line = si.Output()

    def body(self):
        mixed = self.data ^ self.key
        self.line <<= InlineParity(mixed) & self.send
```

```verilog
	logic [7:0] mixed;

	assign mixed = data ^ key;
	assign line = ^mixed & send;
```

All of this is in the `NetState` of the back-end: the expression, the name that has the assignment, and the names that somebody has used. There's one for each net in each module.

You can force a name by passing `allow_expression=False` to `get_rhs_expression`. Slices do this, because Verilog has no syntax for a slice of an expression. So the net gets a name and a declaration, even if the name is generated.

The same thing happens if somebody asks for an expression that's not there yet. This makes the order of the sub-modules important. They are sorted by when their outputs are used, and not by when they were created (see `order_sub_module`). That's only for the sake of readable code: if the order isn't perfect, you get an additional net with a name like `u3_output_port`, but the result is still right.

# Parentheses

An expression is a string, so you can't see its structure anymore. If you want to multiply something by `a + b`, you need parentheses, but for `a[3]`, you don't. That's why expressions always travel together with their *precedence*, which is a number from the table in the SystemVerilog standard. The lower the number, the stronger the operator.

If you ask for the expression of an input, you can say what you want to do with it: `InlineParity` passes the precedence of its `^` to `get_rhs_expression`. What it gets back depends on the net:

- In `ShortSender`, the net has no name, so the answer is the expression. The XOR of two operands is weaker than the reduction operator, so it comes with parentheses: `(data ^ key)`.
- In `NamedSender`, the same net is called `mixed`, and the answer is only this name. There's no operator in it, so it never needs parentheses.

# The width of an expression

Now to the hard part. What's wrong with this, if `a` has four bits?

```systemverilog
logic [3:0] average;
assign average = (a + a) >> 1;
```

The sum needs five bits. But in Verilog, the width of an operation isn't only decided by its operands. It depends on everything around it, up to the left side of the assignment. Here, all of that has four bits, so the addition does too. The carry is lost, and the average of 12 and 12 is 4.

In Silicon, every intermediate result has a type, and it must never be truncated. So we have to write the code in a way that Verilog comes to the same conclusion:

```python
class Widths(si.Module):
    a = si.Input(si.Unsigned(4))
    wide = si.Input(si.Unsigned(8))
    negative = si.Input(si.Signed(4))
    average = si.Output()
    inverted = si.Output()
    mixed = si.Output()

    def body(self):
        self.average <<= (self.a + self.a) >> 1
        self.inverted <<= ~self.a + self.wide
        self.mixed <<= self.negative + self.a
```

```verilog
	assign average = a + a + 5'b0 >> 1'h1;
	assign inverted = { ~ a} + wide;
	assign mixed = negative + $signed({1'b0, a});
```

Each of these has a reason:

- **The expression would be too narrow.** That's the example from above. Adding a zero with the right width makes the whole operation wide enough. If the sum had a name, it wouldn't be necessary: the assignment to a net with five bits has the same effect.
- **The expression would be too wide.** Without the curly braces, Verilog would extend `a` to the width of `wide` *before* inverting it. The upper bits would all be 1. Everything inside of curly braces is calculated at its own width.
- **The signs are different.** If a single operand is unsigned, Verilog treats all of them as unsigned, and negative numbers turn into large positive ones. So the unsigned operand is made signed, with an additional 0 at the front to make sure that it stays positive.

To get this right, an `InlineExpression` can have two more parameters: the width and the sign that *Verilog* sees if it looks at the expression on its own. `XNet.get_rhs_expression` compares them with the type, and corrects the difference. They are optional, and the default is that Verilog agrees with the type. This is true for our parity: a reduction operator always has a single bit, and its operand is calculated at its own width.

If you write a primitive with several operands, use `get_operand_expression` in `gates.py` for them instead of `get_rhs_expression`. It takes the width and the sign of the whole operation, and does all of the above for you. And if the exact width of your result matters, have a look at `has_exact_width`.

None of these are theoretical: if you leave out any of the three corrections, a Verilog simulator gives you wrong numbers. This is the part of Silicon where it's the easiest to make a mistake, and the hardest to see it. Don't trust your eyes, run the generated code in a Verilog simulator with all the combinations of narrow, wide, signed and unsigned operands.

# The back-end

The back-end is passed to every method in this chapter. There's one for each of the synthesis tools, and all of them are derived from `SystemVerilog`, which has the default for everything.

They have two ways to change the code. The first one is a set of switches, such as `support_always_ff`, `support_unique_case`, `support_asserts` or `support_enum`. The primitives ask them before they write something that not every tool understands. You can set these for any back-end:

```python
def generate(top_class, back_end_class, **switches):
    back_end = back_end_class(si.StrStream())
    for name, value in switches.items():
        setattr(back_end, name, value)
    with si.Netlist().elaborate() as netlist:
        top_class()
    netlist.generate(back_end)
    return str(back_end.stream_class)

class Stage(si.Module):
    clk = si.ClkPort()
    a = si.Input(si.Unsigned(4))
    y = si.Output()

    def body(self):
        delayed = si.Reg(self.a).mark("mark_fanout", limit=10)
        self.y <<= delayed

print([line.strip() for line in generate(Stage, si.SystemVerilog, support_always_ff=False).splitlines() if "delayed" in line])
```

```text
['logic [3:0] delayed;', 'always @(posedge clk) delayed <= a;', 'assign y = delayed;']
```

The second one are the *marks*, which the user guide explains in the chapter about [synthesis tools](../guide/rtl.md#synthesis-tools). A mark says something about the purpose of a net or an instance. During generation, the method of the back-end with the same name is called, and it returns the attributes. If there's no such method, nothing happens. The back-end above has never heard of `mark_fanout`, so here's one that has:

```python
class FanoutSystemVerilog(si.SystemVerilog):
    def mark_fanout(self, net, limit):
        return {"max_fanout": limit}

print([line.strip() for line in generate(Stage, FanoutSystemVerilog).splitlines() if "delayed" in line])
```

```text
['(* max_fanout = 10 *) logic [3:0] delayed;', 'always_ff @(posedge clk) delayed <= a;', 'assign y = delayed;']
```

So if you want to support a new tool, all you need is a class like this, with the marks and the switches that it needs.

It's important that the netlist doesn't change during generation. Everything that we learn on the way belongs to the back-end, for example in a `NetState`. Otherwise, you couldn't generate code for two different tools from the same netlist.
