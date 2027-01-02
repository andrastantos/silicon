# How Silicon works

These documents are for people who want to change Silicon itself, or who are just curious about what's behind the curtain. If you want to use Silicon to design hardware, the [user guide](../guide/README.md) is a better place to start. You should know most of that before you read on.

1. [Overview](overview.md): the way of a design through Silicon, and where to find things in the source code
2. [Elaboration](elaboration.md): how modules are created and connected, and how every net gets its type
3. [Names and the netlist](names.md): where names come from, XNets, variants and ranks
4. [Net types](types.md): what a type has to know, and how to create a new one
5. [Generating code](generation.md): how modules become readable SystemVerilog, and the back-ends
6. [The simulator](simulator.md): values and events, the order of things, and the compiled functions
7. [Working on Silicon](working.md): the tests, adding things, and the rules that we try to follow

The [notes](../notes) directory has older notes about some parts of Silicon. They were written while these parts were being developed: some of them describe ideas that were never implemented, or code that has changed since. If they contradict anything here, don't trust the notes. The exception is the [to-do list](../notes/todo.md), which has the problems that we know about.

In all the examples, Silicon is imported as `si`:

```python
import silicon as si
```
