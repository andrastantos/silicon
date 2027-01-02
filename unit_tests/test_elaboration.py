#!/usr/bin/python3
import inspect
import os
import re
import sys
from pathlib import Path
from typing import *

sys.path.append(str(Path(__file__).parent))
sys.path.append(str(Path(__file__).parent / ".."))

from silicon import *
from silicon.back_end import StrStream
from silicon.port import Junction
import shutil
import pytest

"""
Elaboration has to deal with modules with a lot of sub-modules in reasonable time
"""

class _Stage(Module):
    a = Input()
    b = Input()
    y = Output()
    def body(self):
        self.y <<= self.a ^ self.b

def _chain(length: int, backwards: bool):
    class Chain(Module):
        a = Input(Unsigned(8))
        b = Input(Unsigned(8))
        y = Output(Unsigned(8))
        def body(self):
            stages = [_Stage() for _ in range(length)]
            order = range(length)
            for idx in reversed(order) if backwards else order:
                stages[idx].a <<= self.a if idx == 0 else stages[idx - 1].y
                stages[idx].b <<= self.b
            self.y <<= stages[-1].y
    return Chain

def _elaborate(top_class):
    with Netlist().elaborate() as netlist:
        top = top_class()
    return netlist, top

@pytest.mark.parametrize("backwards", [False, True])
def test_long_chain(backwards, monkeypatch):
    """
    The type of each stage is only known once the previous one is elaborated. The work has to be proportional to the length of
    the chain, not to its square. Counts function calls instead of measuring time to be reliable.
    """
    calls = 0
    original = Junction.get_local_sinks
    def counted(self, *args, **kwargs):
        nonlocal calls
        calls += 1
        return original(self, *args, **kwargs)
    monkeypatch.setattr(Junction, "get_local_sinks", counted)

    counts = []
    for length in (20, 40):
        calls = 0
        _, top = _elaborate(_chain(length, backwards))
        assert top.y.get_net_type() is Unsigned(8)
        counts.append(calls)
    assert counts[0] > 0
    assert counts[1] < counts[0] * 2.5

def test_chain_with_feedback():
    """Types must also get through wires and registers used before they are driven, and to members of structs"""
    class Pair(Struct):
        x = Unsigned(8)
        w = Unsigned(8)
    class Swap(Module):
        p = Input()
        q = Output()
        def body(self):
            swapped = Wire(self.p.get_net_type())
            swapped.x <<= self.p.w
            swapped.w <<= self.p.x
            self.q <<= swapped
    results = []
    class Top(Module):
        clk = ClkPort()
        p = Input(Pair)
        q = Output(Pair)
        def body(self):
            feedback = Wire(Unsigned(8))
            untyped = Wire()
            swap1 = Swap()
            swap1.p <<= self.p
            swap2 = Swap()
            untyped <<= swap1.q
            swap2.p <<= untyped
            stage = _Stage()
            stage.a <<= feedback
            stage.b <<= feedback # Shared source: always gives 0
            feedback <<= Reg(swap2.q.x if swap2.q.is_specialized() else self.p.x)
            result = Wire(Pair)
            result.x <<= feedback
            result.w <<= stage.y
            self.q <<= result
            self.r = Wire(Pair)
            self.r <<= swap2.q
        def simulate(self):
            for i in range(5):
                self.clk <<= 0
                self.p.x <<= i + 1
                self.p.w <<= 100 + i
                yield 5
                self.clk <<= 1
                yield 5
                results.append(tuple(int(value.sim_value) for value in (self.q.x, self.q.w, self.r.x, self.r.w)))
    netlist, _ = _elaborate(Top)
    netlist.simulate(os.devnull)
    assert results == [(i + 1, 0, i + 1, 100 + i) for i in range(5)]

def test_untyped_wire_loop():
    """There's no way to tell the type here, but that needs to be reported"""
    class Top(Module):
        b = Input(Unsigned(8))
        y = Output(Unsigned(8))
        def body(self):
            wire1 = Wire()
            wire2 = Wire()
            wire1 <<= wire2
            wire2 <<= wire1
            stage = _Stage()
            stage.a <<= wire1
            stage.b <<= self.b
            self.y <<= stage.y
    with pytest.raises(SyntaxErrorException, match="Can't determine net types"):
        _elaborate(Top)

class _DefaultInput(Module):
    a = Input(Unsigned(4))
    b = Input(default_value=3)
    y = Output()
    def body(self):
        self.y <<= self.a + self.b

class _OnlyDefaultInput(Module):
    b = Input(default_value=3)
    y = Output()
    def body(self):
        self.y <<= self.b

@pytest.mark.parametrize("sub_class, expected", ((_DefaultInput, 8), (_OnlyDefaultInput, 3)))
def test_untyped_default_value(sub_class, expected: int):
    """
    An untyped, unconnected input gets its type from its default value, even if nothing else is left to elaborate
    """
    results = []
    class Top(Module):
        a = Input(Unsigned(4))
        y = Output(Unsigned(8))
        def body(self):
            self.sub = sub_class()
            if sub_class is _DefaultInput:
                self.sub.a <<= self.a
            self.y <<= self.sub.y
        def simulate(self):
            self.a <<= 5
            yield 10
            results.append(self.y.sim_value)

    netlist, _ = _elaborate(Top)
    rtl = StrStream()
    netlist.generate(SystemVerilog(rtl))
    assert "2'h3" in str(rtl)
    netlist.simulate(os.devnull)
    assert results == [expected]

def test_untyped_input_error():
    """An input without a type, a source or a default value is an error, which names the input"""
    class Top(Module):
        y = Output(Unsigned(8))
        def body(self):
            self.stage = _Stage()
            self.y <<= self.stage.y

    with pytest.raises(SyntaxErrorException) as error:
        _elaborate(Top)
    message = " ".join(str(error.value).split())
    assert "Can't determine net types for" in message and "Top.stage.a" in message and "Top.stage.b" in message


@pytest.mark.parametrize("difference, shared", [
    ("nothing", True),
    ("port type", False),
    ("port count", False),
    ("wire type", False),
    ("sub-module", False),
    ("argument", False),
    ("keyword argument", False),
    ("unhashable argument", False),
])
def test_shared_module_body(difference: str, shared: bool):
    """
    Instances of a module only share the generated body if there's no difference between them. The instances only differ in a
    single thing each time.
    """
    class Leaf(GenericModule):
        in1 = Input()
        out1 = Output(logic)

        def construct(self, *args, **kwargs):
            # The first instance is the reference: the second one is different from that
            self.is_different = len(leaf_data) > 0
            leaf_data.append(self)
            if difference == "port count" and self.is_different:
                self.in2 = Input(logic, default_value=0)

        def body(self):
            if difference == "wire type":
                self.unused = Wire(Unsigned(5 if self.is_different else 3))
            elif difference == "sub-module":
                self.out1 <<= self.in1[0] | self.in1[1] if self.is_different else self.in1[0] & self.in1[1]

    leaf_data = []

    class top(Module):
        a = Input(Unsigned(8))
        b = Input(Unsigned(4))
        x = Output(logic)
        y = Output(logic)

        def body(self):
            if difference == "argument":
                self.first, self.second = Leaf(1), Leaf(2)
            elif difference == "keyword argument":
                self.first, self.second = Leaf(value=1), Leaf(value=2)
            elif difference == "unhashable argument":
                self.first, self.second = Leaf(value=[1, 2]), Leaf(value=[1, 3])
            else:
                self.first, self.second = Leaf(value=[1, 2]), Leaf(value=[1, 2])
            self.first.in1 <<= self.a
            self.second.in1 <<= self.b if difference == "port type" else self.a
            self.x <<= self.first.out1
            self.y <<= self.second.out1

    with Netlist().elaborate() as netlist:
        inst = top()
    first_name = netlist.get_module_class_name(inst.first)
    second_name = netlist.get_module_class_name(inst.second)
    assert (first_name == second_name) == shared
    netlist.lint()

@pytest.mark.parametrize("name", ("fn", "cls", "do_trace", "is_body", "true_module", "supersetattr", "args", "kwargs", "name", "stages"))
def test_parameter_names(name):
    """The parameters of 'construct' can have any name, even the ones that Silicon uses internally"""
    # The name of a parameter can't be variable in Python, so these have to be created from their source code
    namespace = dict(globals())
    exec(f"""
class Add(GenericModule):
    in_a = Input()
    out_a = Output()
    def construct(self, {name}):
        self.amount = {name}
    def body(self):
        self.out_a <<= self.in_a + self.amount

class top(Module):
    in_a = Input(Unsigned(8))
    out_a = Output()
    def body(self):
        self.out_a <<= Add({name}=3)(self.in_a)

class Bits(NetTypeFactory, net_type=Struct):
    @classmethod
    def construct(factory, net_type, {name}):
        if net_type is not None:
            net_type.add_member("data", Unsigned({name}))
        return "Bits", {name}
""", namespace)
    with Netlist().elaborate():
        top_inst = namespace["top"]()
    assert top_inst.out_a.get_net_type().max_val == 255 + 3
    assert namespace["Bits"](**{name: 3}) is namespace["Bits"](3)

def test_shared_module_body_order():
    """
    The variants of a module are numbered in the order of their first instance, and later instances find the right one
    """
    widths = (8, 4, 8, 6, 4, 6, 8)

    class Leaf(Module):
        in1 = Input()
        out1 = Output()

        def body(self):
            self.out1 <<= self.in1

    class top(Module):
        a = Input(Unsigned(8))
        outputs = Output(Unsigned(64))

        def body(self):
            self.instances = []
            for width in widths:
                leaf = Leaf()
                leaf.in1 <<= self.a[width-1:0]
                self.instances.append(leaf)
            self.outputs <<= concat(*(leaf.out1 for leaf in self.instances))

    with Netlist().elaborate() as netlist:
        inst = top()
    names = [netlist.get_module_class_name(leaf) for leaf in inst.instances]
    assert names == ["Leaf", "Leaf_2", "Leaf", "Leaf_3", "Leaf_2", "Leaf_3", "Leaf"]

@pytest.mark.parametrize("connected", ((True, False, True, False), (False, True, False, True)))
@pytest.mark.parametrize("port_type", (RstPort, lambda: Input(logic, can_be_deleted=True), lambda: Input(logic)))
def test_shared_module_body_unconnected_input(port_type, connected):
    """
    Instances can only share a body if they have the same inputs connected
    """
    class Leaf(Module):
        in1 = Input(logic)
        option = port_type()
        out1 = Output(logic)

        def body(self):
            # The same kind of gate both times: only the connections are different
            self.out1 <<= self.in1 & (self.option if self.option.has_driver() else self.in1)

    class top(Module):
        a = Input(logic)
        b = Input(logic)
        outputs = Output(Unsigned(len(connected)))

        def body(self):
            self.instances = []
            for is_connected in connected:
                leaf = Leaf()
                leaf.in1 <<= self.a
                if is_connected:
                    leaf.option <<= self.b
                self.instances.append(leaf)
            self.outputs <<= concat(*(leaf.out1 for leaf in self.instances))

    with Netlist().elaborate() as netlist:
        inst = top()
    names = [netlist.get_module_class_name(leaf) for leaf in inst.instances]
    assert names == ["Leaf", "Leaf_2", "Leaf", "Leaf_2"]

@pytest.mark.parametrize("second, shared", (
    (Constant(Unsigned(2), 3), True),
    (Constant(Unsigned(2), 2), False),
    (Constant(Unsigned(4), 3), False),
    (Constant(Unsigned(2), None), False),
))
def test_shared_module_body_constants(second, shared):
    """
    Constants are the same if both their types and their values are
    """
    class Leaf(Module):
        in1 = Input(Unsigned(4))
        out1 = Output(Unsigned(4))

        def construct(self):
            self._constants = []

        def body(self):
            self.out1 <<= self.in1 ^ self._constants[0]

    class top(Module):
        a = Input(Unsigned(4))
        x = Output(Unsigned(4))
        y = Output(Unsigned(4))

        def body(self):
            self.first = Leaf()
            self.first._constants.append(Constant(Unsigned(2), 3))
            self.second = Leaf()
            self.second._constants.append(second)
            self.x <<= self.first(self.a)
            self.y <<= self.second(self.a)

    with Netlist().elaborate() as netlist:
        inst = top()
    assert (netlist.get_module_class_name(inst.first) == netlist.get_module_class_name(inst.second)) == shared

def test_constant_equality():
    constant = Constant(Unsigned(2), 1)
    assert constant == Constant(Unsigned(2), 1)
    assert hash(constant) == hash(Constant(Unsigned(2), 1))
    for other in (Constant(Unsigned(2), 2), Constant(Unsigned(3), 1), Constant(Unsigned(2), True), Constant(Unsigned(2), None), 1, None):
        assert constant != other

class _OptionalStruct(Struct):
    x = Unsigned(4)
    y = logic

class _OptionalStream(ReadyValid):
    data = Unsigned(4)

class _OptionalLeaf(Module):
    word = Input(Unsigned(4), can_be_deleted=True)
    stream = Input(_OptionalStream, can_be_deleted=True)
    mandatory = Input(Unsigned(4), default_value=0)
    y = Output(Unsigned(4))
    def body(self):
        value = self.mandatory
        if self.word.has_driver():
            value = value ^ self.word
        if self.stream.has_driver():
            self.stream.ready <<= 1
            value = value ^ self.stream.data
        self.y <<= value

class _MandatoryLeaf(Module):
    a = Input(Unsigned(4))
    y = Output(Unsigned(4))
    def body(self):
        self.y <<= self.a

def _elaborate_unconnected_inputs(use, is_top_level: bool = False) -> Tuple[List[str], str]:
    """
    Elaborates a module that has none of its optional inputs connected, where the body calls 'use'

    Returns the optional inputs that are still on its interface, and the generated code.
    """
    class Middle(Module):
        clk = ClkPort()
        a = Input(Unsigned(4))
        word = Input(Unsigned(4), can_be_deleted=True)
        flag = Input(logic, can_be_deleted=True)
        pair = Input(_OptionalStruct, can_be_deleted=True)
        stream = Input(_OptionalStream, can_be_deleted=True)
        rst = RstPort()
        y = Output(Unsigned(4))
        def body(self):
            self.y <<= use(self)

    class Outer(Module):
        """ Passes everything on """
        clk = ClkPort()
        a = Input(Unsigned(4))
        word = Input(Unsigned(4), can_be_deleted=True)
        flag = Input(logic, can_be_deleted=True)
        pair = Input(_OptionalStruct, can_be_deleted=True)
        stream = Input(_OptionalStream, can_be_deleted=True)
        rst = RstPort()
        y = Output(Unsigned(4))
        def body(self):
            self.middle = Middle()
            self.middle.a <<= self.a
            self.middle.word <<= self.word
            self.middle.flag <<= self.flag
            self.middle.pair <<= self.pair
            self.middle.stream <<= self.stream
            self.middle.rst <<= self.rst
            self.y <<= self.middle.y

    class top(Module):
        clk = ClkPort()
        a = Input(Unsigned(4))
        y = Output(Unsigned(4))
        def body(self):
            self.outer = Outer()
            self.outer.a <<= self.a
            self.y <<= self.outer.y

    with Netlist().elaborate() as netlist:
        inst = Middle() if is_top_level else top()
    rtl = StrStream()
    netlist.generate(SystemVerilog(rtl))
    def get_kept_inputs(module):
        return [name for name in ("word", "flag", "pair", "stream", "rst") if not getattr(module, name).is_deleted()]
    if is_top_level:
        return get_kept_inputs(inst), str(rtl)
    kept_inputs = get_kept_inputs(inst.outer.middle)
    assert get_kept_inputs(inst.outer) == kept_inputs
    return kept_inputs, str(rtl)

def _use_in_wire(module):
    module.copy_of_word = Wire(Unsigned(4))
    module.copy_of_word <<= module.word
    return module.a

def _pass_to(leaf_class, **connections):
    def use(module):
        module.leaf = leaf_class()
        for leaf_port, port in connections.items():
            leaf_input = getattr(module.leaf, leaf_port)
            leaf_input <<= getattr(module, port)
            del leaf_input
        return module.leaf.y
    return use

@pytest.mark.parametrize("name, use", (
    ("word", lambda module: module.a ^ module.word),
    ("word", lambda module: module.word),
    ("word", lambda module: module.a ^ module.word[0]),
    ("word", _use_in_wire),
    ("word", _pass_to(_MandatoryLeaf, a="word")),
    ("pair", lambda module: module.pair.x),
    ("stream", lambda module: module.stream.data),
    ("rst", lambda module: Select(module.rst, module.a, 0)),
))
def test_unconnected_input_used(name: str, use, capfd):
    """
    An optional input without a driver stays on the interface if it's used
    """
    kept_inputs, rtl = _elaborate_unconnected_inputs(use)
    assert kept_inputs == [name]
    assert len(re.findall(rf"^\tinput logic (\[3:0\] )?{name}\w*,?$", rtl, re.MULTILINE)) == {"pair": 4, "stream": 4}.get(name, 2)
    warnings = [line for line in capfd.readouterr().out.splitlines() if line.startswith("WARNING: optional input")]
    assert len(warnings) == 2
    assert f" top.outer.middle.{name} " in warnings[0] and f" top.outer.{name} " in warnings[1]
    # All inputs of the top level are connected
    _elaborate_unconnected_inputs(use, is_top_level=True)
    assert "WARNING: optional input" not in capfd.readouterr().out

@pytest.mark.parametrize("use", (
    lambda module: module.a,
    lambda module: module.a ^ module.word if module.word.has_driver() else module.a,
    lambda module: Reg(module.a), # Has an optional reset, that's connected to 'rst'
    lambda module: Reg(module.a, reset_port=module.flag, clock_en=module.flag),
    _pass_to(_OptionalLeaf, word="word", stream="stream", mandatory="a"),
    _pass_to(_OptionalLeaf, mandatory="word"), # Gets the default value
))
def test_unconnected_input_not_used(use, capfd):
    kept_inputs, rtl = _elaborate_unconnected_inputs(use)
    assert kept_inputs == []
    assert "WARNING: optional input" not in capfd.readouterr().out

@pytest.mark.parametrize("second_name", ["attribute", "variable", "loop variable"])
def test_instance_with_two_names(second_name):
    """
    An instance with more than one name is refused at the end of elaboration, not just when RTL is generated
    """
    lines = []

    class top(Module):
        a = Input(Unsigned(8))
        b = Input(Unsigned(8))
        y = Output(Unsigned(8))
        def body(self):
            stage = _Stage(); lines.append(inspect.currentframe().f_lineno)
            if second_name == "attribute":
                self.other_name = stage
            elif second_name == "variable":
                other_name = stage
            else:
                for other_name in (stage, ):
                    pass
            stage.a <<= self.a
            stage.b <<= self.b
            self.y <<= stage.y

    with pytest.raises(SyntaxErrorException) as exc_info:
        _elaborate(top)
    message = " ".join(str(exc_info.value).split())
    assert "_Stage instance top." in message
    assert f"{Path(__file__).name}:{lines[0]}" in message
    assert "more than one name: other_name, stage." in message

class _Register(Module):
    clk = ClkPort()
    rst = RstPort()
    d = Input(logic)
    q = Output(logic)
    def body(self):
        self.q <<= Reg(self.d)

class _AutoBindTop(Module):
    clk = Input(logic)
    d = Input(logic)
    q = Output(logic)
    other = Input(logic)
    def body(self):
        self.stage = _Register()
        self.stage.d <<= self.d
        self.q <<= self.stage.q

def _get_reset_source(top_class):
    _, top = _elaborate(top_class)
    assert top.stage.clk.get_source() is top.clk
    return top, top.stage.rst.get_source()

def test_auto_bind_to_port():
    class top(_AutoBindTop):
        reset = Input(logic)

    inst, source = _get_reset_source(top)
    assert source is inst.reset

def test_auto_bind_to_property():
    """
    The reset is optional: if it isn't found, there's no error, just no reset
    """
    class top(_AutoBindTop):
        @property
        def rst(self):
            return self.other

    inst, source = _get_reset_source(top)
    assert source is inst.other

def test_auto_bind_to_local_variable():
    """
    Local variables hide attributes of the same name
    """
    class top(_AutoBindTop):
        rst = Input(logic)
        def body(self):
            rst = self.other
            self.stage = _Register()
            self.stage.d <<= self.d
            self.q <<= self.stage.q

    inst, source = _get_reset_source(top)
    assert source is inst.other

@pytest.mark.parametrize("local_value", (5, None, "rst", logic))
def test_auto_bind_ignores_other_local_variables(local_value):
    """
    A local variable that's not a net doesn't hide the port with the same name
    """
    class top(_AutoBindTop):
        rst = Input(logic)
        def body(self):
            rst = local_value
            self.stage = _Register()
            self.stage.d <<= self.d
            self.q <<= self.stage.q

    inst, source = _get_reset_source(top)
    assert source is inst.rst

def test_auto_bind_to_scoped_port():
    """
    The name in a 'with' statement still exists after it, but it's not used any more
    """
    class top(_AutoBindTop):
        rst = Input(logic)
        scoped_q = Output(logic)
        def body(self):
            with self.other as rst:
                self.scoped = _Register()
            self.scoped.d <<= self.d
            self.scoped_q <<= self.scoped.q
            self.stage = _Register()
            self.stage.d <<= self.d
            self.q <<= self.stage.q

    inst, source = _get_reset_source(top)
    assert source is inst.rst
    assert inst.scoped.rst.get_source() is inst.other

def test_auto_bind_to_reassigned_local_variable():
    """
    Each instance uses what the local variable was when it got created, no matter what happens to the variable later
    """
    class top(Module):
        clk = Input(logic)
        a = Input(logic)
        b = Input(logic)
        c = Input(logic)
        d = Input(logic)

        def create(self, name, expected):
            # A function has its own local variables
            clk = self.c
            self.add(name, _Register(), expected)

        def add(self, name, register, expected):
            register.d <<= self.d
            setattr(self, name, register)
            checks.append((name, expected))

        def body(self):
            self.add("r_port", _Register(), "clk")
            for idx, clk in enumerate((self.a, self.c)):
                self.add(f"r_loop_{idx}", _Register(), "ac"[idx])
            self.create("r_function", "c")
            clk = self.a
            self.add("r_first", _Register(), "a")
            clk = self.b
            self.add("r_second", _Register(), "b")
            with self.c as clk:
                self.add("r_with", _Register(), "c")
                with self.a as clk:
                    self.add("r_nested", _Register(), "a")
                self.add("r_after_nested", _Register(), "c")
            self.add("r_after_with", _Register(), "b")
            clk = None
            self.add("r_none", _Register(), "clk")
            clk = self.a
            del clk
            self.add("r_deleted", _Register(), "clk")
            clk = self.b # Too late for all of them

    checks = []
    _, inst = _elaborate(top)
    sources = {name: getattr(inst, name).clk.get_source() for name, _ in checks}
    assert len(sources) == 12
    for name, expected in checks:
        assert sources[name] is getattr(inst, expected), name

def _scope_then_local(top):
    with top.a as rst:
        top.add(_Register(), "a")
    rst = top.a
    top.add(_Register(), "a")

def _scope_with_same_local(top):
    rst = top.a
    with top.a as rst:
        top.add(_Register(), "a")
    top.add(_Register(), "a")

def _scope_with_other_name(top):
    with top.rst as other_name:
        top.add(_Register(), "rst")
    top.add(_Register(), "rst")

def _scopes_in_sequence(top):
    with top.a as rst:
        top.add(_Register(), "a")
    with top.b as rst:
        top.add(_Register(), "b")
    top.add(_Register(), "rst")

def _scopes_in_loop(top):
    for net, name in ((top.a, "a"), (top.b, "b"), (top.a, "a")):
        with net as rst:
            top.add(_Register(), name)
    del net
    top.add(_Register(), "rst")

def _nested_scopes(top):
    with top.a as rst:
        with top.b as rst:
            top.add(_Register(), "b")
        top.add(_Register(), "a")
    top.add(_Register(), "rst")

def _nested_scopes_with_same_net(top):
    with top.a as rst:
        with rst as rst:
            top.add(_Register(), "a")
        top.add(_Register(), "a")
        with rst as reset:
            top.add(_Register(), "a")
        top.add(_Register(), "a")
    top.add(_Register(), "rst")

def _scope_in_called_function(top):
    def inner():
        rst = top.b
        with top.a as rst:
            top.add(_Register(), "a")
        top.add(_Register(), "b")
    with top.a as rst:
        inner()
        top.add(_Register(), "a")
    top.add(_Register(), "rst")

@pytest.mark.parametrize("use_scopes", (
    _scope_then_local, _scope_with_same_local, _scope_with_other_name, _scopes_in_sequence, _scopes_in_loop,
    _nested_scopes, _nested_scopes_with_same_net, _scope_in_called_function
))
def test_auto_bind_after_scopes(use_scopes):
    """
    After a 'with' statement, its name is what it was before. The net itself can still be used through other names.
    """
    class top(Module):
        clk = Input(logic)
        rst = Input(logic)
        a = Input(logic)
        b = Input(logic)
        d = Input(logic)

        def add(self, register, expected):
            register.d <<= self.d
            setattr(self, f"stage_{len(checks)}", register)
            checks.append(expected)

        def body(self):
            use_scopes(self)

    checks = []
    _, inst = _elaborate(top)
    assert len(checks) >= 2
    for idx, expected in enumerate(checks):
        assert getattr(inst, f"stage_{idx}").rst.get_source() is getattr(inst, expected), idx

def test_auto_bind_name_order():
    """
    'rst' is before 'reset' in the list of names, so it's used, even if only 'reset' is a local variable
    """
    class top(_AutoBindTop):
        rst = Input(logic)
        def body(self):
            reset = self.other
            self.stage = _Register()
            self.stage.d <<= self.d
            self.q <<= self.stage.q

    inst, source = _get_reset_source(top)
    assert source is inst.rst

def test_auto_bind_creates_no_ports():
    """
    Looking for something to bind to doesn't create ports on the enclosing module, and ignores things that aren't ports or wires
    """
    class top(_AutoBindTop):
        rst = 5
        def create_named_port_callback(self, name, net_type = None):
            return Input(logic)

    inst, source = _get_reset_source(top)
    assert source is None
    assert set(inst.get_ports().keys()) == {"clk", "d", "q", "other"}

def test_names_from_attributes():
    """
    Instances and wires get the name of the attribute that is created for them in 'construct' or 'body'
    """
    class top(Module):
        a = Input(logic)
        y = Output(logic)

        @property
        def by_property(self):
            return self._hidden

        @by_property.setter
        def by_property(self, value):
            self._hidden = value

        def construct(self):
            self.constructed = _Stage()

        def body(self):
            self.second = _Stage()
            self.first = _Stage()
            self.by_property = _Stage()
            self.my_wire = Wire(logic)
            self.not_hardware = 42
            self.my_wire <<= self.constructed(self.a, self.a)
            self.y <<= self.by_property(self.first(self.second(self.my_wire, self.a), self.a), self.a)

    netlist, inst = _elaborate(top)
    names = {sub_module._impl.get_name() for sub_module in inst.get_sub_modules() if isinstance(sub_module, _Stage)}
    assert names == {"constructed", "first", "second", "_hidden"}
    assert "my_wire" in inst.get_wires()

def _with_default(where, body, **defaults):
    """
    Creates a module with attributes that have a default value, either in the class or set by 'construct'.
    """
    class top(Module):
        a = Input(logic)
        b = Input(logic)
        y = Output(logic)

        def construct(self):
            if where == "construct":
                for name, value in defaults.items():
                    setattr(self, name, value)

    top.body = body
    if where == "class":
        for name, value in defaults.items():
            setattr(top, name, value)
    netlist, inst = _elaborate(top)
    netlist.generate(SystemVerilog(StrStream()))
    return inst, [sub_module._impl.get_name() for sub_module in inst.get_sub_modules() if isinstance(sub_module, _Stage)]

@pytest.mark.parametrize("where", ["class", "construct"])
def test_name_from_attribute_with_default(where):
    def body(self):
        self.stage = _Stage()
        self.y <<= self.stage(self.a, self.b)

    assert _with_default(where, body, stage=None)[1] == ["stage"]

@pytest.mark.parametrize("where", ["class", "construct"])
def test_attribute_with_default_is_not_second_name(where):
    """
    Instances can only have one name, so attributes with a default value only name the ones that have no other name
    """
    def local_variable(self):
        stage = _Stage()
        self.current = stage
        self.y <<= stage(self.a, self.b)

    def new_attribute(self):
        self.current = _Stage()
        self.stage = self.current
        self.y <<= self.stage(self.a, self.b)

    def two_defaults(self):
        self.current = _Stage()
        self.last = self.current
        self.y <<= self.current(self.a, self.b)

    assert _with_default(where, local_variable, current=None)[1] == ["stage"]
    assert _with_default(where, new_attribute, current=None)[1] == ["stage"]
    assert _with_default(where, two_defaults, current=None, last=None)[1] == ["current"]

@pytest.mark.parametrize("where", ["class", "construct"])
def test_attribute_with_default_and_reserved_name(where):
    def body(self):
        self.reg = _Stage()
        self.y <<= self.reg(self.a, self.b)

    assert _with_default(where, body, reg=None)[1] == ["reg1"]

_KEYWORDS = ("within", "input", "output", "module", "wire", "assign", "buf", "event", "table", "untyped", "endcase", "negedge", "unsigned", "join")

@pytest.mark.parametrize("name", _KEYWORDS)
def test_keyword_as_local_name(name):
    """
    Local variables can have a name that's a keyword in SystemVerilog, but the generated code must use something else
    """
    class top(Module):
        a = Input(logic)
        y = Output(logic)
    # There's no other way to have a local variable with a parametrized name
    scope = {"Wire": Wire, "logic": logic}
    exec(f"def body(self):\n    {name} = Wire(logic)\n    {name} <<= ~self.a\n    self.y <<= {name}", scope)
    top.body = scope["body"]

    rtl = StrStream()
    with Netlist().elaborate() as netlist:
        top()
    netlist.generate(SystemVerilog(rtl))
    declared = re.findall(r"^\s*logic\s+(\w+);", str(rtl), re.MULTILINE)
    assert declared == [f"{name}_1"], str(rtl)

@pytest.mark.parametrize("name", _KEYWORDS)
def test_keyword_as_instance_name(name):
    class top(Module):
        a = Input(logic)
        b = Input(logic)
        y = Output(logic)
        def body(self):
            setattr(self, name, _Stage())
            self.y <<= getattr(self, name)(self.a, self.b)

    with pytest.raises(SyntaxErrorException) as error:
        with Netlist().elaborate():
            top()
    assert f"Name {name} is reserved and can't be used" in " ".join(str(error.value).split())

@pytest.mark.parametrize("name", _KEYWORDS)
def test_keyword_as_port_name(name):
    top = type("top", (Module, ), {name: Input(logic), "body": lambda self: None})
    with pytest.raises(SyntaxErrorException) as error:
        with Netlist().elaborate():
            top()
    assert f"uses reserved name as port definition {name}" in " ".join(str(error.value).split())

def _module_and_instance_names(top_class):
    """Returns the module names in the generated code and the ones that are instantiated in top"""
    rtl = StrStream()
    with Netlist().elaborate() as netlist:
        top_class()
    netlist.generate(SystemVerilog(rtl))
    modules = re.findall(r"^module (\w+) \($", str(rtl), re.MULTILINE)
    instances = re.findall(r"^\t(\w+) \w+ \($", str(rtl), re.MULTILINE)
    return modules, instances

@pytest.mark.parametrize("name", _KEYWORDS)
def test_keyword_as_module_class_name(name):
    keyword_class = type(name, (_Stage, ), {})
    class top(Module):
        a = Input(logic)
        b = Input(Unsigned(4))
        y = Output(logic)
        z = Output(Unsigned(4))
        def body(self):
            # Two variants, with the first one having two instances
            self.y <<= keyword_class()(keyword_class()(self.a, self.a), self.a)
            self.z <<= keyword_class()(self.b, self.b)

    modules, instances = _module_and_instance_names(top)
    assert sorted(modules) == sorted(("top", f"{name}_1", f"{name}_2"))
    assert sorted(instances) == sorted((f"{name}_1", f"{name}_1", f"{name}_2"))

def test_keyword_as_top_level_class_name():
    # The name of the top level is used from the outside, so it can't be changed silently
    top = type("table", (Module, ), {"a": Input(logic), "body": lambda self: None})
    with pytest.raises(SyntaxErrorException) as error:
        with Netlist().elaborate():
            top()
    assert "Name table is reserved and can't be used" in " ".join(str(error.value).split())

@pytest.mark.parametrize("numbered_first", (True, False))
@pytest.mark.parametrize("name, clashing_names, expected", (
    ("foo", ("foo_2", ), ("foo", "foo_3")),
    ("foo", ("foo_2", "foo_3"), ("foo", "foo_4")),
    ("table", ("table_1", ), ("table_2", "table_3")),
    ("table", ("table_2", ), ("table_1", "table_3")),
    ("table", ("table_1", "table_2"), ("table_3", "table_4")),
))
def test_numbered_module_class_name_clash(name, clashing_names, expected, numbered_first):
    """
    Variants of a class are numbered, but these names can't be the same as that of another class. That one keeps its name.
    """
    class _Inverter(Module):
        a = Input()
        y = Output()
        def body(self):
            self.y <<= ~self.a
    numbered_class = type(name, (_Stage, ), {})
    clashing_classes = tuple(type(clashing_name, (_Inverter, ), {}) for clashing_name in clashing_names)
    class top(Module):
        a = Input(logic)
        b = Input(Unsigned(4))
        y = Output(logic)
        z = Output(Unsigned(4))
        def body(self):
            def numbered():
                self.z <<= numbered_class()(self.b, self.b)
                return numbered_class()(self.a, self.a)
            value = numbered() if numbered_first else self.a
            for clashing_class in clashing_classes:
                value = clashing_class()(value)
            self.y <<= value if numbered_first else value ^ numbered()

    modules, instances = _module_and_instance_names(top)
    assert sorted(modules) == sorted(("top", ) + clashing_names + expected)
    assert sorted(instances) == sorted(clashing_names + expected)

def test_different_classes_with_same_qualified_name():
    """
    Every call of a function that creates a class returns a different one, even though they all have the same name
    """
    def make_class(swap: bool):
        class Subtract(Module):
            a = Input(Unsigned(4))
            b = Input(Unsigned(4))
            y = Output(Signed(5))
            def body(self):
                self.y <<= self.b - self.a if swap else self.a - self.b
        return Subtract
    normal, swapped = make_class(False), make_class(True)
    class top(Module):
        a = Input(Unsigned(4))
        b = Input(Unsigned(4))
        y = Output(Signed(5))
        z = Output(Signed(5))
        w = Output(Signed(5))
        def body(self):
            self.y <<= normal()(self.a, self.b)
            self.z <<= swapped()(self.a, self.b)
            self.w <<= normal()(self.b, self.a) # Has to share the module with the first one

    rtl = StrStream()
    with Netlist().elaborate() as netlist:
        top()
    netlist.generate(SystemVerilog(rtl))
    bodies = dict(re.findall(r"^module (Subtract\w*) \(.*?assign y = (.*?);", str(rtl), re.MULTILINE | re.DOTALL))
    assert {name: re.findall(r"\b[ab]\b", body) for name, body in bodies.items()} == {"Subtract": ["a", "b"], "Subtract_2": ["b", "a"]}
    assert re.findall(r"^\t(Subtract\w*) \w+ \($", str(rtl), re.MULTILINE) == ["Subtract", "Subtract_2", "Subtract"]

class _BoundPair(Struct):
    first = logic
    second = logic
class _PairStage(Module):
    a = Input(_BoundPair)
    y = Output(_BoundPair)
    def body(self):
        self.y <<= self.a

def _bind_then_call(self):
    stage = _Stage()
    stage.b <<= self.a
    return stage(self.a, self.b)
def _bind_then_call_with_name(self):
    stage = _Stage()
    stage.b <<= self.a
    return stage(self.a, b=self.b)
def _call_twice(self):
    stage = _Stage()
    stage(self.a, self.b)
    return stage(self.b)
def _positional_and_named(self):
    stage = _Stage()
    return stage(self.a, self.b, a=self.b)
def _bind_member_then_call(self):
    pair_stage = _PairStage()
    pair_stage.a.first <<= self.a
    return pair_stage(self.pair).first
def _bind_new_port_then_call(self):
    gate = and_gate()
    gate(self.a, self.b)
    return gate(self.b)

@pytest.mark.parametrize("bind", (_bind_then_call, _bind_then_call_with_name, _call_twice, _positional_and_named, _bind_member_then_call, _bind_new_port_then_call))
def test_call_with_bound_port(bind):
    """
    Calling a module binds its ports the same way as '<<=' does: they can't have a source already
    """
    class top(Module):
        a = Input(logic)
        b = Input(logic)
        pair = Input(_BoundPair)
        y = Output(logic)
        def body(self):
            self.y <<= bind(self)

    with pytest.raises(SyntaxErrorException) as error:
        with Netlist().elaborate():
            top()
    assert "is already bound to" in " ".join(str(error.value).split())

def test_call_with_other_ports_bound():
    """
    Ports can be bound in several steps, as long as each of them is bound only once
    """
    class top(Module):
        a = Input(logic)
        b = Input(logic)
        y = Output(logic)
        z = Output(logic)
        def body(self):
            stage = _Stage()
            stage.b <<= self.b
            self.y <<= stage(self.a)
            stage = _Stage()
            stage(self.a)
            self.z <<= stage(b=self.b)
        def simulate(self) -> TSimEvent:
            for a, b in ((0, 0), (0, 1), (1, 0), (1, 1)):
                self.a <<= a
                self.b <<= b
                yield 10
                assert self.y.sim_value == a ^ b
                assert self.z.sim_value == a ^ b

    with Netlist().elaborate() as netlist:
        top()
    netlist.simulate(False)

@pytest.mark.parametrize("where", ["class", "construct"])
def test_wire_attribute_with_default(where):
    def body(self):
        self.my_wire = Wire(logic)
        self.my_wire <<= self.a & self.b
        local_wire = Wire(logic)
        self.my_other_wire = local_wire
        local_wire <<= self.a | self.b
        self.y <<= self.my_wire ^ self.my_other_wire

    inst, _ = _with_default(where, body, my_wire=None, my_other_wire=None)
    assert {"my_wire", "my_other_wire"} <= set(inst.get_wires())

def test_replaced_instance():
    """
    When the attribute is changed to another instance in 'body', it still names the first one
    """
    class top(Module):
        a = Input(logic)
        b = Input(logic)
        y = Output(logic)
        def construct(self):
            self.stage = _Stage()
        def body(self):
            intermediate = self.stage(self.a, self.b)
            self.stage = _Stage()
            self.y <<= self.stage(intermediate, self.b)

    _, inst = _elaborate(top)
    names = [sub_module._impl.get_name() for sub_module in inst.get_sub_modules() if isinstance(sub_module, _Stage)]
    assert names == ["stage", "u"]


class _HalfAdder(Module):
    a = Input(logic)
    b = Input(logic)
    s = Output(logic)
    def body(self):
        self.s <<= self.a ^ self.b

def _read_own_port(self): self.out_port <<= self.in_prot
def _write_own_port(self): self.out_prot <<= self.in_port
def _read_sub_module_port(self):
    adder = _HalfAdder()
    self.out_port <<= adder.sum
def _write_sub_module_port(self):
    adder = _HalfAdder()
    adder.bb <<= self.in_port

@pytest.mark.parametrize("body, message", (
    (_read_own_port, "Module 'top' has no port or attribute 'in_prot'"),
    (_write_own_port, "Module 'top' has no port or attribute 'out_prot'"),
    (_read_sub_module_port, "Module '_HalfAdder' has no port or attribute 'sum'"),
    (_write_sub_module_port, "Module '_HalfAdder' has no port or attribute 'bb'"),
), ids=lambda param: param.__name__ if callable(param) else "")
def test_misspelt_port(body, message):
    top = type("top", (Module, ), {"in_port": Input(logic), "out_port": Output(logic), "body": body})
    with pytest.raises(AttributeError) as error:
        with Netlist().elaborate():
            top()
    assert str(error.value) == message
    # This is all that's needed for a suggestion, such as "Did you mean: 'in_port'?"
    assert error.value.name == message.split("'")[-2]
    assert isinstance(error.value.obj, Module)

def test_misspelt_port_in_simulation():
    class top(_HalfAdder):
        def simulate(self):
            self.aa <<= 1
            yield 1
    with Netlist().elaborate() as netlist:
        top()
    with pytest.raises(AttributeError, match="Module 'top' has no port or attribute 'aa'"):
        netlist.simulate(False)

def test_missing_attribute_is_optional():
    """
    'hasattr' and a default value for 'getattr' have to work, because they depend on the type of the exception
    """
    results = []
    class top(_HalfAdder):
        def body(self):
            super().body()
            results.extend((hasattr(self, "a"), hasattr(self, "nothing"), getattr(self, "nothing", 42)))
    with Netlist().elaborate():
        top()
    assert results == [True, False, 42]

def test_net_after_with_block():
    class top(Module):
        clk_a = Input(logic)
        in_port = Input(logic)
        out_port = Output(logic)
        def body(self):
            with self.clk_a as clk:
                self.out_port <<= Reg(self.in_port)
            clk.get_net_type()
    with pytest.raises(AttributeError, match="Can't access 'get_net_type': the 'with' block of this net has ended"):
        with Netlist().elaborate():
            top()

@pytest.mark.skipif(shutil.which("iverilog") is None, reason="Icarus Verilog is not installed")
def test_generate_rtl_invalid_code(tmp_path, monkeypatch):
    class missing(Module):
        a = Input(logic)
        y = Output(logic)
        def generate(self, netlist, back_end):
            return ""

    class top(Module):
        a = Input(logic)
        y = Output(logic)
        def body(self):
            self.y <<= missing()(self.a)

    monkeypatch.chdir(tmp_path)
    with pytest.raises(IVerilogException):
        Build.generate_rtl(top, "top.sv")
    assert [path.name for path in tmp_path.iterdir()] == ["top.sv"]
    skip_iverilog(Build.generate_rtl)(top, "top.sv")

@pytest.mark.parametrize("names, expected", (("sub", "test_elaboration.sv"), ("top", "top.sv"), ("sub top", "top.sv")))
def test_generate_rtl_file_names(names, expected, tmp_path, monkeypatch):
    """The generated file is the only one that's written, even if the names of the files don't include the top level"""
    class sub(Module):
        a = Input(logic)
        y = Output(logic)
        def body(self):
            self.y <<= ~self.a

    class top(Module):
        a = Input(logic)
        y = Output(logic)
        def body(self):
            self.sub = sub()
            self.sub.a <<= self.a
            self.y <<= self.sub.y

    monkeypatch.chdir(tmp_path)
    out_dir = tmp_path / "rtl"
    modules = {"sub": sub, "top": top}
    # 'out_dir' is only for the default name
    Build.generate_rtl(top, {modules[name]: out_dir / f"{name}.sv" for name in names.split()}, out_dir=out_dir)
    assert [path.relative_to(out_dir).as_posix() for path in tmp_path.rglob("*") if path.is_file()] == [expected]

if __name__ == "__main__":
    pytest.main([__file__])

def test_generate_several_times():
    """
    The RTL is the same each time, including the sub-modules
    """
    class wire(Module): # The name is a keyword, so the generated module needs another one
        data_in = Input(Unsigned(8))
        data_out = Output(Unsigned(8))
        def body(self):
            self.data_out <<= (self.data_in + 1)[7:0]

    class top(Module):
        clk = ClkPort()
        rst = RstPort()
        data_in = Input(Unsigned(8))
        data_out = Output(Unsigned(8))
        def body(self):
            self.first = wire()
            self.first.data_in <<= self.data_in
            self.second = wire()
            self.second.data_in <<= Reg(self.first.data_out)
            self.data_out <<= self.second.data_out ^ self.data_in

    def generate(**kwargs):
        rtl = StrStream()
        netlist.generate(SystemVerilog(rtl), **kwargs)
        return str(rtl)

    netlist, _ = _elaborate(top)
    first = generate()
    assert first.count("\nmodule ") == 2
    assert generate() == first
    assert "module other_top (" in generate(top_level_prefix="other")
    assert generate() == first

def test_module_names_of_back_ends():
    """
    A back-end only renames the modules that are keywords in its own language, and nothing of that is left for the next one
    """
    class _OtherLanguage(SystemVerilog):
        @staticmethod
        def get_reserved_names():
            return ("leaf", "leaf_1")

    class leaf(Module):
        data_in = Input(logic)
        data_out = Output(logic)
        def body(self):
            self.data_out <<= ~self.data_in

    class top(Module):
        data_in = Input(logic)
        data_out = Output(logic)
        def body(self):
            self.inner = leaf()
            self.data_out <<= self.inner(self.data_in)

    def generate(back_end_class, **kwargs):
        rtl = StrStream()
        back_end = back_end_class(rtl)
        netlist.generate(back_end, **kwargs)
        name = back_end.get_module_name(inst.inner)
        assert f"\nmodule {name} (" in str(rtl) and f"\t{name} inner (" in str(rtl)
        assert f"\nmodule {back_end.get_module_name(inst)} (" in str(rtl)
        return back_end.get_module_name(inst), name

    netlist, inst = _elaborate(top)
    assert generate(SystemVerilog) == ("top", "leaf")
    assert generate(_OtherLanguage) == ("top", "leaf_2")
    assert generate(SystemVerilog, name_prefix="a", top_level_prefix="b") == ("b_top", "a_leaf")
    assert generate(_OtherLanguage, name_prefix="a") == ("top", "a_leaf_2")
    assert generate(SystemVerilog) == ("top", "leaf")
    assert netlist.get_module_class_name(inst.inner) == "leaf"

def test_build_with_prefixes(tmp_path):
    """
    Icarus gets the name that the top level has in the generated code
    """
    class top(Module):
        data_in = Input(logic)
        data_out = Output(logic)
        def body(self):
            self.data_out <<= ~self.data_in

    with ScopedAttr(Build, "_skip_iverilog", False):
        Build.generate_rtl(top, tmp_path / "top.sv", top_level_prefix="other")
    assert "module other_top (" in (tmp_path / "top.sv").read_text()

class _SharedPair(Struct):
    x = Unsigned(4)
    y = Unsigned(4)

class _GenericPair(Struct):
    x = GenericMember()
    y = Unsigned(4)

class _SharedStream(ReadyValid):
    data = Unsigned(4)

def _create_look_alike():
    class _SharedPair(Struct):
        x = Unsigned(4)
        y = Unsigned(4)
    return _SharedPair

@pytest.mark.parametrize("types, members, shared", (
    ((_SharedPair, _SharedPair), "xx", True),
    ((_SharedPair, _SharedPair), "xy", False), # Only the connections inside are different
    ((_SharedPair, _create_look_alike()), "xx", False),
    ((_GenericPair, _GenericPair), "xx", True),
    ((_GenericPair, _GenericPair), "yy", False), # The body is the same, but not the width of the port
))
def test_shared_module_body_composite_ports(types, members, shared):
    """
    Modules with composite ports can share their body as well
    """
    class Leaf(GenericModule):
        pair = Input()
        copy_of_pair = Output()
        y = Output()
        def construct(self):
            self.member = None
        def body(self):
            self.copy_of_pair <<= self.pair
            self.y <<= getattr(self.pair, self.member)

    class top(Module):
        a = Input(Unsigned(4))
        outputs = Output(Unsigned(16))
        def body(self):
            self.leaves = (Leaf(), Leaf())
            results = []
            for idx, (leaf, pair_type, member) in enumerate(zip(self.leaves, types, members)):
                leaf.member = member
                pair = Wire(pair_type)
                if pair_type is _GenericPair:
                    # Both 'x' are the same in one of the cases, and different in the other one
                    pair.x.set_net_type(Unsigned(4 if shared else 4 - idx))
                    pair.x <<= self.a if shared else self.a[3-idx:0]
                else:
                    pair.x <<= self.a
                pair.y <<= self.a
                leaf.pair <<= pair
                copy_of_pair = Wire(pair_type)
                copy_of_pair <<= leaf.copy_of_pair
                results += [explicit_adapt(leaf.y, Unsigned(4)), copy_of_pair.y]
            del leaf, pair, copy_of_pair
            self.outputs <<= concat(*results)
            del results

    with Netlist().elaborate() as netlist:
        inst = top()
    names = [netlist.get_module_class_name(leaf) for leaf in inst.leaves]
    assert names == (["Leaf", "Leaf"] if shared else ["Leaf", "Leaf_2"])
    netlist.generate(SystemVerilog(StrStream()))

def test_shared_module_body_delayed_adaptor():
    """
    The type of 'data_in' is not known yet when the parents want to adapt it
    """
    class Middle(Module):
        data_in = Input()
        data_out = Output(Unsigned(8))
        def body(self):
            late = Wire()
            self.data_out <<= explicit_adapt(late, Unsigned(8))
            late <<= self.data_in

    class top(Module):
        a = Input(Unsigned(4))
        x = Output(Unsigned(8))
        y = Output(Unsigned(8))
        z = Output(Unsigned(8))
        def body(self):
            self.first, self.second, self.third = Middle(), Middle(), Middle()
            self.x <<= self.first(self.a)
            self.y <<= self.second(self.a)
            self.z <<= self.third(self.a[2:0])

    with Netlist().elaborate() as netlist:
        inst = top()
    names = [netlist.get_module_class_name(module) for module in (inst.first, inst.second, inst.third)]
    assert names == ["Middle", "Middle", "Middle_2"]

def test_shared_fifos():
    depths = (4, 8, 4, 8)
    class top(Module):
        clk = ClkPort()
        rst = RstPort()
        input_port = Input(_SharedStream)
        output_port = Output(_SharedStream)
        def body(self):
            stream = self.input_port
            self.fifos = tuple(Fifo(depth) for depth in depths)
            for fifo in self.fifos:
                fifo.input_port <<= stream
                stream = fifo.output_port
            self.output_port <<= stream
            del fifo, stream

    with Netlist().elaborate() as netlist:
        inst = top()
    assert [netlist.get_module_class_name(fifo) for fifo in inst.fifos] == ["Fifo", "Fifo_2", "Fifo", "Fifo_2"]

@pytest.mark.parametrize("operation", (
    lambda a, b: a and b,
    lambda a, b: a or b,
    lambda a, b: not a,
    lambda a, b: a if b else 0,
    lambda a, b: 0 < a < 9,
    lambda a, b: a[0] and b[0],
    lambda a, b: a == 3 & b == 5,
    lambda a, b: max(a, b),
    lambda a, b: any(a),
), ids=("and", "or", "not", "if", "chained", "slices", "precedence", "max", "any"))
def test_net_has_no_bool_value(operation):
    class top(Module):
        a = Input(Unsigned(4))
        b = Input(Unsigned(4))
        y = Output()
        def body(self):
            self.y <<= operation(self.a, self.b)
    with pytest.raises(SyntaxErrorException) as error:
        with Netlist().elaborate():
            top()
    assert "Nets don't have a value during elaboration" in " ".join(str(error.value).split())

def test_net_has_bool_value_in_simulation():
    results = []
    class top(_HalfAdder):
        def simulate(self):
            for a, b in ((0, 1), (1, 1), (1, 0)):
                self.a <<= a
                self.b <<= b
                yield 1
                results.append((bool(self.a), 1 if self.a and self.b else 0, not self.b))
    with Netlist().elaborate() as netlist:
        top()
    netlist.simulate(False)
    assert results == [(False, 0, False), (True, 1, False), (True, 0, True)]

def _inverter_chain(length: int, backwards: bool, is_loop: bool = False):
    class top(Module):
        a = Input(logic)
        y = Output(logic)

        def body(self):
            nets = [Wire(logic) for _ in range(length + 1)]
            order = range(length)
            for idx in reversed(order) if backwards else order:
                nets[idx + 1] <<= ~nets[idx]
            nets[0] <<= nets[length] if is_loop else self.a
            self.y <<= nets[length]

        def simulate(self):
            for value in (0, 1):
                self.a <<= value
                yield 1
                assert self.y == (value if length % 2 == 0 else 1 - value)

    return top

@pytest.mark.parametrize("backwards", (False, True))
@pytest.mark.parametrize("length", (99, 150, 1501))
def test_long_combinational_chain(length, backwards):
    """The length is not limited, not even by the recursion limit of Python, and the order of creation doesn't matter"""
    with Netlist().elaborate() as netlist:
        _inverter_chain(length, backwards)()
    assert len(netlist.rank_list) == length + 1
    netlist.simulate(False)

@pytest.mark.parametrize("backwards", (False, True))
@pytest.mark.parametrize("length", (1, 3, 150))
def test_combinational_loop(length, backwards):
    with pytest.raises(SyntaxErrorException, match="Combinational loop found") as error:
        with Netlist().elaborate():
            _inverter_chain(length, backwards, is_loop=True)()
    # All the nets in the loop are listed. There can be more, if a net is split up by an adaptor.
    nets = str(error.value).split("Combinational loop found:")[1].split()
    assert len(set(nets)) >= length
