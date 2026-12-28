#!/usr/bin/python3
import gc
import os
import sys
import weakref
from pathlib import Path

sys.path.append(str(Path(__file__).parent))
sys.path.append(str(Path(__file__).parent / ".."))

from silicon import *
from silicon.back_end import StrStream
from silicon.utils import Context
import pytest

"""
Nothing should hold on to a netlist, once it's not used anymore: both memory use and run-time would increase with every new design
"""

class _Pair(Struct):
    x = Unsigned(8)
    w = Unsigned(8)

class _Leaf(Module):
    clk = ClkPort()
    a = Input()
    y = Output()
    def body(self):
        self.y <<= Reg(self.a)

def _top(fail_at=None):
    class Top(Module):
        clk = Input(logic)
        p = Input(_Pair)
        q = Output(_Pair)
        def body(self):
            leaf = _Leaf()
            leaf.a <<= self.p
            self.q <<= leaf.y
        def simulate(self):
            for i in range(3):
                if i == fail_at:
                    raise ValueError("on purpose")
                self.clk <<= 0
                self.p.x <<= i
                self.p.w <<= 5
                yield 5
                self.clk <<= 1
                yield 5
                assert self.q.x.sim_value == i
    return Top

def _elaborate(top_class):
    with Netlist().elaborate() as netlist:
        top_class()
    return netlist

def _assert_freed(references):
    gc.collect()
    assert [reference() for reference in references] == [None] * len(references)

@pytest.mark.parametrize("mode", ["elaborate", "rtl", "sim"])
def test_netlist_is_freed(mode):
    def run():
        netlist = _elaborate(_top())
        if mode == "rtl":
            netlist.generate(SystemVerilog(StrStream()))
        elif mode == "sim":
            netlist.simulate(os.devnull)
        return weakref.ref(netlist), weakref.ref(netlist.top_level)
    _assert_freed(run())

@pytest.mark.parametrize("fail_at", [0, 1])
def test_failed_simulation(fail_at, tmp_path):
    """'fail_at' 0 is before the first 'yield', while the simulator is still starting up"""
    def run():
        netlist = _elaborate(_top(fail_at))
        for _ in range(2): # Must be possible to start over
            try:
                netlist.simulate(tmp_path / "test.vcd")
            except ValueError as ex:
                assert "on purpose" in str(ex)
            else:
                assert False, "Should have failed"
            assert Context.current() is None
            assert netlist.simulator_context is None
        return weakref.ref(netlist), weakref.ref(netlist.top_level)
    _assert_freed(run())
    # The next one must not be affected
    _elaborate(_top()).simulate(os.devnull)

def test_vcd_file_is_closed(tmp_path):
    """The complete file must be there right after the simulation, even if the netlist is still alive"""
    netlist = _elaborate(_top())
    end_time = netlist.simulate(tmp_path / "test.vcd")
    vcd = (tmp_path / "test.vcd").read_text()
    assert f"#{end_time}" in vcd.split("\n")

def test_user_vcd_stream_stays_open(tmp_path):
    """A file opened by the user is not ours to close"""
    from silicon.simulator import Simulator
    netlist = _elaborate(_top())
    with open(tmp_path / "test.vcd", "w") as stream:
        with Simulator(netlist, stream) as context:
            context.dump_signals()
            context.simulate()
        assert not stream.closed
def test_module_class_is_freed():
    """
    The signature of 'construct' is remembered, but that shouldn't keep the class alive, even if a default value refers to it
    """
    def run():
        class Generic(GenericModule):
            a = Input(logic)
            y = Output(logic)
            def construct(self, kind=None):
                self.kind = kind
            def body(self):
                self.y <<= self.a
        Generic.construct.__defaults__ = (Generic, )

        class Top(Module):
            a = Input(logic)
            y = Output(logic)
            def body(self):
                self.no_args = Generic()
                self.with_arg = Generic(1)
                self.y <<= self.no_args(self.with_arg(self.a))
        with Netlist().elaborate():
            top = Top()
        assert top.no_args.kind is Generic
        assert top.with_arg.kind == 1
        return weakref.ref(Generic),

    _assert_freed(run())


if __name__ == "__main__":
    pytest.main([__file__])
