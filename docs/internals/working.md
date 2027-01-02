# Working on Silicon

The other chapters explain how Silicon works. This one is about changing it: how to run the tests, what you have to think of if you add something, and the rules that we try to follow.

# The tests

You need the repository, Python 3.12 or later, and the packages in `silicon/requirements.txt`. Install Icarus Verilog as well. Without it, the tests still run, but the ones that execute the generated code are skipped, and these are the most important ones. Graphviz is needed for the diagrams of state machines.

```shell
cd unit_tests
pytest
```

This takes a few minutes, and most of that is `test_verilog_semantics.py`. While you're working on something, it's enough to run the file that belongs to it, or to select some of the tests by their names:

```shell
pytest test_memory.py
pytest -k "fifo and not cdc"
```

Run all of them before you commit. Silicon is small, but everything in it depends on everything else. A change in `Number` can easily break a FIFO.

GitHub runs the tests as well, for every push. It uses Python 3.12 and the version of Icarus Verilog that comes with Ubuntu, which is probably older than yours. If a test passes on your computer but fails there, this is the first thing to look at.

There are several kinds of tests, and each of them can find different mistakes:

| Tests                       | What they check                                                                              |
|-----------------------------|----------------------------------------------------------------------------------------------|
| most of the files           | something specific: a result in simulation, an error message, or the generated code          |
| `test_verilog_semantics.py` | the generated code calculates the same thing as the simulator                                |
| `test_sim_compiler.py`      | the compiled functions of the simulator give the same results as `simulate`                  |
| `test_cleanup.py`           | nothing holds on to a netlist that isn't used anymore                                        |
| `test_docs.py`              | the examples in the documentation work, and the links in it lead somewhere                   |

## Comparing the generated code

The simplest test of the generated code compares it with a file:

<!-- not run -->
```python
import inspect
import test_utils as t

def test_average():
    t.test.rtl_generation(Average, inspect.currentframe().f_code.co_name)
```

It generates the code into the `output` directory, and compares it with the file that has the same name in `reference`. If there are differences, the test fails and prints them. If Icarus is installed, it also has to be able to compile the code.

A new test has no reference yet. That's only a warning, and the test passes. Look at the generated code, and if you like it, make it the reference:

```shell
python3 mkref.py output/test_average/test_basics.sv
```

If you change how code is generated, a lot of these tests can fail at once. It's tempting to just copy all the new files. Don't. Look at the differences first, they are the best preview of what your change does to the designs of other people.

These tests have a weakness: they only tell you that the code is the same as before. If it was wrong in the first place, they make sure that it stays wrong.

## Running the generated code

`test_verilog_semantics.py` doesn't look at the code, but at what it does. Each case is a small module. It's simulated in Silicon and in Icarus, with the same inputs, and the results have to be the same. Adding a case is easy:

<!-- not run -->
```python
@case("not_add_wider", {"a": U(4), "b": U(8)})
def _(s): s.o <<= ~s.a + s.b
```

Whenever you change anything about expressions, add some cases here. You'll find the reasons in the chapter about [generating code](generation.md#the-width-of-an-expression). The combinations that go wrong are usually the ones with a narrow operand, a negative number, or an unsigned number next to a signed one.

# Fixing a bug

Write the test first, or at least make sure that it fails without your fix. This sounds obvious, but it's surprising how often a new test passes on the old code as well, because it doesn't trigger the bug at all. Git can help:

```shell
git stash push ../silicon
pytest -k my_new_test
git stash pop
```

The first command puts away all the changes that aren't committed yet in the `silicon` directory, but keeps your test.

Then, think about what the bug really is. If `a + b` is wrong for signed numbers, is `a - b` wrong too? Is the same mistake in the simulation, in the generated code, or in both? The first example that fails is rarely the only one.

Commit every fix on its own, together with its test. If it turns out to be a bad idea later, it's easy to find and to undo.

# Adding things

## A primitive

Maybe you don't need one. If you can build the module from what's there, do that: a normal module gets its types, its simulation and its code for free. If it has to be a [primitive](elaboration.md#primitives-where-the-recursion-ends), this is the list:

1. `body` sets the types of the outputs.
2. `is_combinational` returns `True`, if that's what it is. Nobody reminds you if you forget it, it only gets [slower](simulator.md#the-order-matters).
3. `simulate` describes what it does. Think of unknown inputs.
4. `get_sim_expressions` does the same, only [faster](simulator.md#compiled-functions).
5. `get_inline_block` or `generate` [writes the code](generation.md#a-module-of-its-own-or-a-part-of-another-one). Think of the precedence and the width.
6. `silicon/__init__.py` imports it, so that people can use it.
7. There are cases for it in `test_verilog_semantics.py` and `test_sim_compiler.py`. As you've just described the same thing three times, this is the only way to know that you've said the same every time.
8. The user guide mentions it.

## A type, or a synthesis tool

These have been explained already: the chapter about [net types](types.md) creates a type from scratch, and there's an example for a back-end at the end of the one about [generating code](generation.md#the-back-end).

## A module for the library

FIFOs, arbiters and so on are normal modules. You don't need to know anything about the inside of Silicon to write one. But take a look at a few of the others first, and make yours look the same: the same names for the same things, and the same way to handle optional ports, the same conventions.

# Rules

These are the ones that you can't see by looking at the code. Most of them are there because we've made the mistake ourselves.

**The same design always gives the same result.** Nothing is more annoying than something that fails only sometimes, and you don't know why. The most common reason is a `set`: its order can be different each time you run Python. If you go through the elements and the order can have an effect on anything, use an `OrderedSet`.

**Simple rules are better than clever ones.** If Silicon does something automatically, the user has to be able to predict it. If you need three sentences to explain when it happens, it's better not to do it at all.

**Names tell the truth.** If a function is called `is_signed`, people won't read its description to find out that it's sometimes about something else.

**Ask the object, not its type.** If you're about to write `isinstance(module, and_gate)` somewhere outside of `gates.py`, there should be a method for it in `Module`. Otherwise, somebody writes a gate that behaves the same way, and doesn't get the same treatment.

**Don't compare nets with `==`.** For Silicon, that's a comparison in hardware, and it creates a gate. Use `is` if you want to know if it's the same object. This applies to types as well. It also applies to code where you don't see the `==`, such as `in` or `index` with a list of nets.

**Attributes of a module belong to the user.** What Silicon wants to know about it goes into `_impl`. In your own primitives, create attributes in `construct`, because elaboration checks the ones that are created later.

**Generation and simulation don't change the netlist.** Everybody should be able to do both, in any order, and more than once.

**Don't keep things forever.** There are a few global variables and caches in Silicon. If one of them has a reference to a net or a module, the whole netlist stays in memory.

# Error messages

There are three kinds of errors:

- `SyntaxErrorException`: there's something wrong with the design. This is for everything that happens before the simulation.
- `SimulationException`: the same, but during simulation.
- `AssertionError`: there's something wrong with Silicon itself.

If a user can cause it, it's not an `assert`. An error without any text, somewhere deep in `netlist.py`, doesn't help anybody. (There are still many of these. If you run into one, please turn it into a proper message.)

Good messages say what's wrong in the words of the user, not of the code. They have the names of the nets or modules, and if possible, they tell how to fix it:

<!-- error: Can't iterate through the elements -->
```python
class AllBits(si.Module):
    a = si.Input(si.Unsigned(4))
    b = si.Input(si.Unsigned(4))
    y = si.Output()

    def body(self):
        both = self.a & self.b
        self.y <<= si.and_gate(*both)

with si.Netlist().elaborate():
    AllBits()
```

```text
silicon.exceptions.SyntaxErrorException: AllBits instance AllBits at all_bits.py:11
    Can't iterate through the elements: the type of this net isn't known
    yet. Silicon only works out the types after 'body' is done. Use a net
    that has a type, such as 'typed_net = Wire(SomeType)' with 'typed_net
    <<= ...'.
```

If you pass the module or the net as the second parameter of the exception, its name and location are in the first line.

Not everything that looks wrong is an error. If something is legal in Python and Silicon can make sense of it, but it's likely a mistake, it's a warning.

# Looking inside

You don't need a lot of tools to find out what's going on. Most of the time, the generated code of a small module tells you everything:

```python
class Average(si.Module):
    a = si.Input(si.Unsigned(8))
    b = si.Input(si.Unsigned(8))
    y = si.Output()

    def body(self):
        total = self.a + self.b
        self.y <<= total >> 1

with si.Netlist().elaborate() as netlist:
    top = Average()
rtl = si.StrStream()
netlist.generate(si.SystemVerilog(rtl))
print(rtl)
```

After that, `netlist` still has everything in it, so you can look around:

```python
for module in netlist.modules:
    print(type(module).__name__, netlist.rank_map[module], [port.get_net_type().__name__ for port in module.get_outputs().values()])
```

```text
Average 0 ['Unsigned(8)']
sum_gate 1 ['Number(0...510)']
rshift_gate 2 ['Unsigned(8)']
ConstantModule 0 ['Number(1...1)']
```

If something goes wrong earlier than that, there are some hints in the chapter about [elaboration](elaboration.md#debugging-elaboration). If it's in the simulation, use `compiled=False`, and you can set breakpoints in every `simulate` method.

If it's too slow, Python's own profiler works well: `python3 -m cProfile -s tottime my_design.py`. The time is usually spent in places where you don't expect it.

# Writing documentation

Every example in the user guide and in these chapters is executed by `test_docs.py`, so they can't get out of date. This is why each block of code needs a language:

- `python`: The blocks are executed one after the other, as if they were a single program. All the modules in them are elaborated as well.
- `verilog`: This has to be a part of the code that's generated for the last module.
- `text`: This has to be printed by the program.
- `systemverilog`, `shell` and `diagram`: These are not checked.

If an example is supposed to fail, there's a comment with a part of the error message in the line above it. Comments aren't visible in the finished document:

```diagram
<!-- error: Combinational loop found -->
```

Use `<!-- not run -->` for a piece of code that can't be executed on its own. But it's only the last resort, because nobody notices if it's not true anymore.

The tests also check the links, the names that begin with `si.`, and that every file in `silicon` is mentioned in the [overview](overview.md#what-is-where). They can't check if an explanation is right, or if anybody understands it. That's still up to us.
