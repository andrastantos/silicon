#!/usr/bin/python3
"""
Tests for simulations that don't save a waveform
"""
import sys
from pathlib import Path
sys.path.append(str(Path(__file__).parent / ".."))

import pytest
from silicon import *
from silicon.exceptions import SimulationException

def make_top(results, fail=False):
    class Top(Module):
        def body(self):
            self.clk = Wire(logic)
            self.rst = Wire(logic)
            self.count = Wire(Unsigned(4))
            self.count <<= Reg((self.count + 1)[3:0])

        def simulate(self, simulator):
            self.rst <<= 1
            for cycle in range(6):
                self.clk <<= 0
                yield 5
                self.clk <<= 1
                yield 5
                self.rst <<= 0
                results.append((simulator.now, self.count.sim_value, self.count.get_sim_edge()))
            simulator.sim_assert(not fail, "failed on purpose")
    return Top

@pytest.mark.parametrize("compiled", (True, False))
def test_same_results(tmp_path, monkeypatch, compiled):
    monkeypatch.chdir(tmp_path)
    all_results = []
    end_times = []
    for vcd in ("test.vcd", False):
        results = []
        with Netlist().elaborate() as netlist:
            make_top(results)()
        end_times.append(netlist.simulate(vcd, compiled=compiled))
        all_results.append(results)
    assert [value for _, value, _ in all_results[0]] == [0, 1, 2, 3, 4, 5]
    assert all_results[0] == all_results[1]
    assert end_times == [60, 60]
    assert [file.name for file in tmp_path.iterdir()] == ["test.vcd"]

def test_build(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    results = []
    Build.simulation(make_top(results), False)
    assert len(results) == 6
    assert list(tmp_path.iterdir()) == []
    # The default is still the name of the class
    Build.simulation(make_top(results))
    assert [file.name for file in tmp_path.iterdir()] == ["top"]

def test_failure(tmp_path, monkeypatch):
    """
    The same netlist can be simulated again after a failure
    """
    monkeypatch.chdir(tmp_path)
    results = []
    with Netlist().elaborate() as netlist:
        make_top(results, fail=True)()
    for _ in range(2):
        with pytest.raises(SimulationException, match="failed on purpose"):
            netlist.simulate(False)
    assert len(results) == 12
    assert list(tmp_path.iterdir()) == []

if __name__ == "__main__":
    pytest.main([__file__])
