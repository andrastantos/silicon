# Overview

Silicon is not a compiler. It never looks at the source code of your design. There's no parser, and no syntax tree. A design is a normal Python program, and while it runs, it creates a data structure: the *netlist*. Everything else is done with that.

```diagram
                                      +--> generation --> SystemVerilog
Python classes --> elaboration --> netlist
                                      +--> simulation --> VCD, printed messages
```

This has a few consequences that explain a lot of the code:

- Silicon only sees what your code *does*. It can't know about an `if` or a `for`, only about the modules that got created along the way.
- Everything that should have an effect must be something that Python lets us override. That's why it's `<<=` and not `=`.
- Python doesn't tell an object what the variable is called that it's assigned to. Silicon has to go to great lengths to find that out, because we want these names in the generated code.

This chapter follows a small design through all the steps. It doesn't go into the details, but it tells you where to find them.

# The example

```python
class Average(si.Module):
    clk = si.ClkPort()
    sample = si.Input(si.Unsigned(8))
    average = si.Output()

    def body(self):
        previous = si.Reg(self.sample)
        self.average <<= (self.sample + previous) >> 1
        print("The type of previous:", previous.get_net_type())
```

Most of the time, people use `si.Build.generate_rtl` or `si.Build.simulation`. These are only a few lines each (`build_utils.py`), and do the same as this:

```python
with si.Netlist().elaborate() as netlist:
    top = Average()
    print("Sub-modules in the with block:", len(top._impl.get_sub_modules()))

rtl = si.StrStream()
netlist.generate(si.SystemVerilog(rtl))
```

This is what it prints, without the lines that start with `Elaborating`:

```text
Sub-modules in the with block: 0
The type of previous: None
```

The order is a surprise, isn't it? Creating the top level doesn't call its `body`. That happens at the *end* of the `with` block. Until then, there's only a module with its ports. The other surprise is that `previous` has no type, even though it's obviously an 8-bit number. We'll get to both of these.

# The building blocks

There are only a few kinds of objects in a netlist:

- **Modules** (`module.py`). Everything that does something is a module: not only the ones that you write, but every addition, every register, every slice, and even the constants. There are no "expressions" in the netlist.
- **Junctions** (`port.py`). These are the ends of the connections: `Input`, `Output` and `Wire`. A junction knows its source, which is another junction, and its sinks. That's what `<<=` sets up.
- **Net types** (`net_type.py`, `number.py`, `composite.py`, `sil_enum.py`). These describe what a junction carries. Types are Python classes, and they are never instantiated: `Unsigned(8)` *is* the class. The same parameters always return the same class, so types can be compared with `is`.
- **XNets** (`netlist.py`). If you follow the connections through the hierarchy, you get all the junctions that are electrically the same. That's an XNet. It has one source at most, and can have different names in every module that it goes through.

The `Netlist` object holds all of these together.

If you look at a module in the debugger, you'll find most of the interesting things in its `_impl` attribute. The attributes of a module belong to the user, who can have a port called `parent` or `netlist`. So everything that Silicon needs for itself is in a separate object, of the class `Module.Impl`.

# One operator, two meanings

What does `a + b` do? That depends on when you ask:

- During *elaboration*, it creates a `sum_gate` module, connects `a` and `b` to its inputs, and returns its output.
- During *simulation*, it adds up the current values of `a` and `b`, and returns the result.

It's the same for `<<=`: it either makes a connection or schedules a change of the value.

This doesn't mean, however, that the `+` in your `body` does something else later on. `body` is *only* executed during elaboration, and `simulate` is *only* called during simulation. What it means is that code that looks the same does different things in these two places. The only code that can run in both is a function that you call from both: `average(a, b)` creates gates if `body` calls it, and calculates a number if `simulate` does.

There's a global stack that knows what we're doing at the moment (`Context` in `utils.py`), and almost every operator starts by asking `Context.current()`. If you add an operation, you'll have to think about both cases.

# Elaboration

Elaboration turns Python classes into a netlist. It starts when the `with` block ends (`Netlist._elaborate`), and it has two parts: first, every module gets its content, then the netlist is completed as a whole.

## The modules

`Module.Impl._elaborate` does the following, for the top level first:

1. **Call `body`.** This creates the sub-modules and the connections between them. In the example, there are four of them: a register, an adder, the constant 1, and a shifter. Their own `body` is not called yet.
2. **Find the names.** While `body` runs, `tracer.py` keeps an eye on it and collects its local variables. This is how the register's output gets the name `previous`.
3. **Clean up the connections.** If a wire is driven in several pieces (`a[3:0] <<= ...`), these are put together by a new module. Ports that connect themselves, such as `clk`, are connected now. Wires that nobody uses are removed.
4. **Find the types.** The types of the inputs are known, so they can be passed on to everything that they are connected to. As soon as all the inputs of a sub-module have a type, the sub-module is elaborated in the same way, starting from step 1. After that, the types of its outputs are known, so that others can have their turn, and so on.

Step 4 is the heart of it all. This is why you don't have to specify the width of everything. It's also the reason why `previous` didn't have a type: the register only found out what it stores after `body` was done. Types flow in one direction only, from the inputs to the outputs.

If there are sub-modules left at the end that never got all of their types, you'll get the infamous `Can't determine net types for` message.

If both ends of a connection have a type, and they are different, then Silicon inserts another module to convert the value: an *adaptor*. If that's not possible without losing something, it's an error.

Here's the result:

```python
for module in top._impl.get_sub_modules():
    print(type(module).__name__, "->", module.output_port.get_net_type().__name__)
```

```text
PosReg -> Unsigned(8)
sum_gate -> Number(0...510)
ConstantModule -> Number(1...1)
rshift_gate -> Unsigned(8)
```

## The netlist

Now that all the modules are there, `Netlist._elaborate` takes care of the things that need the whole design:

1. **XNets.** All the junctions are sorted into XNets. From now on, it's known what really drives an input, even if it's several levels up.
2. **Names.** Every scope has a symbol table (`sym_table.py`). What doesn't have a name yet gets one that's made up, and if two things have the same name, one of them gets a number.
3. **Ranks.** Everything that isn't combinational has rank 0. The rank of a combinational module is one higher than the highest rank among the modules that drive it. This is where combinational loops are found. The simulator also needs the ranks later.
4. **Variants.** Instances of the same class can share a Verilog module, but only if they really are the same: a generic module with different parameters or input types needs several ones. This step decides which instance uses which.

We can look at the results:

```python
for net in netlist.xnets:
    names = net.get_names(top)
    if net.get_source() is not None:
        print(names[0], "is driven by", type(net.get_source().get_parent_module()).__name__)

for rank, modules in enumerate(netlist.rank_list):
    print(rank, [type(module).__name__ for module in modules])
```

```text
clk is driven by Average
sample is driven by Average
previous is driven by PosReg
u1_output_port is driven by sum_gate
average is driven by rshift_gate
u3_output_port is driven by ConstantModule
0 ['Average', 'PosReg', 'ConstantModule']
1 ['sum_gate']
2 ['rshift_gate']
```

(Nets without a source are left out. These are the optional inputs of the register that nobody uses, such as its reset.)

`sample` and `clk` are driven by `Average` itself, because from the inside, an input port is a source. Names such as `u1_output_port` are made up. You won't see them in the generated code, unless there's no way around it.

The netlist is complete now. Generation and simulation don't change it, so you can do both, in any order and as often as you like.

# Generation

`Netlist.generate` goes through the variants, and asks each of them to generate its code. What it gets for our example is this:

```verilog
module Average (
	input logic clk,
	input logic [7:0] sample,
	output logic [7:0] average
);

	logic [7:0] previous;

	always_ff @(posedge clk) previous <= sample;
	assign average = sample + previous + 9'b0 >> 1'h1;

endmodule
```

Where did the four sub-modules go? They are *inlined*. If a module has a `get_inline_block` method that returns something, its code becomes a part of the module that it's in. All the gates, registers and selectors do this, otherwise the result would be unreadable.

Most inlined modules return an expression, such as `sample + previous`. The module that uses it can put this into its own expression, and that's how the whole calculation ended up in a single line. If the output has a name that you gave it, there's an assignment to that name instead. This is the main reason why names matter so much to Silicon.

Who knows how to write SystemVerilog? Almost everybody. There's no central code generator: every object generates its own part. The adder knows about `+`, the register about `always_ff`, a `Number` about `logic [7:0]`, and a `Module` about ports and instances. So if you want to change what the code of something looks like, you'll find it in the class of that thing, in methods with names such as `generate`, `generate_inline_expression` or `generate_type_ref`.

All of these methods get the *back-end* (`back_end.py`) as a parameter. It does the things that they have in common:

- It knows the rules of the language that everybody needs: reserved names, the precedence of operators, casts and attributes.
- It decides the names of modules and enums, and which file they go into.
- It knows the differences between synthesis tools. There's a back-end for each of them, such as `VivadoSystemVerilog`.
- It remembers everything that only matters during generation, for example which names were used. This is why the same netlist can be generated several times, for different tools.

The consequence is that a new synthesis tool only needs a new back-end, but a new language is a lot of work. Many of these methods start with `assert back_end.language == "SystemVerilog"`, and all the ones that write code themselves would have to learn the new language. There's a `VHDL` class in `back_end.py`, but all it has is the list of reserved names.

# Simulation

The simulator (`simulator.py`) works on the same netlist. It never sees the generated code.

Every XNet has a current value. Modules that have a `simulate` method are generators: they run until the next `yield`, which tells the simulator what they are waiting for. That's either some time or the change of a net. Modules with a `body` don't need one: it's enough to simulate what's inside of them.

If a value changes, all the modules that wait for it have to run again. The ranks decide about the order: if the modules with the lowest rank go first, then every combinational module only has to run once for most changes, no matter how long the chain is.

There's a shortcut for speed. Gates and registers can describe what they do as a Python expression. `sim_compiler.py` puts these into functions, which are a lot faster than generators. The results are the same, and you can turn it off with `compiled=False`.

This means that gates have their behavior described more than once: for simulation and for generation. Nothing guarantees that the two agree, except for the tests. `test_verilog_semantics.py` compares the simulator with what Icarus Verilog makes of the generated code.

# What is where

All of it is in the `silicon` directory. This is the core:

| File                                      | What's in it                                                                      |
|-------------------------------------------|-----------------------------------------------------------------------------------|
| `module.py`                               | `Module` and `GenericModule`, the elaboration of a module, inlining               |
| `port.py`                                 | inputs, outputs and wires, and all the operators                                  |
| `auto_input.py`                           | ports that connect themselves, such as `ClkPort`                                  |
| `netlist.py`                              | `Netlist` and `XNet`, the second half of elaboration                              |
| `tracer.py`                               | finds the names of local variables                                                |
| `sym_table.py`                            | symbol tables: who has which name                                                 |
| `back_end.py`                             | what code generation has in common, and the differences between synthesis tools   |
| `simulator.py`, `sim_compiler.py`         | the simulator, and the functions it generates to be faster                        |
| `build_utils.py`                          | `Build`                                                                           |
| `utils.py`                                | contexts, type conversions, and a lot of small things                             |
| `exceptions.py`                           | the exceptions of Silicon                                                         |
| `ordered_set.py`, `stack.py`, `state_stack.py` | small data structures                                                        |

The types, and what belongs to them:

| File                                      | What's in it                                                                      |
|-------------------------------------------|-----------------------------------------------------------------------------------|
| `net_type.py`                             | `NetType`, the base class of all types                                            |
| `number.py`                               | `Number`, `Unsigned`, `Signed` and `logic`                                        |
| `bitwise_range.py`                        | calculates the range of the result of `&`, `\|` and `^`                           |
| `composite.py`                            | `Struct`, `Interface` and `Array`                                                 |
| `sil_enum.py`                             | `Enum` and `EnumNet`                                                              |
| `constant.py`                             | turns Python values into something that can drive a net                            |
| `member_access.py`                        | slices and indexes, on both sides of `<<=`                                        |
| `trivial_adaptor.py`, `delayed_adaptor.py` | adaptors that don't change anything, and ones for types that aren't known yet    |

The modules that the rest is made of:

| File                                      | What's in it                                                                      |
|-------------------------------------------|-----------------------------------------------------------------------------------|
| `gates.py`                                | the modules behind the operators                                                  |
| `primitives.py`                           | `Select` and its siblings, `Reg`, latches, and concatenation                      |
| `memory.py`, `memory_style.py`            | memories                                                                          |

And finally the library. Most of these are normal modules, that any user could have written as well:

| File                                      | What's in it                                                                      |
|-------------------------------------------|-----------------------------------------------------------------------------------|
| `fsm.py`                                  | state machines                                                                    |
| `rv_interface.py`, `rv_buffers.py`        | the `ReadyValid` interface, FIFOs and other buffers                               |
| `arbiters.py`, `rv_arbiters.py`           | arbiters, without and with a stream                                               |
| `cdc.py`                                  | clock domain crossing                                                             |
| `apb_bus.py`, `reg_bank_utils.py`         | the APB bus, and register maps                                                    |
| `one_hot_decode.py`                       | `OneHotDecode`                                                                    |
| `sim_asserts.py`                          | assertions for simulation                                                         |
| `common_constructs.py`                    | `trigger`                                                                         |
| `_fyeah.py`                               | `f` and `lazy_f`: f-strings that come from a variable. Written by Jeremiah Paige  |

There are three files that you can ignore: `aggregate.py` is an old version of `composite.py`, `python_test.py` is an experiment, and the class in `adaptor.py` isn't used by anything.
