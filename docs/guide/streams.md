# Streams

Very few modules can work all the time. A divider needs several cycles for a result, a memory controller has to refresh its memory, and a UART has nothing to say until somebody sends something. When such modules are connected, they need a way to tell each other "I have something for you" and "I can take it". This chapter is about the most common way to do this, the *ready/valid handshake*, and the modules that Silicon has for it.

# The handshake

There are two signals next to the data. The source of the data sets `valid` if it has something to offer. The other side, the sink, sets `ready` if it can accept something. Whenever both of them are 1 at a clock edge, an item goes from the source to the sink. That's called a *transfer*:

| Cycle | `valid` | `ready` | `data` | |
|---|---|---|---|---|
| 1 | 0 | 1 | | Nothing to send |
| 2 | 1 | 1 | 10 | 10 is transferred |
| 3 | 1 | 0 | 20 | The sink is busy, so 20 has to wait |
| 4 | 1 | 1 | 20 | 20 is transferred |
| 5 | 1 | 1 | 30 | 30 is transferred |

There's no pause between the items in the last two cycles. That's the beauty of this handshake: it can transfer something in every cycle, yet either side can slow it down.

In Silicon, such a stream is an [interface](composites.md) called `ReadyValid`. It has the two signals, and you add the data:

```python
class Samples(si.ReadyValid):
    data = si.Unsigned(8)
```

You can have as many members as you like, and they can be of any type, including `Struct`s. They all travel in the same direction. `ready` is the only `Reverse` member, and the only one that's allowed.

A module that doesn't store anything can simply pass the two signals along:

```python
class Inverter(si.Module):
    input_port = si.Input(Samples)
    output_port = si.Output(Samples)

    def body(self):
        self.output_port.data <<= ~self.input_port.data
        self.output_port.valid <<= self.input_port.valid
        self.input_port.ready <<= self.output_port.ready
```

Notice the direction of the last line: `ready` comes from the output, and goes back to the input.

Between modules, a single `<<=` connects everything:

```python
class InvertTwice(si.Module):
    input_port = si.Input(Samples)
    output_port = si.Output(Samples)

    def body(self):
        self.first = Inverter()
        self.second = Inverter()
        self.first.input_port <<= self.input_port
        self.second.input_port <<= self.first.output_port
        self.output_port <<= self.second.output_port
```

# The rules

Two signals sound simple enough, but there's a surprising number of ways to get them wrong. Everything works out if both sides follow these rules:

1. **`valid` must not wait for `ready`.** If the source has something to send, it says so, whether the sink is ready or not.
2. **`valid` stays 1 until the transfer happens,** and the data stays the same. The source can't change its mind.
3. **`ready` is free to do anything.** It can wait for `valid`, it can depend on the data, and it can go back to 0 without a transfer.

The first rule is there because the sink *may* wait. If the source waited as well, neither of them would ever start. That's called a deadlock. It also prevents combinational loops. We'll get to those in a minute.

The second rule is easy to break by accident. Imagine that you'd like to pause a stream with an `enable` input, and you put `self.input_port.valid & self.enable` on the output. If `enable` goes away while an item is waiting for its `ready`, the item is suddenly gone. It isn't lost, but the sink might already have started to work on it.

There's a small addition for the reset: `valid` has to be 0 while the source is in reset. Many sinks have their `ready` at 1 during that time, but they don't store anything.

> Side-bar: If you know AXI, all of this will look familiar. AXI and AXI-Stream have the same rules, including the one for the reset. There's one important difference to AXI: it doesn't allow any combinational path from an input to an output of an interface. In Silicon, that's fine as long as `valid` doesn't depend on `ready`. So if you connect a stream to something that expects AXI, put a `Fifo` with a depth of at least 2 in between. All of its outputs come from registers.

Silicon doesn't check if you follow the rules. All of its own modules do though, and they expect the same from you.

## Combinational loops

In a combinational loop, a signal goes through a few gates and ends up where it came from, without a register on the way. It depends on itself, so it might oscillate, or get stuck at some value that you can't predict. The tools can't calculate its timing either.

Streams are a perfect place for such loops, because they have signals in both directions. This source breaks the first rule, by using `ready` for its `valid`. The sink waits for `valid`, which is fine:

<!-- error: Combinational loop found -->
```python
class PoliteSource(si.Module):
    has_data = si.Input(si.logic)
    output_port = si.Output(Samples)

    def body(self):
        self.output_port.data <<= 42
        self.output_port.valid <<= self.has_data & self.output_port.ready

class PatientSink(si.Module):
    can_take = si.Input(si.logic)
    input_port = si.Input(Samples)
    taken = si.Output(si.logic)

    def body(self):
        self.input_port.ready <<= self.can_take & self.input_port.valid
        self.taken <<= self.input_port.ready

class AfterYou(si.Module):
    has_data = si.Input(si.logic)
    can_take = si.Input(si.logic)
    taken = si.Output(si.logic)

    def body(self):
        self.source = PoliteSource()
        self.sink = PatientSink()
        self.source.has_data <<= self.has_data
        self.sink.can_take <<= self.can_take
        self.sink.input_port <<= self.source.output_port
        self.taken <<= self.sink.taken
```

`valid` depends on `ready`, and `ready` depends on `valid`. Neither of the two modules has a loop in it. It only appears when they are connected, so you can't find it by looking at one of them. That's what makes these loops so annoying, and that's why it helps to have a rule for it.

The rule makes one of the two directions impossible. `ready` can depend on `valid`, but `valid` never depends on `ready`, so there's no way back. It doesn't matter what's on the other side, or how many modules there are in a row: `valid` only depends on things that come before it, and `ready` can use all of it.

There are two things to look out for:

- **It's about every `ready`, not only the one of the same stream.** If a module has two outputs, `valid` of the first one must not depend on `ready` of the second one either. We'll see an example [later](#putting-streams-together).
- **The rule can't help if the streams themselves go in a circle,** for example if a module sends some of its results back to its own input. In this case, `valid` depends on itself, and so does `ready`. You need a register in both paths. The next two sections have the modules for that.

The good news is that Silicon does look for combinational loops. If it finds one, you get an error that lists the signals in the loop. It needs to see the whole loop for that though: if you only elaborate the `PoliteSource`, there's nothing wrong with it.

By the way, a register for `ready` in the source would get rid of the loop, but not of the deadlock. The source would still be waiting for a sink that's waiting for the source, only without an error message.

# Adding a register

The `Inverter` has a problem: everything in it is combinational. If you put ten of them in a row, you get a long path for the data and an equally long one for `ready` in the other direction. So sooner or later, you'll need a register. You can't put a stream into a `Reg`, because `ready` goes the wrong way. You need some logic that knows if there's something in the register:

```python
class RegisteredInverter(si.Module):
    clk = si.ClkPort()
    rst = si.RstPort()
    input_port = si.Input(Samples)
    output_port = si.Output(Samples)

    def body(self):
        full = si.Wire(si.logic)
        self.input_port.ready <<= ~full | self.output_port.ready
        accept = self.input_port.valid & self.input_port.ready
        full <<= si.Reg(accept | (full & ~self.output_port.ready))

        self.output_port.valid <<= full
        self.output_port.data <<= si.Reg(~self.input_port.data, clock_en=accept)
```

Let's read it line by line. We can accept an item if the register is empty, or if its content is leaving right now. The latter is important: without it, we'd only manage an item in every second cycle. The register is full in the next cycle if we accept something now, or if it's full already and nobody takes what's in it.

This pattern comes up all the time, so it's worth remembering. But if a register is all you need, you don't have to write it yourself. `ForwardBuf` does the same without changing the data:

```python
class BufferedInverter(si.Module):
    clk = si.ClkPort()
    rst = si.RstPort()
    input_port = si.Input(Samples)
    output_port = si.Output(Samples)

    def body(self):
        self.inverter = Inverter()
        self.inverter.input_port <<= self.input_port
        self.output_port <<= si.ForwardBuf(self.inverter.output_port)
```

It works for any `ReadyValid` stream, and it finds its clock and reset by itself, as [registers](registers.md) do.

`ForwardBuf` puts a register into the path of `valid` and the data. If you look at `ready` in the `RegisteredInverter`, you see that it still goes straight through from the output to the input. If *that* path is too long, use a `ReverseBuf`. This one normally lets everything through in the same cycle. Only if the sink isn't ready, it puts the item aside, and presents that until it's taken. This way, it doesn't need to know in advance if the sink is ready, and `ready` can come from a register. To cut the paths in both directions, use one after the other, or a FIFO.

# FIFOs

A `Fifo` stores several items, and gives them back in the same order. You only have to tell it how many:

```python
class BufferedSamples(si.Module):
    clk = si.ClkPort()
    rst = si.RstPort()
    input_port = si.Input(Samples)
    output_port = si.Output(Samples)

    def body(self):
        self.output_port <<= si.Fifo(8)(self.input_port)
```

If you're not sure about the two pairs of parentheses: the first one creates the FIFO with its parameters, and the second one connects its input.

Let's see it in action. We send the numbers from 1 to 5, but the sink isn't ready at first:

```python
class BufferedSamplesTest(BufferedSamples):
    def simulate(self):
        def clock_cycle():
            yield 5
            self.clk <<= 1
            yield 5
            self.clk <<= 0

        self.clk <<= 0
        self.rst <<= 1
        self.input_port.valid <<= 0
        self.output_port.ready <<= 0
        yield from clock_cycle()
        self.rst <<= 0

        for cycle in range(1, 9):
            self.input_port.valid <<= int(cycle <= 5)
            self.input_port.data <<= cycle
            self.output_port.ready <<= int(cycle >= 4)
            yield 1
            if self.output_port.valid.sim_value:
                taken = "taken" if self.output_port.ready.sim_value else "waiting"
                print(f"Cycle {cycle}: {self.output_port.data.sim_value} is {taken}")
            else:
                print(f"Cycle {cycle}: nothing")
            yield from clock_cycle()

si.Build.simulation(BufferedSamplesTest, False)
```

```text
Cycle 1: nothing
Cycle 2: 1 is waiting
Cycle 3: 1 is waiting
Cycle 4: 1 is taken
Cycle 5: 2 is taken
Cycle 6: 3 is taken
Cycle 7: 4 is taken
Cycle 8: 5 is taken
```

The first item gets to the output one cycle after it arrived. After that, there's one in every cycle.

A FIFO has a few options:

- `clear` is an input that empties it. You don't have to connect it. It's the only thing that breaks the second rule: if there's an item waiting on the output, it disappears.
- `almost_full` and `almost_empty` are outputs. They only exist if you ask for them, with a number: `si.Fifo(16, almost_full=3)` has an `almost_full` output that's 1 if there's only room for 3 more items or less. This is for sources that can't stop right away. If yours still sends 3 items after it was told to stop, this is what you need. In the same way, `almost_empty=2` is for 2 items or less.
- `flag_logic` selects how these two are implemented. They behave the same either way, so you can ignore this one until you run into timing problems.

If a cycle of delay is too much, there's `ZeroDelayFifo`. If it's empty, an item gets to its output in the same cycle.

This is how the different buffers compare:

| | Delay in cycles | Items | Cuts the path of `valid` and the data | Cuts the path of `ready` |
|---|---|---|---|---|
| `ForwardBuf()` | 1 | 1 | yes | no |
| `ReverseBuf()` | 0 | 1 | no | yes |
| `Fifo(depth)` | 1 | `depth` | yes | yes |
| `ZeroDelayFifo(depth)` | 0 | `depth` | no | yes |

A depth of 1 is the exception, for both kinds of FIFOs. It's a `ForwardBuf` inside, so it doesn't cut the path of `ready`.

There are two more modules, which are mostly useful to test how a design copes with slow neighbours. `DelayLine(n)` is a chain of `n` `ForwardBuf`s. `Pacer(n)` lets at most one item through in every `n` cycles.

# Modules for any stream

`Fifo` doesn't care what the stream carries. You can write modules like that yourself. You already know from [generic modules](generics.md) that ports don't need a type. What's missing is a way to get to the data without knowing the names of the members. `ReadyValid` has methods for that:

- `get_data_members()` returns everything except for `ready` and `valid`, as a `Struct`.
- `set_data_members(values)` does the opposite: it drives the members from such a `Struct`.
- `get_data_member_type()` returns the type of this `Struct`.

This is our register from before, for any stream:

```python
class StreamRegister(si.Module):
    clk = si.ClkPort()
    rst = si.RstPort()
    input_port = si.Input()
    output_port = si.Output()

    def body(self):
        self.output_port.set_net_type(self.input_port.get_net_type())

        full = si.Wire(si.logic)
        self.input_port.ready <<= ~full | self.output_port.ready
        accept = self.input_port.valid & self.input_port.ready
        full <<= si.Reg(accept | (full & ~self.output_port.ready))
        self.output_port.valid <<= full

        data = si.Wire(self.input_port.get_data_member_type())
        data <<= si.Reg(self.input_port.get_data_members(), clock_en=accept)
        self.output_port.set_data_members(data)

class UseStreamRegister(si.Module):
    clk = si.ClkPort()
    rst = si.RstPort()
    input_port = si.Input(Samples)
    output_port = si.Output(Samples)

    def body(self):
        self.output_port <<= StreamRegister(self.input_port)
```

The output has to be of the same type as the input, and it needs that type right at the beginning, because we use its members. That's what `set_net_type` is for. `data` is a `Wire` with a type for the same reason. The [gotchas](gotchas.md) have more about this.

# Putting streams together

If a module needs an item from two streams at the same time, neither of them is allowed to go ahead alone:

```python
class AddStreams(si.Module):
    a = si.Input(Samples)
    b = si.Input(Samples)
    total = si.Output(Samples)

    def body(self):
        self.total.data <<= (self.a.data + self.b.data)[7:0]
        self.total.valid <<= self.a.valid & self.b.valid
        transfer = self.total.valid & self.total.ready
        self.a.ready <<= transfer
        self.b.ready <<= transfer
```

This is where it pays off that `ready` can wait for `valid`. `a` is only accepted if there's something in `b` as well, and the other way around.

The opposite is a bit harder: every item of a single stream should go to two outputs. You could wait until both of them are ready, and use `ready` of each output for `valid` of the other one. That's the loop that I've warned you about, as soon as the sinks wait for `valid`. Instead, offer the item to both of them right away, and remember who has taken it already:

```python
class CopyStream(si.Module):
    clk = si.ClkPort()
    rst = si.RstPort()
    input_port = si.Input(Samples)
    a = si.Output(Samples)
    b = si.Output(Samples)

    def body(self):
        a_done = si.Wire(si.logic)
        b_done = si.Wire(si.logic)
        self.a.data <<= self.input_port.data
        self.b.data <<= self.input_port.data
        self.a.valid <<= self.input_port.valid & ~a_done
        self.b.valid <<= self.input_port.valid & ~b_done

        a_finished = a_done | self.a.ready
        b_finished = b_done | self.b.ready
        self.input_port.ready <<= a_finished & b_finished
        a_done <<= si.Reg(self.input_port.valid & a_finished & ~b_finished)
        b_done <<= si.Reg(self.input_port.valid & b_finished & ~a_finished)
```

The input moves on when both outputs have the item. If only one of them does, its `done` flag makes sure that it doesn't get the same item again.

# Arbiters

It's a different problem if there are several streams, and they all want to use the same output. Somebody has to decide who's next. That's the job of an *arbiter*. Silicon has three kinds of modules for this, and the names are quite similar, so let's sort them out first:

| You have | Use | What it connects to |
|---|---|---|
| Several streams, and you want a single one | `RVMerge` | streams |
| Several modules that send requests *and wait for the responses* | `FixedPriorityRVArbiter`, `RoundRobinRVArbiter`, `StickyFixedPriorityRVArbiter` | a stream of requests and a stream of responses for each |
| Something else that needs a decision | `FixedPriorityArbiter`, `RoundRobinArbiter`, `StickyFixedPriorityArbiter` | single bits |

The ones with `RV` in their name know about `ReadyValid` streams. The ones without it don't: they only make a decision, and it's up to you to do something with it. The first two kinds have one of those inside.

## Merging streams

`RVMerge` is the simplest one to use:

```python
class MergeSamples(si.Module):
    clk = si.ClkPort()
    rst = si.RstPort()
    urgent = si.Input(Samples)
    normal = si.Input(Samples)
    output_port = si.Output(Samples)

    def body(self):
        self.output_port <<= si.RVMerge()(self.urgent, self.normal)
```

You can connect as many streams as you like, as long as they are of the same type. If several of them have something to send, the first one wins. That's not always what you want: if `urgent` is always busy, `normal` never gets its turn. The parameter of `RVMerge` changes how it decides, and it's one of the three plain arbiters:

- `si.FixedPriorityArbiter` is the default. The first input is the most important one.
- `si.RoundRobinArbiter` takes turns, so nobody has to wait forever.
- `si.StickyFixedPriorityArbiter` has priorities too, but it stays with the winner for as long as that has something to send, even for several transfers. Be careful with this one: if the winner always has something to send, the others never get their turn, no matter how important they are.

So this one treats both of its inputs equally:

```python
class TakeTurns(si.Module):
    clk = si.ClkPort()
    rst = si.RstPort()
    a = si.Input(Samples)
    b = si.Input(Samples)
    output_port = si.Output(Samples)
    from_b = si.Output(si.logic)

    def body(self):
        self.merge = si.RVMerge(si.RoundRobinArbiter)
        self.output_port <<= self.merge(self.a, self.b)
        self.from_b <<= self.merge.grant
```

The `grant` output tells you where the item on the output comes from: it's 0 for the first input, 1 for the second one, and so on.

There's no delay in `RVMerge`, and it follows the rules: once an item is on the output, it stays there until it's taken, even if a more important one shows up.

## Requests and responses

If the streams are requests, for example to a memory, then merging them is only half of the job. There are responses as well, and every one of them has to find its way back to where the request came from. `RVMerge` can't do that, but the `RV` arbiters can:

```python
class ReadRequest(si.ReadyValid):
    addr = si.Unsigned(16)

class ReadResponse(si.ReadyValid):
    data = si.Unsigned(32)

class SharedMemoryPort(si.Module):
    clk = si.ClkPort()
    rst = si.RstPort()
    cpu_request = si.Input(ReadRequest)
    cpu_response = si.Output(ReadResponse)
    dma_request = si.Input(ReadRequest)
    dma_response = si.Output(ReadResponse)
    memory_request = si.Output(ReadRequest)
    memory_response = si.Input(ReadResponse)

    def body(self):
        self.arbiter = si.FixedPriorityRVArbiter(ReadRequest, ReadResponse, 4)
        cpu = self.arbiter.get_client("cpu", priority=0)
        cpu.request <<= self.cpu_request
        self.cpu_response <<= cpu.response
        dma = self.arbiter.get_client("dma", priority=1)
        dma.request <<= self.dma_request
        self.dma_response <<= dma.response

        self.memory_request <<= self.arbiter.output_request
        self.arbiter.output_response <<= self.memory_response
```

You add clients with `get_client`. Each of them has a name and a priority, where the lowest number is the most important one. The last parameter of the arbiter, 4 in this case, is the number of requests that can be waiting for their response at the same time. The arbiter remembers where they came from in a FIFO of that size. This means that the responses must come back in the order of the requests.

The arbiter has these ports. Each of them is a whole stream, with its own `ready` and `valid`:

- `request` and `response` of each client: these are for the modules that share something.
- `output_request` and `output_response`: these are for the module that they share, the memory in this case. It doesn't have to know that there's more than one client.

`FixedPriorityRVArbiter` is one of three. They decide in the same way as the plain arbiters that they are named after. `RoundRobinRVArbiter` takes turns, and `StickyFixedPriorityRVArbiter` stays with the winner. All of them have the same parameters and need a priority for each client, even though `RoundRobinRVArbiter` ignores it.

As with `RVMerge`, a request stays on the output until it's taken, so you don't have to worry about the second rule.

## Plain arbiters

If neither of these two fit, you can use the arbiters without the `RV` directly. They don't have to be about streams at all: anything that can only be used by one at a time needs one. Here's one for three push buttons, where only one of the lights can be on:

```python
class Buttons(si.Module):
    buttons = si.Input(si.Unsigned(3))
    lights = si.Output(si.Unsigned(3))

    def body(self):
        winner = si.FixedPriorityArbiter(arbitration_order=(2, 0, 1))(self.buttons)
        self.lights <<= si.Select(self.buttons != 0, 0, (si.Unsigned(3)(1) << winner)[2:0])
```

There's no `ready` and no `valid` here. The input of the arbiter is a number, with one bit for each *requestor*, that is, for everyone who wants something. The output is called `grant`, and it's the index of the winner. If nobody wants anything, there's still something on `grant`, it just doesn't mean anything. `arbitration_order` lists the indices of the bits, the most important one first. `RoundRobinArbiter` ignores it.

In this example, there's a new decision all the time: the light changes as soon as a more important button is pressed. For a stream, that would be wrong. The arbiter has to stay with its decision until the transfer. But it can't see any transfer, because it only gets a few bits, and not the streams themselves. So you have to tell it, with an input called `advance`: "the winner is done, you can make a new decision now". This is an `RVMerge` for two streams, written by hand:

```python
class MergeByHand(si.Module):
    clk = si.ClkPort()
    rst = si.RstPort()
    urgent = si.Input(Samples)
    normal = si.Input(Samples)
    output_port = si.Output(Samples)

    def body(self):
        requestors = si.concat(self.normal.valid, self.urgent.valid)
        transfer = self.output_port.valid & self.output_port.ready
        selected = si.FixedPriorityArbiter(arbitration_order=(0, 1))(requestors, transfer)

        self.output_port.data <<= si.Select(selected, self.urgent.data, self.normal.data)
        self.output_port.valid <<= si.Select(selected, self.urgent.valid, self.normal.valid)
        self.urgent.ready <<= self.output_port.ready & (selected == 0)
        self.normal.ready <<= self.output_port.ready & (selected == 1)
```

(`concat` puts its last argument into the lowest bit, so `urgent` is bit 0.) The second input of the arbiter is `advance`. If you forget it, `urgent` pushes `normal` off the output while that's still waiting for its transfer, and the data changes under the nose of the sink. `RVMerge` and the `RV` arbiters connect `advance` by themselves, and that's the main reason to prefer them for streams.

`RoundRobinArbiter` works the same way. `StickyFixedPriorityArbiter` has no `advance`, as it never leaves the winner anyway while that has something to send.

If you use `advance`, or one of the other two arbiters, you need a clock as well. Only the `FixedPriorityArbiter` without `advance` works without one.

# From one clock to another

If the source and the sink have different clocks, things get dangerous. A flip-flop needs its input to be stable around the clock edge. A signal from another clock domain doesn't know about that, and changes whenever it likes. If it does so at the wrong moment, the output of the flip-flop can be stuck between 0 and 1 for a while. It's *metastable*. It settles eventually, but nobody knows when and to which value.

The usual solution for a single bit is a chain of registers. The first one might become metastable, but it has a whole cycle to settle before the next one looks at it. That's a `CdcReg`:

```python
class SyncButton(si.Module):
    clk = si.ClkPort()
    button = si.Input(si.logic)
    pressed = si.Output(si.logic)

    def body(self):
        self.pressed <<= si.CdcReg()(self.button)
```

It has two stages. `si.CdcReg(stages=3)` makes that three, for very fast clocks. There are a few things to look out for:

- The input has to come directly from a register in the other clock domain, or from a pin. The output of a gate can have short glitches, and you might capture one of those.
- Every value must be there for more than a cycle of the destination's clock, or it might get lost.
- **Never use it for a number.** The bits don't arrive at the same time. If a counter goes from 7 to 8, all four bits change, and you could see any value anywhere from 0 to 15 for a cycle.

There's a trick for counters: *Gray code* is a different way to write numbers, where only a single bit changes from each one to the next. `si.CdcCounter(length)` is a counter that uses this internally. Its `increment` and `decrement` inputs and `input_count` belong to one clock, and `output_count` to the other one.

For everything else, use a `CdcFifo`. It has all the difficult parts inside, and to the outside, it's just a FIFO:

```python
class CrossClocks(si.Module):
    input_clk = si.ClkPort()
    input_rst = si.RstPort()
    output_clk = si.ClkPort()
    output_rst = si.RstPort()
    input_port = si.Input(Samples)
    output_port = si.Output(Samples)

    def body(self):
        self.output_port <<= si.CdcFifo(16)(self.input_port)
```

It finds its clocks and resets by their names, just as every other module, but it needs two of each. If yours are called something else, connect them to `input_clock_port`, `input_reset_port`, `output_clock_port` and `output_reset_port`.

A few things are different from a normal `Fifo`:

- The depth must be a power of two. Each side learns about the other one with a delay, so don't make it too small: 8 is the minimum if you want to transfer an item in every cycle.
- Both sides have to be in reset at the same time, for at least two cycles of the faster clock.
- `almost_full` belongs to the clock of the input, `almost_empty` and `clear` to the one of the output. They can be late, but they are always on the safe side.

> Side-bar: The simulator doesn't know about metastability. A missing synchronizer works perfectly in simulation, and fails once a day in the real hardware. Your FPGA or ASIC tools also need timing constraints for the signals that cross between the clocks. Silicon doesn't generate those.

# Summary

1. A transfer happens if `valid` and `ready` are both 1 at the clock edge. Subclass `si.ReadyValid` to describe what a stream carries.
2. `valid` doesn't wait for `ready`, and it stays with its data until the transfer. `ready` can do anything. This prevents deadlocks and combinational loops.
3. `ForwardBuf` puts a register into the path of `valid` and the data, `ReverseBuf` cuts the path of `ready`. A `Fifo` does both.
4. `get_data_members` and `set_data_members` make it possible to write modules for any stream.
5. `RVMerge` merges several streams into one. For requests that have a response, use an `RV` arbiter, such as `FixedPriorityRVArbiter`. The arbiters without `RV` only make a decision. They don't know about streams, so they need `advance`.
6. Use `CdcReg` for a single bit from another clock, and `CdcFifo` for a stream.
