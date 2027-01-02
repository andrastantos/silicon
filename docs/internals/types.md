# Net types

We've seen how nets [get their types](elaboration.md#finding-the-types). But what is a type, and what does it have to know? This chapter takes a look at the types from the inside. At the end of it, you should be able to write one yourself. In fact, that's how we'll get there: we'll create a new type from scratch.

These are the helpers this time:

```python
def elaborate(top_class):
    with si.Netlist().elaborate() as netlist:
        top = top_class()
    return top

def names_of(*net_types):
    return ", ".join(net_type.__name__ for net_type in net_types)
```

# Types are classes

A net type is a Python class, derived from `NetType`. Nobody ever creates an instance of it in the usual sense. When a junction gets its type, the type becomes one of its [base classes](elaboration.md#when-a-junction-gets-its-type), and that's it. So almost everything in a type is a `@classmethod`: it's about the type, and not about a particular net.

For a `Struct`, you write the class yourself. But where's the class for `Unsigned(8)`? It's created when you ask for it. `Number` is a `NetTypeFactory`, which looks like a class, but returns another class when it's called. It also remembers what it has made before, so the same parameters always return the same one:

```python
byte = si.Unsigned(8)
print(byte.__name__, byte.length, byte.min_val, byte.max_val)
print(byte is si.Number(min_val=0, max_val=255))
```

```text
Unsigned(8) 8 0 255
True
```

This is important, because Silicon only ever asks if two types are the *same class*. It never looks inside to see if they are equivalent. If they are not the same, it needs an adaptor. The user guide has a [section](../guide/generics.md#generic-types) about how to write a factory, and about what happens without one.

There's a trap here. Always use `is` to compare types, and never `==`. The reason is that `==` means something else for nets, and every net is an instance of its type. So for types, it's disabled: it's an assertion as soon as the first module is created. Before that, it's always `False`, even if you compare a type with itself.

# What a type has to know

Silicon itself knows very little about types. Whenever it needs something, it asks the type. These are the questions:

| Question                                                 | Method or attribute                                        |
|----------------------------------------------------------|------------------------------------------------------------|
| How many bits does it have?                              | `get_num_bits`                                             |
| What's the type of the result of an operation?           | `result_type`                                              |
| How is an operation performed?                           | `__add__`, `__eq__` and so on, but only if it's special    |
| How can it be converted from and to other types?         | `adapt_from`, `adapt_to`                                   |
| What's the value after a reset, if nobody specified it?  | `get_default_sim_value`, `get_default_value`               |
| Is this value all right in simulation?                   | `validate_sim_value`                                       |
| What does it look like in the waveforms?                 | `vcd_type`, `convert_to_vcd_type`                          |
| How is it declared in the generated code?                | `generate_type_ref`, `generate_net_type_ref`               |
| How do you refer to a net in the generated code?         | `get_lhs_name`, `get_rhs_expression`                       |
| Does a new junction need anything special?               | `setup_junction`                                           |
| What happens if you put an index after it?               | `get_rhs_slicer`, `get_lhs_slicer`, and a few others       |

Most of these are in `NetType`, with a comment about what they have to return. Some of them have a default there that's good enough, the rest raise an exception. Let's see how this works in practice.

# A type of our own

Gray code is a different way to write numbers in binary: from one number to the next, only a single bit changes. That's very useful if you have to pass a counter to another [clock domain](../guide/streams.md#from-one-clock-to-another). But it's also dangerous, because it looks just like a number. If you add 1 to it, you get garbage. So it would be nice to have a type for it that doesn't let you do that.

To get a Gray code from a number, we need some hardware. This is a [primitive](elaboration.md#primitives-where-the-recursion-ends) like the one in the previous chapters. The only new thing is that it gets the type of its output as a parameter:

```python
class GrayEncoder(si.GenericModule):
    value = si.Input()
    gray = si.Output()

    def construct(self, gray_type):
        self.gray_type = gray_type

    def body(self):
        self.gray.set_net_type(self.gray_type)

    def simulate(self):
        while True:
            yield self.value
            value = self.value.sim_value
            self.gray <<= None if value is None else value ^ (value >> 1)

    def generate(self, netlist, back_end):
        return self.generate_module_header(back_end) + "\n\tassign gray = value ^ (value >> 1);\nendmodule"

    def is_combinational(self):
        return True
```

We'd also like to know if two codes are the same. This one is even simpler. Its body makes sure that we only compare things that can be compared:

```python
class GrayEquals(si.Module):
    a = si.Input()
    b = si.Input()
    equal = si.Output(si.logic)

    def body(self):
        if self.a.get_net_type() is not self.b.get_net_type():
            raise si.SyntaxErrorException("A Gray code can only be compared to another one with the same size")

    def simulate(self):
        while True:
            yield self.a, self.b
            self.equal <<= self.a == self.b

    def generate(self, netlist, back_end):
        return self.generate_module_header(back_end) + "\n\tassign equal = a == b;\nendmodule"

    def is_combinational(self):
        return True
```

And here's the type, all of it. We'll go through the interesting parts one by one:

```python
from silicon.exceptions import AdaptTypeError
from silicon.utils import Context

class GrayCode(si.NetType):
    # The size
    @classmethod
    def get_num_bits(cls):
        return cls.bits

    # Operations and conversions
    @classmethod
    def result_type(cls, net_types, operation):
        if operation == "SELECT" and all(net_type is cls for net_type in net_types):
            return cls
        return super().result_type(net_types, operation)

    def __eq__(self, other):
        if Context.current() == Context.elaboration:
            return GrayEquals(self, other)
        value = self.sim_value
        other_value = other.sim_value if si.is_junction_base(other) else other
        return None if value is None or other_value is None else int(value == other_value)

    @classmethod
    def adapt_from(cls, input, implicit, force, allow_memberwise_adapt):
        if Context.current() == Context.simulation:
            return input.sim_value if si.is_junction_base(input) else input
        input_type = input.get_net_type()
        if implicit or not si.is_number(input_type) or input_type.get_num_bits() != cls.bits:
            raise AdaptTypeError
        return GrayEncoder(cls)(input)

    # Simulation
    vcd_type = "wire"

    @classmethod
    def convert_to_vcd_type(cls, value):
        return "X" if value is None else value

    @classmethod
    def get_default_sim_value(cls):
        return 0

    # The generated code
    @classmethod
    def generate_type_ref(cls, back_end):
        return f"logic [{cls.bits - 1}:0]"

    @classmethod
    def generate_net_type_ref(cls, for_junction, back_end):
        return f"{for_junction.generate_junction_ref(back_end)} {cls.generate_type_ref(back_end)}"

    @classmethod
    def get_lhs_name(cls, for_junction, back_end, target_namespace, allow_implicit=True):
        xnet = target_namespace._impl.netlist.get_xnet_for_junction(for_junction)
        return xnet.get_lhs_name(target_namespace, back_end, allow_implicit=allow_implicit)

    @classmethod
    def get_rhs_expression(cls, for_junction, back_end, target_namespace, outer_precedence=None, allow_expression=True):
        xnet = target_namespace._impl.netlist.get_xnet_for_junction(for_junction)
        expression, precedence = xnet.get_rhs_expression(target_namespace, back_end, allow_expression)
        return back_end.wrap_expression(expression, precedence, outer_precedence)

class Gray(si.NetTypeFactory, net_type=GrayCode):
    @classmethod
    def construct(cls, net_type, bits):
        if net_type is not None:
            net_type.bits = bits
        return f"Gray_{bits}", bits
```

`GrayCode` has everything that's common, and `Gray(4)` is a new class that's derived from it, with `bits` set to 4. `Number` works the same way: everything that `Unsigned(8)` can do is in `Number.Instance`.

Silicon has never heard of Gray codes, but registers, selectors and ports can work with them now:

```python
class Position(si.Module):
    clk = si.ClkPort()
    hold = si.Input(si.logic)
    position = si.Input(si.Unsigned(4))
    code = si.Output()

    def body(self):
        new_code = Gray(4)(self.position)
        last_code = si.Reg(new_code)
        self.code <<= si.Select(self.hold, new_code, last_code)

    def simulate(self):
        self.hold <<= 0
        for position in range(5):
            self.position <<= position
            yield 1
            print(f"{position} is {self.code.sim_value:04b}")

print("The output is a", names_of(elaborate(Position).code.get_net_type()))
si.Build.simulation(Position, False)
```

```text
The output is a Gray_4
0 is 0000
1 is 0001
2 is 0011
3 is 0010
4 is 0110
```

```verilog
	always_ff @(posedge clk) last_code <= new_code;
	assign code = hold ? last_code : new_code;
```

# The result of an operation

`result_type` gets the types of the operands, and the name of the operation as a string. It returns the type of the result. There's not much to see in the one for Gray codes, so let's look at numbers first. This is where the rules for the width of a result are:

```python
small = si.Signed(4)
print(names_of(byte.result_type((byte, byte), "SUM"), byte.result_type((byte, small), "SELECT"), byte.result_type((byte, si.Unsigned(3)), "AND")))
```

```text
Number(0...510), Number(-8...255), Unsigned(3)
```

There's no concept of "the width of an addition is one more than that of its operands" anywhere. `Number` calculates the smallest and the largest possible result, and creates a type for that range. The number of bits follows from it.

Which type gets to decide, if the operands have different ones? It's the closest common base class of all of them (see `get_common_net_type` in `utils.py`). For two numbers, that's `Number.Instance`. For a number and a Gray code, it's `NetType`, and that's where the gate gives up. So you can't mix them, without having to do anything about it.

Back to our Gray code. The only operation that it allows is to select one of them. For everything else, we call the method in the base class, which raises an exception. This is the protection that we wanted:

<!-- error: No result type can be found -->
```python
class AddCodes(si.Module):
    code = si.Input(Gray(4))
    offset = si.Input(Gray(4))
    result = si.Output()

    def body(self):
        self.result <<= self.code + self.offset
```

# Performing an operation

`result_type` only says what comes out of an operation. But who does the work? Let's leave Gray codes aside for a moment, and see what happens when you add two *numbers*, `a + b`:

1. All junctions have the same operators, whatever their type is. They are in `port.py`. During elaboration, `+` creates a `sum_gate` from `gates.py`, and connects the operands to it. The types might not even be known at this point.
2. When they are, the `body` of the gate calls `result_type` to get the type of its output.
3. In simulation, the gate takes the `sim_value` of its inputs, and adds them.
4. For the generated code, it asks the types of its inputs for their `get_rhs_expression`, and puts a `+` in between.

So it's the gate that knows what an addition is, and not `Number`. All the operators work like this, and so do `Select` and the others in `primitives.py`.

What does this mean for a type that's not a number? There are three cases:

- **The operation makes no sense.** That's `+` for a Gray code. `result_type` raises an exception in step 2, so the gate never gets to do anything.
- **The gate does the right thing.** That's `Select`. It doesn't have to understand the values that it selects from, so it works with a Gray code as soon as `result_type` allows it.
- **The operation makes sense, but the gate can't do it.** That's `==` for a Gray code. Comparisons are made for numbers, and for Structs and Arrays, which are compared member by member. They don't even call `result_type`, because their result is always a single bit.

In the last case, the type has to bring its own operator. It's a normal Python operator, like the ones in a [`Struct`](../guide/composites.md#methods-and-operators) of the user guide. This is why there's an `__eq__` in `GrayCode`. Unlike almost everything else in there, it's not a `@classmethod`, because it's about a particular net. And it has [two meanings](overview.md#one-operator-two-meanings), as all operators do. During elaboration, it creates the hardware, a `GrayEquals`. In simulation, it compares the values.

In an ordinary class hierarchy, this wouldn't work. A junction is derived from both `Junction` and the type, in this order, so the `==` in `port.py` would always win. That's why `create_junction_type` looks for operators in the type, and puts them into the new class directly. If only the operand on the right has an operator of its own, the one on the left steps back, and lets that one do the job.

With that, we can find out if a position has changed. We didn't write a `!=`, but it's there as well: if a type only has a `==`, Silicon adds the opposite of it.

```python
class Movement(si.Module):
    clk = si.ClkPort()
    code = si.Input(Gray(4))
    moved = si.Output()

    def body(self):
        last_code = si.Reg(self.code)
        self.moved <<= self.code != last_code
```

```verilog
	GrayEquals u1 (
		.a(code),
		.b(last_code),
		.equal(u1_equal)
	);
```

Notice that `last_code` has no type yet when `!=` is called. It works anyway, because the type of `self.code` is known, and that's the one that gets asked. The other way around, `last_code != self.code` works too: `last_code` steps back, because `self.code` has an operator of its own.

What if neither of them has a type? Then Silicon can't know about our `==`, and creates the normal gate:

```python
class SlowMovement(si.Module):
    clk = si.ClkPort()
    code = si.Input(Gray(4))
    moved = si.Output()

    def body(self):
        new_code = si.Reg(self.code)
        last_code = si.Reg(new_code)
        self.moved <<= new_code != last_code
```

That's the wrong one, so it can't stay. The gate remembers its operands, and the operator that it was created for. When the types of its inputs are known, and before its `body` is called, Silicon asks for its `get_replacement`. If one of the types has its own version of the operator, the gate returns a function that does the operation again, this time with operands that have a type. `_replace_sub_module` in `module.py` calls it, removes the gate, and turns its output into a wire that's driven by the result. Nothing of the gate is left in the generated code:

```verilog
	GrayEquals u2 (
		.a(new_code),
		.b(last_code),
		.equal(u2_equal)
	);
```

The function is called in the scope of `SlowMovement`, and not inside of the gate. So if an operator has a `Reg` in it, that finds the `clk` of `SlowMovement`, the same way as if the operator was called in `body`.

There are a few limits to this:

- Even if the operator is called later, `body` still gets a net without a type. You can't use the members or the methods of the result.
- The result of a comparison has to be a single bit, because that's what the normal gate has promised already.
- If only one of the types is known, its operator is called right away, with an operand that has no type. Ours doesn't mind, it only connects it to a `GrayEquals`. But an operator that uses the members of the other operand gives an error. Waiting would solve that, but then the result would never have a type in `body`, even if it has one now.

In these cases, you need a `Wire` with a type. The user guide has more about this problem in the [gotchas](../guide/gotchas.md#the-type-of-a-net-isnt-always-known-in-body).

# Conversions

The chapter about elaboration has a section about [adaptors](elaboration.md#adaptors): `adapt_from` of the target is asked first, and if it raises an `AdaptTypeError`, `adapt_to` of the source gets a chance. Two methods are necessary, because one of the types usually doesn't know about the other. `Number` has never heard of `GrayCode`, so a conversion from a Gray code to a number would have to be in our `adapt_to`. We don't have one, so there's no such conversion.

The parameters decide how hard the type should try:

- `implicit` is set if nobody asked for a conversion, it's only needed because of an `<<=`. These must be safe. We refuse it, because you should see it in the code when a number becomes something else. Structs do the same.
- `force` means that it's all right to lose something. That's what `si.Unsigned(4)(wide)` or `cast` uses, while `explicit_adapt` doesn't.
- `allow_memberwise_adapt` is for composites. They can return a dictionary with a junction for each of their members, instead of a single one.

`adapt_from` is used in simulation as well, for every assignment in a `simulate` method. There, it has to convert a value. You can't create hardware anymore at that point, so this is a completely different job, and it's a bit unfortunate that it's in the same method. `Context.current()` tells which one it is.

If your type has implicit conversions, there's one more thing to look out for. Those adaptors are inserted after the types are propagated, and their `body` isn't called. So they have to set the types of their ports in `construct`. Our `GrayEncoder` doesn't do that, but it's only used for explicit conversions.

# Values in simulation

What's `sim_value`? It's whatever the type wants it to be. There's only one rule: `None` means unknown. For numbers, it's a plain `int` most of the time. Numbers with fractional bits and enums have a `NetValue`, an object that knows a bit more than just the bits.

`validate_sim_value` is called before a net gets a new value. It can change the value, or raise an exception. The one in `Number` checks the range. We don't have one, so the simulation would accept any number for a Gray code.

Simulation is slow enough as it is, so there are short-cuts for types that only ever use an `int`. That's what `has_int_sim_values` is about. It's a promise, and it's fine not to make it. Our type works without that as well, only slower.

# The generated code

These methods get the back-end as a parameter, just like the ones in modules. `generate_type_ref` is the type itself, such as `logic [3:0]`. `generate_net_type_ref` is the declaration of a port, which has the direction as well.

`get_lhs_name` and `get_rhs_expression` return what has to be on the left side and on the right side of an assignment. For types that are a single net, these simply ask the [XNet](names.md#which-name-is-the-best), which knows if it has a name, or if it's part of an expression. Composites can't do that, because they don't have an XNet. So `Struct` has its own version, that puts together the members.

If your type needs a definition of its own, as enums do, there's `generate` for that. The netlist collects the types by their `get_type_name`, so they only get a single definition, no matter how many nets use them.

# Members and indices

A `GrayCode` is a single thing. Composites have members, and each member is a junction with its own type. These are created in `setup_junction`, which is called when the junction gets its type. This is the only time when a type can add something to a single junction, instead of all of them. That's why `self.pixel.r` is there as soon as the type is known, but not a moment earlier.

Structs, Arrays and interfaces all come from `Composite`, in `composite.py`. It collects the members when the class is created, in the order that you wrote them. The first one has the lowest bits.

Indices are another matter. We've seen in the chapter about [elaboration](elaboration.md#slices) that `a[3]` creates a module, which only learns the type later. The type then provides another module, that does the real work. `Number.Accessor` is the one for reading, and `Number.Instance.PhiSlice` for writing. Our type doesn't have any of these, so you can't access the bits of a Gray code.

# From scratch, or from a Number?

There's another way to create a type: you can start with one that's almost right, and change what's different. Enums are like that. `EnumNet` is a `Number` with names for its values, so most of its code comes from there.

It's a lot less work, but you also get everything that a `Number` can do. `is_number` is true for an enum, so a `Number` accepts it without any questions, and you can even add two of them. For enums, that's how most languages work. For a Gray code, it's exactly what we wanted to avoid. So ask yourself if your type *is* a number, or if it only looks like one.
