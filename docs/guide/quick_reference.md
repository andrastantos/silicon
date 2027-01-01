# Quick reference

This is for when you know what you want, but not what it's called. It has the things that you'll need most often, but it isn't complete. The links lead to the chapters that explain the details.

# Coming from Verilog

In this table, `a` and `b` are numbers, `c` and `d` are single bits.

| Verilog | Silicon | |
|---|---|---|
| `input logic [7:0] a` | `a = si.Input(si.Unsigned(8))` | [Ports](nets.md) |
| `input logic signed [7:0] a` | `a = si.Input(si.Signed(8))` | |
| `output logic [7:0] y` | `y = si.Output(si.Unsigned(8))` | The type is optional |
| `logic [7:0] w;` | `w = si.Wire(si.Unsigned(8))` | |
| `assign y = a;` | `self.y <<= self.a` | |
| `parameter N = 8` | `def construct(self, n=8):` | [Generic modules](generics.md) |
| `{a, b}` | `si.concat(a, b)` | |
| `{a, 2'b00}` | `si.concat(a, "2'b00")` | [Constants](numbers.md#constants) with a size are strings |
| `8'hff` | `0xff` | You rarely need the size |
| `{3{c}}` | `si.concat(*[c] * 3)` | |
| `a[3]`, `a[7:4]` | `a[3]`, `a[7:4]` | [Slices](numbers.md#getting-to-the-bits-slices) |
| `a[b]` | `(a >> b)[0]` | |
| `&a`, `\|a`, `^a` | `si.and_gate(*a)`, `si.or_gate(*a)`, `si.xor_gate(*a)` | [Gates](numbers.md#gates-with-a-lot-of-inputs) |
| `c && d`, `c \|\| d`, `!c` | `c & d`, `c \| d`, `~c` | `and`, `or` and `not` don't work |
| `c ? a : b` | `si.Select(c, b, a)` | [The one for 0 is first!](gotchas.md#the-first-choice-of-a-select-is-the-one-for-0) |
| `if (c) … else if (d) … else …` | `si.SelectFirst(c, …, d, …, default_port=…)` | [Selects](selects.md) |
| `$unsigned(a)`, `4'(a)` | `si.cast(a, si.Unsigned(4))` | |
| `a + 1`, without the carry | `si.increment(a)` | |
| `always_ff @(posedge clk) q <= d;` | `self.q <<= si.Reg(self.d)` | [Registers](registers.md) |
| `if (c) q <= d;` | `self.q <<= si.Reg(self.d, clock_en=c)` | |
| `typedef enum` | `class Color(si.Enum):`, `si.EnumNet(Color)` | [Enums](selects.md#enums-giving-names-to-values) |
| `struct packed` | `class Pixel(si.Struct):` | [The order is different](gotchas.md#the-first-member-of-a-struct-has-the-lowest-bits) |
| `interface` with `modport`s | `class Bus(si.Interface):` | [Interfaces](composites.md#interfaces) |
| `initial begin … #10 … end` | `def simulate(self):` with `yield 10` | [Simulation](simulation.md) |
| `'x` | `None` | [Not quite the same](gotchas.md#a-value-is-either-known-or-unknown-as-a-whole) |

# Modules

| | |
|---|---|
| `class Name(si.Module):` | A module. Ports are class attributes |
| `class Name(si.GenericModule):` | A module with [parameters](generics.md) |
| `@si.module(1)` | Turns a [function](generics.md#functions-as-modules) into a module. The number is the number of outputs |
| `def construct(self, …):` | Gets the parameters. Can create ports |
| `def body(self):` | Describes the hardware. The types of all inputs are known |
| `def simulate(self):` | Runs during [simulation](simulation.md). Can have the simulator as a second parameter |
| `def generate(self, netlist, back_end):` | Returns [Verilog code](rtl.md#using-verilog-modules), instead of what's in `body` |
| `instance.mark_memory_style(style)` | Selects the [kind of memory](memories.md#choosing-the-kind-of-memory) for everything inside |
| `instance.set_rtl_attributes(…)` | Adds [attributes](rtl.md#your-own-attributes) to the instance |

`Name(a, b)` returns the outputs, `Name()` returns the instance. For a generic module, it's `Name(parameter)(a, b)` and `Name(parameter)`.

# Ports and wires

| | |
|---|---|
| `si.Input(type)`, `si.Output(type)` | [Ports](nets.md). Without a type, they get it from what they are connected to |
| `si.Input(type, default_value=1)` | Can be left unconnected |
| `si.Input(type, can_be_deleted=True)` | Disappears if it's [not connected](generics.md#optional-ports) |
| `si.ClkPort()`, `si.RstPort()`, `si.ClkEnPort()` | Inputs that [find their driver](registers.md#where-does-the-clock-come-from) by its name |
| `si.Wire(type)` | A wire |
| `sink <<= source` | Connects the two |
| `with self.clk_a as clk:` | Gives a net another name for a [block of code](registers.md#more-than-one-clock) |

These are methods of ports and wires:

| | |
|---|---|
| `has_driver()` | Is anything connected to it? |
| `get_net_type()` | The type, or `None` if it isn't [known yet](gotchas.md#the-type-of-a-net-isnt-always-known-in-body) |
| `get_num_bits()` | The number of bits. The type has to be known |
| `set_net_type(type)` | Sets the type of a port that was declared without one |
| `set_rtl_attributes(…)` | Adds [attributes](rtl.md#your-own-attributes) to the declaration |
| `mark_synchronizer()` | This register receives a signal from [another clock](rtl.md#synthesis-tools) |
| `sim_value` | The value in [simulation](simulation.md#values). Not a method, so no parentheses |

# Types

| | |
|---|---|
| `si.logic` | A single bit |
| `si.Unsigned(8)`, `si.Signed(8)` | [Numbers](numbers.md) with the given number of bits |
| `si.Number(min_val=0, max_val=9)` | A number with the given range |
| `si.Number(length=8, signed=False, precision=4)` | 8 bits, 4 of them for the [fraction](numbers.md#fractions) |
| `si.EnumNet(Color)` | An [enum](selects.md#enums-giving-names-to-values), based on a subclass of `si.Enum` or Python's own `Enum` |
| `si.Struct` | The base class for your [structs](composites.md) |
| `si.Array(type, n)` | `n` elements of the [same type](composites.md#arrays) |
| `si.Interface`, `si.Reverse(type)` | An [interface](composites.md#interfaces), and its members that go the other way |
| `si.ReadyValid` | The base class for your [streams](streams.md) |
| `si.NetTypeFactory`, `si.GenericMember` | For [types with parameters](generics.md#generic-types) |

To convert something:

| | |
|---|---|
| `si.cast(net, type)` or `type(net)` | Keeps the lower bits. The value can change |
| `si.explicit_adapt(net, type)` | Keeps the value, or it's an error. Turns structs and arrays [into numbers and back](composites.md#from-structs-to-numbers-and-back) |
| `"4'd5"` or `type(5)` | A [constant](numbers.md#constants) with a type. The first one is an error if the value doesn't fit |

# Operators

For two `Unsigned(4)` numbers `a` and `b`, a signed number `s`, and a condition `c`:

| | Type of the result | |
|---|---|---|
| `a + b`, `a * b` | 0 to 30, 0 to 225 | Never overflows |
| `a - b`, `-a` | -15 to 15, -15 to 0 | Signed |
| `abs(s)` | Unsigned | |
| `a & b`, `a \| b`, `a ^ b`, `~a` | `Unsigned(4)` | |
| `a << 2`, `a >> 2` | 0 to 60, `Unsigned(2)` | `s >> 2` keeps the sign |
| `a == b`, `a != b`, `a < b`, `a <= b`, `a > b`, `a >= b` | `logic` | `(a == 1) & (b == 2)` [needs the parentheses](numbers.md#expressions-are-still-python) |
| `a[2]`, `a[3:2]` | `logic`, `Unsigned(2)` | Unsigned, even if `a` is signed |
| `si.increment(a)`, `si.decrement(a)` | `Unsigned(4)` | Starts over at the end |

There's no division, no remainder and no power.

Each of the operators has a gate as well: `and_gate`, `or_gate`, `xor_gate`, `sum_gate` and `prod_gate` take any number of inputs, and so do `nand_gate` and `nor_gate`.

# Selectors

| | |
|---|---|
| `si.Select(number, v0, v1, v2, …)` | The value with the [given number](selects.md#select-choosing-by-a-number) |
| `si.SelectFirst(c1, v1, c2, v2, …)` | The value of the [first condition](selects.md#selectfirst-and-selectone-choosing-by-conditions) that's true |
| `si.SelectOne(c1, v1, c2, v2, …)` | The same, if at most one of the conditions can be true |
| `default_port=value` | For all of them: the value if there's no match |
| `si.FSM()` | A [state machine](selects.md#state-machines) |

# Registers and latches

| | |
|---|---|
| `si.Reg(d)`, `si.NegReg(d)` | Registers for the rising and the [falling edge](registers.md#falling-edges-and-latches) |
| `si.LatchReg(d, enable=c)` | A register with a bypass |
| `si.HighLatch(d, latch_port=c)`, `si.LowLatch(d, latch_port=c)` | Latches |
| `si.SRReg(set, reset)`, `si.RSReg(set, reset)` | A bit that's set and cleared. `SRReg` prefers the set, `RSReg` the reset |

These are the optional inputs of `Reg` and `NegReg`:

| | If it's not connected |
|---|---|
| `clock_port` | The net called `clk`, or something [similar](registers.md#where-does-the-clock-come-from) |
| `reset_port` | The net called `rst`, or something similar. If there isn't any, there's no reset |
| `reset_value_port` | 0 |
| `clock_en` | The net called `clk_en`, or something similar. If there isn't any, it's always enabled |

# Memories

| | |
|---|---|
| `si.SimpleDualPortMemory()` | One port writes, the other one [reads](memories.md#two-ports) |
| `si.Memory(config)` | [Everything else](memories.md) |
| `si.MemoryConfig(ports, init_content=…)` | The configuration of a `Memory`, with one or two ports |
| `si.MemoryPortConfig(…)` | The options of a port: `addr_type`, `data_type`, `registered_input` (the default), `registered_output` and `prefix` |
| `si.MemoryStyle` | `auto`, `block`, `distributed` or `registers` |

# Streams

| | |
|---|---|
| `si.ForwardBuf()`, `si.ReverseBuf()` | [Registers](streams.md#adding-a-register) for the two directions of a stream |
| `si.Fifo(depth)`, `si.ZeroDelayFifo(depth)` | [FIFOs](streams.md#fifos), with the options `almost_full` and `almost_empty` |
| `si.RVMerge()` | [Merges](streams.md#merging-streams) several streams |
| `si.FixedPriorityRVArbiter(…)`, `si.RoundRobinRVArbiter(…)`, `si.StickyFixedPriorityRVArbiter(…)` | For [requests with a response](streams.md#requests-and-responses) |
| `si.FixedPriorityArbiter(…)`, `si.RoundRobinArbiter(…)`, `si.StickyFixedPriorityArbiter(…)` | [Only the decision](streams.md#plain-arbiters), without a stream |
| `si.DelayLine(n)`, `si.Pacer(n)` | Make a stream slower, mostly for tests |

Between two clocks:

| | |
|---|---|
| `si.CdcReg()` | For a [single bit](streams.md#from-one-clock-to-another) |
| `si.CdcCounter(length)` | For a counter |
| `si.CdcFifo(depth)` | For a stream |

# Bus interfaces

| | |
|---|---|
| `si.ApbIf(data_type, addr_type)` | The interface for an [APB bus](buses.md#apb) |
| `si.create_apb_reg_map(registers, bus)` | Creates [registers](buses.md#a-register-map) from a dictionary with an address and a `RegMapEntry` for each |
| `si.RegMapEntry(name, fields)` | A register. `read_pulse` and `write_pulse` tell you when it's [accessed](buses.md#when-something-has-to-happen) |
| `si.RegField(wire, access="RW")` | A field of a register. `access` is `"RW"`, `"R"`, `"W"` or `"RW1C"` |
| `si.ApbDecoder()` | Connects [several blocks](buses.md#several-blocks-on-a-bus) to a bus. `add_block(name, base, size)` returns the port for a block |
| `si.ApbReg(address)` | A [single register](buses.md#a-single-register) |

# Simulation

| | |
|---|---|
| `si.Build.simulation(Top, "top.vcd")` | [Runs a test-bench](simulation.md). Use `False` if you don't need the waveforms |
| `yield 10`, `yield self.clk` | Waits for some time, or for a change |
| `clk.get_sim_edge()` | The last change of a net. Compare it with `si.EdgeType.Positive` or `si.EdgeType.Negative` |
| `si.AssertOnClk(condition, message)` | A [check](simulation.md#checks-inside-the-design) at every clock edge. Use it in `body` |
| `si.AssertAlways(condition, message)` | The same, without a clock |
| `si.RvSimSource(type, function)`, `si.RvSimSink(function)` | The two ends of a stream [in a test-bench](simulation.md#testing-streams) |

# Generating RTL

| | |
|---|---|
| `si.Build.generate_rtl(Top, "top.sv")` | [Writes](rtl.md) the whole design into a file |
| `back_end=si.VivadoSystemVerilog()` | For a specific [synthesis tool](rtl.md#synthesis-tools). There are also `QuartusSystemVerilog`, `GowinSystemVerilog` and `YosysSystemVerilog` |
| `name_prefix="audio"`, `top_level_prefix="my"` | [Prefixes](rtl.md#prefixes) for the names of the modules |
| `out_dir="rtl"` | The directory, if you don't give it a file name |

# Errors

| | |
|---|---|
| `si.SyntaxErrorException` | There's something wrong with your design |
| `si.SimulationException` | Something went wrong during the simulation, such as a failed assertion |
| `si.IVerilogException` | Icarus Verilog doesn't accept the generated code |
