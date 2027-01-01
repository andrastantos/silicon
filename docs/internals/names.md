# Names and the netlist

After the modules are elaborated, there's a complete design, but it's only a bunch of Python objects that refer to each other. This chapter is about what `Netlist._elaborate` does with them: it gives names to everything, finds out what's really connected to what, and decides which instances can share a module.

The longest part is about names. It's surprising how much effort goes into these, as the hardware would be the same without them. But somebody has to debug it, and `previous` in the generated code is a lot more helpful than `u17_output_port`.

We need the netlist itself this time, so this is our helper:

```python
def elaborate(top_class):
    with si.Netlist().elaborate() as netlist:
        top_class()
    return netlist
```

# Where names come from

Python objects don't know what they are called. In `previous = si.Reg(x)`, the `Reg` has no way to find out that there's a variable on the left side. So Silicon looks at it from the other side: once `body` is done, it goes through all the variables, and checks what's in them.

For attributes, such as `self.stage`, this is easy. They are still there after `body` returns. `call_and_trace` in `module.py` compares the attributes before and after the call, and the new ones are names.

Local variables are another story. They're gone once the function returns, so someone has to look at them at the very last moment.

## The tracer

That's the job of `tracer.py`. It uses `sys.monitoring`, a module of Python that's meant for debuggers and profilers. (It was added in Python 3.12, so Silicon doesn't work with older versions.) It can call us when a function starts, and just before it returns. At that point, all the local variables have their final values. The tracer stores the ones that are junctions or modules, and ignores the rest.

It's not only about `body` itself. If you write a helper function and call it from `body`, you'd want to see the names of its variables as well. But there are thousands of other function calls during elaboration, most of them in the depths of Silicon, where nobody cares about the names. The comment at the top of the `Tracer` class has the exact rules for what counts. In short: your functions do if they're called by `body`, directly or through other functions that count, and the internals of Silicon don't.

It has to be fast as well. For functions that never count, the callback returns `DISABLE`. Python doesn't call us again for these, so they only cost time once.

There are some consequences, which are good to know if a name is not what you expected:

- Only the *last* value of a variable counts. If you use the same variable in a loop, only the result of the last iteration gets the name.
- Only variables that directly contain a net or a module count. If you put them into a list, they have no name.
- The parameters of helper functions are not names. They're just another way to refer to something that the caller has already.
- A helper can only name things that have no name yet. Whatever it returns usually has one in the caller.

# Symbol tables

All the names go into the symbol table (`sym_table.py`). Every module has a table of its own, called a *scope*, because the same name can mean different things in different modules.

There are three kinds of symbols, which differ in how much they insist on their name:

| Kind     | What it's for                                             | If there's a collision                         |
|----------|-----------------------------------------------------------|------------------------------------------------|
| **hard** | ports, attributes, reserved words                         | it's an error between two hard ones            |
| **soft** | local variables                                           | gets a number at the end                       |
| **auto** | everything without a name                                 | the name is made up, so it doesn't matter      |

Let's see them in action. There are three different things called `previous` here:

```python
def smooth(value):
    previous = si.Reg(value)
    return (value + previous) >> 1

class Stereo(si.Module):
    clk = si.ClkPort()
    left = si.Input(si.Unsigned(8))
    right = si.Input(si.Unsigned(8))
    mixed = si.Output()

    def body(self):
        self.stage = si.Reg(self.left)
        previous = si.Reg(self.right)
        self.mixed <<= smooth(self.stage) + smooth(previous)

netlist = elaborate(Stereo)
scope = netlist.symbol_table[netlist.top_level]

def is_user_symbol(symbol):
    return isinstance(symbol, (si.Junction, si.Module))

print("hard:", *(name for name, symbol in scope.hard_symbols.items() if is_user_symbol(symbol)))
print("soft:", *scope.soft_symbols)
```

```text
hard: clk left right mixed stage
soft: previous u previous_1 previous_2 u1 u2 u3 u4 u5 u6 u7 u8 u9 u10
```

`is_user_symbol` is only there to hide the reserved words. These are in the table of every scope as hard symbols, so that nothing else can have their names. A port with the name `always` is an error, but a local variable with this name simply becomes `always_1`.

At the end of elaboration, `make_unique` goes through all the scopes. It asks the auto symbols for a default name, and turns them into soft ones. For modules, that's `u`. Then it adds numbers until all the names are different. This is where `previous_1`, `previous_2`, `u1` and the others come from. Notice that the variable in `body` kept its name: the names in `body` are added first, and the ones in helpers later.

An instance can only have a single name, because Verilog has no way to say that two names are the same instance. Nets can have as many as they like.

# XNets

Until now, a connection was something between two junctions: one is the source of the other. If you want to know what really drives an input deep down in the design, you'd have to follow the sources one by one, through all the levels of the hierarchy. An *XNet* is the result of doing that once. It has all the junctions that are electrically the same, no matter which module they are in.

`_create_xnets` starts from every junction that doesn't have a source. That's either the output of a primitive, or an input of the top level, or something that isn't connected. From there, it follows all the sinks, and puts everything it finds into the same XNet. Composites don't get an XNet, only their members do.

After that, `populate_xnet_names` collects the names from the symbol tables. An XNet can have a different set of names in every scope:

```python
class Inverter(si.Module):
    value = si.Input(si.Unsigned(4))
    result = si.Output()

    def body(self):
        inverted = ~self.value
        self.result <<= inverted

class Panel(si.Module):
    switches = si.Input(si.Unsigned(4))
    lights = si.Output()

    def body(self):
        self.inverter = Inverter()
        self.inverter.value <<= self.switches
        self.lights <<= self.inverter.result

netlist = elaborate(Panel)
for net in netlist.xnets:
    print({type(scope).__name__: list(names) for scope, names in net.scoped_names.items()})
```

```text
{'Panel': ['switches'], 'Inverter': ['value'], 'not_gate': ['input_port_0']}
{'Panel': ['lights'], 'Inverter': ['result', 'inverted'], 'not_gate': ['output_port']}
```

There are only two nets in this design, and each of them goes through all the levels. The second one starts at the output of the gate, and is called `inverted` and `result` in `Inverter`, and `lights` in `Panel`. This is why it's important that Silicon breaks up nets with a [`TrivialAdaptor`](elaboration.md#adaptors-that-do-nothing) if they would go through an interface twice: every scope needs a clear answer to who drives a net, and which names it has.

This is also what the simulator works with. There's a single value for an XNet, so passing something through ten levels of hierarchy doesn't cost any time.

## Which name is the best?

If a net has several names in a scope, the generated code has to pick one for the output of the driver. All the others are just assigned from that. `get_best_name` decides by these rules, in this order:

1. Names that come from your code are better than the ones that Silicon made up. In the code, these are called *explicit* and *implicit*.
2. The closer it is to the driver, the better. That's the number of connections between the driver and the junction with the name.
3. Names that are needed anyway, such as the one of an output port, are better than others.
4. If that's still not enough, the first one wins.

In `Inverter`, `inverted` is closer to the gate than `result`. So this is what we get:

```verilog
	logic [3:0] inverted;

	assign inverted =  ~ value;
	assign result = inverted;
```

Strictly speaking, `inverted` isn't necessary here. But you gave it a name, so you probably want to be able to find it in the generated code. That's the general rule: a net with an explicit name gets a declaration. A net with only implicit names becomes a part of the expression that uses it, if that's possible. This is how you can control what the generated code looks like, just by using a variable or not.

# Variants

When you look at generated code, you'll find modules with a number, such as `Gain_2`. These are *variants*: instances of the same class that can't share a module in Verilog. There are no parameters in the generated code, so they all need their own.

How can Silicon tell if two instances are the same? It can't look into the code of `body`. But it can compare the results:

- `get_variant_key` returns a description of the instance: the class, the ports and wires with their names and types, the sub-modules, and how they are connected. If this is different for two instances, they can't share a module.
- If it's the same, `is_equivalent` compares the arguments of `construct`. These could have an effect that's not visible in the netlist, for example in a primitive.

Sub-modules are compared by their variants, and not by their class. That's why this goes from the bottom to the top: the variants of the sub-modules must be known first.

```python
class Gain(si.GenericModule):
    sample = si.Input()
    result = si.Output()

    def construct(self, factor):
        self.factor = factor

    def body(self):
        self.result <<= self.sample * self.factor

class Mixer(si.Module):
    left = si.Input(si.Unsigned(8))
    right = si.Input(si.Unsigned(8))
    center = si.Input(si.Unsigned(8))
    mixed = si.Output()

    def body(self):
        self.left_gain = Gain(1)
        self.right_gain = Gain(1)
        self.center_gain = Gain(2)
        self.mixed <<= self.left_gain(self.left) + self.right_gain(self.right) + self.center_gain(self.center)

netlist = elaborate(Mixer)
for module in netlist.top_level.get_sub_modules():
    print(type(module).__name__, "instance uses", netlist.get_module_class_name(module))
```

```text
Gain instance uses Gain
Gain instance uses Gain
sum_gate instance uses sum_gate
Gain instance uses Gain_2
sum_gate instance uses sum_gate_2
```

The key must contain *everything* that has an influence on the generated code. If you add something new to modules or nets that does, it has to be in there as well. Otherwise, two instances that are different end up with the same code, which is one of the worst kinds of bugs: everything works in the simulator, and the hardware is wrong.

These names don't have to be the ones in the generated code. Prefixes and reserved words are up to the [back-end](overview.md#generation), because elaboration doesn't know about the language.

# Ranks

The last thing that elaboration finds out is the order of the calculations. `_rank_netlist` looks at the primitives and the XNets between them, and gives every module a number, its *rank*:

- Everything that's not combinational has rank 0. This includes registers, and all the modules that have a `body` with something in it.
- For a combinational primitive, it's one more than the highest rank of the modules that drive it.

To find the rank of a module, you have to find the ranks of its drivers first, and so on. If you arrive at the same module again on the way, you've found a combinational loop. This is an error, and its message has all the names of the nets on the way.

You've seen the ranks of a small design in the [overview](overview.md#the-netlist) already. Elaboration itself has no use for them. They are for the simulator, which gets a chapter of its own.
