# Silicon

[![Checkin tests](https://github.com/andrastantos/silicon/actions/workflows/python-checkin.yml/badge.svg)](https://github.com/andrastantos/silicon/actions/workflows/python-checkin.yml)

Silicon is a Python library for describing digital hardware. You write your design in Python, test it with the built-in simulator, and generate SystemVerilog for your FPGA or ASIC tools.

# What it looks like

This module calculates the average of the last two samples:

```python
import silicon as si

class Average(si.Module):
    clk = si.ClkPort()
    sample = si.Input(si.Unsigned(8))
    average = si.Output()

    def body(self):
        previous = si.Reg(self.sample)
        self.average <<= (self.sample + previous) >> 1
```

There are no bit widths in the calculation, and no type for the output. Silicon knows the range of every number, so the sum gets the ninth bit that it needs, and the average has eight bits again.

To generate the SystemVerilog code, you only need a single line:

```python
si.Build.generate_rtl(Average, "average.sv")
```

The result is meant to be read by humans. It has the same structure and the same names as your design:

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

A test-bench is Python as well, so you can use everything that Python has to offer:

```python
class AverageTest(Average):
    def simulate(self):
        self.clk <<= 0
        last = None
        for sample in (10, 20, 255, 255):
            self.sample <<= sample
            yield 5
            if last is not None:
                assert self.average == (sample + last) // 2
                print(f"The average of {last} and {sample} is {self.average}")
            self.clk <<= 1
            yield 5
            self.clk <<= 0
            last = sample

si.Build.simulation(AverageTest, "average.vcd")
```

```text
The average of 10 and 20 is 15
The average of 20 and 255 is 137
The average of 255 and 255 is 255
```

# What you get

- **Types that take care of themselves.** Numbers are ranges, results are always wide enough, and nothing gets lost without an error. Most modules work for any type of input.
- **Structs, arrays and interfaces** that work with registers and selectors as a whole.
- **Generic modules** with all the power of Python: loops, functions, classes, and parameters of any kind.
- **A library** with memories, FIFOs, arbiters, state machines, clock domain crossings, and registers for an APB bus.
- **A simulator** that writes waveforms as VCD files. Your test-benches can use `pytest`, or any other Python library.
- **Assertions** in your design that are checked by the simulator, and become assertions in the generated code.
- **Readable SystemVerilog**, with the attributes for Vivado, Quartus, Gowin and Yosys if you need them.

# Status

Silicon works, but there's no official release yet. What's in the repository is the latest version, and details of it can still change. If you start a larger project, it's a good idea to stay with one version, and only update when you want to.

Every change has to pass more than 3000 tests. Many of them run the generated code in Icarus Verilog, and compare the results with Silicon's own simulator.

Some things are still missing. These are the ones that you're the most likely to run into:

- The only output is SystemVerilog. There's no VHDL.
- The reset of a register is synchronous.
- Memories don't have byte enables.
- You can use existing Verilog modules, but you can't set their parameters without a small wrapper.

If you find a bug, please open an [issue](https://github.com/andrastantos/silicon/issues).

# Getting started

You need Python 3.12 or later. There's no package to install yet, so clone the repository and tell Python where it is:

```shell
git clone https://github.com/andrastantos/silicon.git
pip install -r silicon/silicon/requirements.txt
export PYTHONPATH=$PWD/silicon
```

These are optional:

- [Icarus Verilog](https://steveicarus.github.io/iverilog/): if it's installed, `generate_rtl` uses it to check the generated code.
- [Graphviz](https://graphviz.org/): draws the diagrams of state machines.
- [GTKWave](https://gtkwave.github.io/gtkwave/) or [Surfer](https://surfer-project.org/): show you the waveforms.

# Documentation

The **[user guide](docs/guide/README.md)** starts with a full adder, and goes on from there, one topic at a time. It assumes that you know the basics of Python and Verilog.

If you're in a hurry, have a look at the [quick reference](docs/guide/quick_reference.md). It has a table that shows how to write the things you know from Verilog. The [gotchas](docs/guide/gotchas.md) are about what's different.

If you want to know how Silicon itself works, or want to change it, read [How Silicon works](docs/internals/README.md).

The [examples](examples) directory has larger designs as well: an FFT, and some of the chips of the Amstrad CPC 6128 home computer. Not all of these are finished.

# Running the tests

```shell
cd unit_tests
pytest
```

The tests compare the generated code with known good results, and run all the examples in the documentation. Some of them need Icarus Verilog.

# License

Silicon has a [BSD 3-Clause License](LICENSE).
