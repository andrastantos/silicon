# The Silicon user guide

This guide is for people who want to use Silicon to describe hardware. It assumes that you know the basics of Python and Verilog. Whatever goes beyond that gets explained along the way.

The chapters build on each other, so if you're new here, start at the top:

1. [Welcome to Silicon](introduction.md): what Silicon is, and how to describe, generate and simulate a simple module
2. [Ports, wires and nets](nets.md): how modules are connected
3. [Types](types.md): what the connections carry, and how Silicon figures it out for you
4. [Numbers](numbers.md): ranges, operations, bits, gates with a lot of inputs, fractions and conversions
5. [Registers, clocks and resets](registers.md): how to store values, and where the clock comes from
6. [Selects, enums and state machines](selects.md): how to make decisions, and how to give names to values
7. [Structs, Arrays and interfaces](composites.md): how to keep values together that belong together
8. [Generic modules](generics.md): parameters, optional ports, and types with parameters
9. [Memories](memories.md): RAMs and ROMs, their timing and their content
10. [Streams](streams.md): ready/valid handshakes, FIFOs, arbiters, and the way from one clock to another
11. [Bus interfaces](buses.md): registers that software can access, interrupt flags, and how to test them
12. [Simulation and test-benches](simulation.md): time, clocks, reference models, and what to do if something goes wrong
13. [Generating RTL](rtl.md): files and names, synthesis tools, attributes, and using existing Verilog modules

You can read these at any time:

- [Gotchas](gotchas.md): things that work differently from what you might expect, especially if you come from Verilog
- [Quick reference](quick_reference.md): the most important things in short, including a table of what they are called if you know Verilog

In all the examples, Silicon is imported as `si`:

```python
import silicon as si
```
