#!/usr/bin/python3
import sys
from pathlib import Path

sys.path.append(str(Path(__file__).parent / ".."))
sys.path.append(str(Path(__file__).parent))

import inspect
import re
import pytest

from silicon import *
from silicon.back_end import StrStream
from silicon.module import InlineExpression
from test_utils import test

class _Pair(Struct):
    x = Unsigned(4)
    y = logic

class _AddOne(Module):
    data_in = Input(Unsigned(4))
    data_out = Output(Unsigned(4))
    def body(self):
        self.data_out <<= (self.data_in + 1)[3:0]

class _Top(Module):
    clk = ClkPort()
    a = Input(Unsigned(4))
    b = Input(Unsigned(4))
    y = Output(Unsigned(4))

def _elaborate(top_class):
    with Netlist().elaborate() as netlist:
        top_class()
    return netlist

def _generate(netlist, back_end = SystemVerilog) -> str:
    rtl = StrStream()
    netlist.generate(back_end(rtl))
    return str(rtl)

def _declarations(rtl: str, module: str = "top") -> dict:
    """
    Returns the attributes of everything that's declared in a module by name, or None for the ones without any
    """
    text = re.search(rf"^module {module} \(.*?^endmodule", rtl, re.DOTALL | re.MULTILINE).group(0)
    matches = re.findall(r"^\t(?:\(\* (.*) \*\) )?(?:input |output )?logic (?:\[\S+\] )?(\w+)[,;]?$", text, re.MULTILINE)
    return {name: attributes or None for attributes, name in matches}

def _expect_error(top_class, message: str, generate: bool = False) -> None:
    with pytest.raises(SyntaxErrorException) as exc_info:
        netlist = _elaborate(top_class)
        assert generate, "No error during elaboration"
        _generate(netlist)
    assert message in " ".join(str(exc_info.value).split())

def test_attributes():
    class top(Module):
        clk = ClkPort()
        select_b = Input(logic)
        a = Input(Unsigned(4))
        b = Input(Unsigned(4))
        pair_a = Input(_Pair)
        pair_b = Input(_Pair)
        registered = Output(Unsigned(4))
        expression = Output(Unsigned(4))
        xored = Output(Unsigned(4))
        pair_registered = Output(_Pair)
        pair_selected = Output(_Pair)
        from_instance = Output(Unsigned(4))

        def body(self):
            self.stage = Reg(self.a).set_rtl_attributes(ASYNC_REG="TRUE", keep=True)
            self.registered <<= self.stage
            self.expression <<= (self.a & self.b).set_rtl_attributes(keep=True) | self.b
            self.xored.set_rtl_attributes(note='a "quoted" \\ text', number=3)
            self.xored <<= self.a ^ self.b
            self.a.set_rtl_attributes(pin=5)
            self.pair = Wire(_Pair)
            self.pair.set_rtl_attributes(preserve=True)
            self.pair.x.set_rtl_attributes(only_x=True)
            self.pair <<= Reg(self.pair_a)
            self.pair_registered <<= self.pair
            self.pair_selected <<= Reg(Select(self.select_b, self.pair_a, self.pair_b).set_rtl_attributes(keep=0))
            self.add_one = _AddOne()
            self.add_one.data_in <<= self.b
            self.sum = self.add_one.data_out
            self.sum.set_rtl_attributes(keep=True)
            self.from_instance <<= self.sum

    test.rtl_generation(top, inspect.currentframe().f_code.co_name)

def test_expression_gets_a_declaration():
    """
    An expression that would be inlined is only a separate net if it has attributes
    """
    def create(attributes):
        class top(_Top):
            def body(self):
                self.y <<= (self.a & self.b).set_rtl_attributes(**attributes) | self.b
        return top

    rtl = _generate(_elaborate(create({})))
    assert _declarations(rtl) == {"clk": None, "a": None, "b": None, "y": None}
    assert "assign y = a & b | b;" in rtl

    rtl = _generate(_elaborate(create({"keep": True})))
    names = [name for name, attributes in _declarations(rtl).items() if attributes == "keep"]
    assert len(names) == 1
    assert f"assign {names[0]} = a & b;" in rtl
    assert f"assign y = {names[0]} | b;" in rtl

def test_name_with_driver():
    """
    If a net has several names, only the one with the driver gets the attributes, no matter which one they were set on
    """
    class top(_Top):
        z = Output(Unsigned(4))
        def body(self):
            self.stage = Reg(self.a)
            self.y <<= self.stage
            self.y.set_rtl_attributes(from_port=1)
            self.stage.set_rtl_attributes(from_wire=2)
            self.input_alias = Wire(Unsigned(4))
            self.input_alias <<= self.b
            self.input_alias.set_rtl_attributes(from_alias=3)
            self.z <<= self.input_alias

    rtl = _generate(_elaborate(top))
    declarations = _declarations(rtl)
    assert {name: value for name, value in declarations.items() if value is not None} == {
        "stage": "from_port = 1, from_wire = 2", "input_alias": "from_alias = 3"
    }
    assert "always_ff @(posedge clk) stage <= a;" in rtl
    assert "assign input_alias = b;" in rtl

def test_only_in_module_that_sets_them():
    class _Inner(Module):
        data_in = Input(Unsigned(4))
        data_out = Output(Unsigned(4))
        def body(self):
            self.data_out <<= self.data_in
            self.data_in.set_rtl_attributes(inner=True)

    class top(_Top):
        def body(self):
            self.stage = Reg(self.a).set_rtl_attributes(outer=True)
            self.inner = _Inner()
            self.inner.data_in <<= self.stage
            self.y <<= self.inner.data_out

    rtl = _generate(_elaborate(top))
    assert {name: value for name, value in _declarations(rtl).items() if value} == {"stage": "outer"}
    assert {name: value for name, value in _declarations(rtl, "_Inner").items() if value} == {"data_in": "inner"}

def test_scoped_port():
    class top(_Top):
        def body(self):
            self.y <<= self.a
            with self.b as scoped:
                assert scoped.set_rtl_attributes(keep=True) is scoped
            self.z = Reg(self.b)

    assert _declarations(_generate(_elaborate(top)))["b"] == "keep"

@pytest.mark.parametrize("first, second, module_count", (
    ({"keep": True}, {"keep": True}, 1),
    ({"one": 1, "two": 2}, {"two": 2, "one": 1}, 1),
    ({"keep": True}, {}, 2),
    ({"keep": "a"}, {"keep": "b"}, 2),
    ({"keep": 1}, {"keep": "1"}, 2),
))
def test_module_sharing(first, second, module_count):
    """
    Instances with different attributes can't share a module, even if everything else is the same
    """
    class _Inner(Module):
        clk = ClkPort()
        data_in = Input(Unsigned(4))
        data_out = Output(Unsigned(4))
        def construct(self):
            self.attributes = {}
        def body(self):
            self.stage = Reg(self.data_in)
            if len(self.attributes) > 0:
                self.stage.set_rtl_attributes(**self.attributes)
            self.data_out <<= self.stage

    class top(_Top):
        def body(self):
            self.first = _Inner()
            self.first.attributes = first
            self.second = _Inner()
            self.second.attributes = second
            self.first.data_in <<= self.a
            self.second.data_in <<= self.first.data_out
            self.y <<= self.second.data_out

    rtl = _generate(_elaborate(top))
    assert len(re.findall(r"^module _Inner", rtl, re.MULTILINE)) == module_count

def test_same_value_twice():
    class top(_Top):
        def body(self):
            self.stage = Reg(self.a).set_rtl_attributes(keep=True, style="x")
            self.stage.set_rtl_attributes(keep=True)
            self.y <<= self.stage
            self.y.set_rtl_attributes(style="x")

    assert _declarations(_generate(_elaborate(top)))["stage"] == 'keep, style = "x"'

def test_unused_net():
    class top(_Top):
        def body(self):
            self.unused = Wire(logic)
            self.unused.set_rtl_attributes(keep=True)
            self.y <<= self.a

    assert "keep" not in _generate(_elaborate(top))

def test_conflict():
    class top(_Top):
        def body(self):
            self.stage = Reg(self.a).set_rtl_attributes(style="x")
            self.stage.set_rtl_attributes(style="y")
            self.y <<= self.stage

    _expect_error(top, "has different values: 'x' and 'y'")

def test_conflict_between_names():
    """
    That these are the same net is only known at the end
    """
    class top(_Top):
        def body(self):
            self.stage = Reg(self.a).set_rtl_attributes(style="x")
            self.y <<= self.stage
            self.y.set_rtl_attributes(style="y")

    _expect_error(top, "has different values: 'x' and 'y'", generate=True)

def test_slice():
    class top(_Top):
        def body(self):
            self.y <<= self.a
            self.a[1:0].set_rtl_attributes(keep=True)

    _expect_error(top, "Can't set RTL attributes on a part of a net")

@pytest.mark.parametrize("value", (None, 1.5, (1, 2)))
def test_bad_value(value):
    class top(_Top):
        def body(self):
            self.y <<= self.a
            self.a.set_rtl_attributes(keep=value)

    _expect_error(top, "must be a string, an integer or a bool")

@pytest.mark.parametrize("name", ("a b", "1a", "", "buf"))
def test_bad_name(name):
    class top(_Top):
        def body(self):
            self.y <<= self.a
            self.a.set_rtl_attributes(**{name: 1})

    _expect_error(top, f"'{name}' is not a valid attribute name in SystemVerilog", generate=True)

def test_net_of_other_module():
    class _Inner(Module):
        data_in = Input(Unsigned(4))
        data_out = Output(Unsigned(4))
        def body(self):
            self.data_out <<= (self.data_in + 1)[3:0]
            outer_nets[0].set_rtl_attributes(keep=True)

    class top(_Top):
        def body(self):
            outer_nets.append(self.b)
            self.inner = _Inner()
            self.inner.data_in <<= self.a
            self.y <<= self.inner.data_out

    outer_nets = []
    _expect_error(top, "it's not a net in this module", generate=True)

def test_outside_of_module():
    with pytest.raises(SyntaxErrorException) as exc_info:
        Input(logic).set_rtl_attributes(keep=True)
    assert "can only be set in 'body' or 'construct'" in " ".join(str(exc_info.value).split())

class _MarkingBackEnd(SystemVerilog):
    def mark_synchronizer(self, net):
        return {"sync": net.get_num_bits()}
    def mark_custom(self, net, value, other=0):
        return {"custom": value, "other": other}

class _SyncTop(_Top):
    def body(self):
        self.sync = CdcReg(stages=3)
        self.sync.input_port <<= self.a
        self.y <<= self.sync.output_port

@pytest.mark.parametrize("back_end, attributes", (
    (SystemVerilog, None),
    (YosysSystemVerilog, "keep"),
    (VivadoSystemVerilog, 'ASYNC_REG = "TRUE"'),
    (GowinSystemVerilog, "syn_preserve = 1"),
    (QuartusSystemVerilog,
        'altera_attribute = "-name ADV_NETLIST_OPT_ALLOWED NEVER_ALLOW; -name SYNCHRONIZER_IDENTIFICATION FORCED_IF_ASYNCHRONOUS; '
        '-name DONT_MERGE_REGISTER ON; -name PRESERVE_REGISTER ON"'
    ),
))
def test_synchronizer(back_end, attributes):
    """
    All stages of CdcReg have the attributes for the tool, and nothing else has any
    """
    rtl = _generate(_elaborate(_SyncTop), back_end)
    declarations = _declarations(rtl, "CdcReg")
    assert {"stage_1", "stage_2", "stage_3", "input_port", "output_port"} <= declarations.keys()
    for name, value in declarations.items():
        assert value == (attributes if name.startswith("stage_") else None), name
    assert not any(_declarations(rtl, "_SyncTop").values())

def test_same_netlist_for_different_back_ends():
    """
    The declarations that one back-end needs for its attributes are not left behind for the next one
    """
    class top(_Top):
        def body(self):
            self.y <<= (self.a & self.b).mark("mark_custom", value=1) | self.b

    netlist = _elaborate(top)
    plain = _generate(netlist)
    marked = _generate(netlist, _MarkingBackEnd)
    assert "custom" not in plain
    assert "(* custom = 1, other = 0 *)" in marked
    assert _generate(netlist) == plain
    assert _generate(netlist, _MarkingBackEnd) == marked

def test_unknown_mark_changes_nothing():
    def create(mark):
        class top(_Top):
            def body(self):
                net = self.a & self.b
                if mark:
                    net.mark("mark_custom", value=1)
                self.y <<= net | self.b
                del net
        return top

    assert _generate(_elaborate(create(True))) == _generate(_elaborate(create(False)))

def test_marks_and_attributes_together():
    class top(_Top):
        def body(self):
            self.stage = Reg(self.a).mark_synchronizer().mark("mark_custom", value="x", other=2).set_rtl_attributes(keep=True, sync=4)
            self.stage.mark_synchronizer()
            self.y <<= self.stage

    assert _declarations(_generate(_elaborate(top), _MarkingBackEnd))["stage"] == 'keep, sync = 4, custom = "x", other = 2'

def test_mark_on_struct():
    class top(Module):
        clk = ClkPort()
        pair_in = Input(_Pair)
        pair_out = Output(_Pair)
        def body(self):
            self.pair_out <<= Reg(self.pair_in).mark_synchronizer()

    declarations = _declarations(_generate(_elaborate(top), _MarkingBackEnd))
    assert (declarations["pair_out_x"], declarations["pair_out_y"]) == ("sync = 4", "sync = 1")

@pytest.mark.parametrize("attribute, mark_value, message", (
    ({"sync": 5}, 1, "RTL attribute sync of"), # Between an attribute and a mark
    ({}, 2, "RTL attribute custom of"), # Between two marks
))
def test_conflict_with_mark(attribute, mark_value, message):
    class top(_Top):
        def body(self):
            self.stage = Reg(self.a).set_rtl_attributes(**attribute).mark_synchronizer()
            self.stage.mark("mark_custom", value=1)
            self.stage.mark("mark_custom", value=mark_value)
            self.y <<= self.stage

    _generate(_elaborate(top)) # The conflict only exists for the back-end that knows the marks
    with pytest.raises(SyntaxErrorException) as exc_info:
        _generate(_elaborate(top), _MarkingBackEnd)
    text = " ".join(str(exc_info.value).split())
    assert message in text and "has different values" in text

def test_module_sharing_with_marks():
    class _Inner(Module):
        clk = ClkPort()
        data_in = Input(Unsigned(4))
        data_out = Output(Unsigned(4))
        def construct(self):
            self.value = None
        def body(self):
            self.stage = Reg(self.data_in)
            if self.value is not None:
                self.stage.mark("mark_custom", value=self.value)
            self.data_out <<= self.stage

    class top(_Top):
        def body(self):
            net = self.a
            self.stages = tuple(_Inner() for _ in values)
            for stage, value in zip(self.stages, values):
                stage.value = value
                stage.data_in <<= net
                net = stage.data_out
            self.y <<= net
            del net, stage

    values = (1, None, 2, 1, None)
    rtl = _generate(_elaborate(top), _MarkingBackEnd)
    assert len(re.findall(r"^module _Inner", rtl, re.MULTILINE)) == 3

def test_quartus_merges_settings():
    def merged(*attributes):
        class top(_Top):
            def body(self):
                self.stage = Reg(self.a)
                self.other_name = Wire(Unsigned(4))
                self.other_name <<= self.stage
                for net, attribute in zip((self.stage, self.other_name), attributes):
                    net.set_rtl_attributes(altera_attribute=attribute)
                del net
                self.y <<= self.other_name
        return _declarations(_generate(_elaborate(top), QuartusSystemVerilog))["stage"]

    assert merged("-name A ON; -name B 1", " -name B  1;-name C OFF; ") == 'altera_attribute = "-name A ON; -name B 1; -name C OFF"'
    assert merged('-name SDC_STATEMENT "x; y"', '-name SDC_STATEMENT "z"') == \
        r'altera_attribute = "-name SDC_STATEMENT \"x; y\"; -name SDC_STATEMENT \"z\""'
    with pytest.raises(SyntaxErrorException):
        merged("-name A ON", "-name A OFF")

def test_bad_marks():
    def create(mark, **arguments):
        class top(_Top):
            def body(self):
                self.y <<= self.a
                self.a.mark(mark, **arguments)
        return top

    _expect_error(create("generate_order"), "must start with 'mark_'")
    _expect_error(create("mark_custom", value=[1]), "must be hashable")

def _instance_attributes(rtl: str) -> dict:
    """
    Returns the attributes of all instances by name, or None for the ones without any
    """
    return {name: attributes or None for attributes, name in re.findall(r"^\t(?:\(\* (.*) \*\) )?\w+ (\w+) \($", rtl, re.MULTILINE)}

def _array_attributes(rtl: str) -> list:
    """
    Returns the attributes of all memory arrays, or None for the ones without any
    """
    return [attributes or None for attributes in re.findall(r"^\t(?:\(\* (.*) \*\) )?(?:logic|reg) (?:\[\S+\] )+mem \[\S+\];$", rtl, re.MULTILINE)]

def _rom_content(width: int, size: int):
    yield from range(size)

def _memory_top(*memories, is_rom: bool = False, registered: bool = True, registered_output: bool = False, port_count: int = 1):
    """
    Creates a class with a memory for each of the functions in 'memories'. These get the new memory, and can mark it.
    """
    class top(Module):
        clk = ClkPort()
        addr = Input(Unsigned(4))
        data_in = Input(Unsigned(8))
        write_en = Input(logic)
        data_out = Output(Unsigned(8))
        def body(self):
            config = MemoryConfig(
                tuple(MemoryPortConfig(Unsigned(4), Unsigned(8), registered_input=registered, registered_output=registered_output, prefix=f"p{idx}") for idx in range(port_count)),
                init_content = _rom_content if is_rom else None
            )
            self.memories = tuple(function(Memory(config)) for function in memories)
            for memory in self.memories:
                for idx in range(port_count):
                    port = getattr(memory, f"p{idx}_addr")
                    port <<= self.addr
                if not is_rom:
                    memory.p0_data_in <<= self.data_in
                    memory.p0_write_en <<= self.write_en
            read_ports = range(port_count) if is_rom else (port_count - 1, )
            outputs = tuple(getattr(memory, f"p{idx}_data_out") for memory in self.memories for idx in read_ports)
            self.data_out <<= xor_gate(*outputs) if len(outputs) > 1 else outputs[0]
            del memory, port, outputs
    return top

def test_instance_attributes():
    class top(_Top):
        def body(self):
            self.first = _AddOne().set_rtl_attributes(keep_hierarchy="yes", level=2)
            self.second = _AddOne()
            self.third = _AddOne().mark("mark_custom", value=5)
            self.first.data_in <<= self.a
            self.second.data_in <<= self.first.data_out
            self.third.data_in <<= self.second.data_out
            self.y <<= self.third.data_out

    netlist = _elaborate(top)
    rtl = _generate(netlist, _MarkingBackEnd)
    assert _instance_attributes(rtl) == {"first": 'keep_hierarchy = "yes", level = 2', "second": None, "third": "custom = 5, other = 0"}
    assert len(re.findall(r"^module _AddOne", rtl, re.MULTILINE)) == 1 # These attributes are not in the body
    assert _instance_attributes(_generate(netlist))["third"] is None

@pytest.mark.parametrize("second, module_count", ((1, 1), (2, 2), (None, 2)))
def test_module_sharing_with_instance_attributes(second, module_count):
    """
    The attributes of an instance are in the body of the module around it
    """
    class _Middle(GenericModule):
        data_in = Input(Unsigned(4))
        data_out = Output(Unsigned(4))
        def construct(self):
            self.level = None
        def body(self):
            self.inner = _AddOne()
            if self.level is not None:
                self.inner.set_rtl_attributes(level=self.level)
            self.data_out <<= self.inner(self.data_in)

    class top(_Top):
        def body(self):
            self.first = _Middle()
            self.first.level = 1
            self.second = _Middle()
            self.second.level = second
            self.y <<= self.second(self.first(self.a))

    assert len(re.findall(r"^module _Middle", _generate(_elaborate(top)), re.MULTILINE)) == module_count

def test_bad_instance_attributes():
    def create(function):
        class top(_Top):
            def body(self):
                self.inner = _AddOne()
                self.y <<= self.inner(self.a)
                function(self)
        return top

    _expect_error(create(lambda top: top.inner.set_rtl_attributes(level=1.5)), "must be a string, an integer or a bool")
    _expect_error(create(lambda top: top.inner.set_rtl_attributes(level=1).set_rtl_attributes(level=2)), "has different values: 1 and 2")
    _expect_error(create(lambda top: top.inner.mark("custom")), "must start with 'mark_'")
    _expect_error(create(lambda top: top.inner.mark("mark_custom", value=[1])), "must be hashable")
    # The top level has no instance
    _expect_error(create(lambda top: top.set_rtl_attributes(level=1)), "it has no instance", generate=True)
    _generate(_elaborate(create(lambda top: top.mark("mark_custom", value=1))), _MarkingBackEnd)

def test_attributes_of_inlined_module():
    class top(_Top):
        def body(self):
            self.gate = and_gate()
            self.y <<= self.gate(self.a, self.b)
            self.gate.set_rtl_attributes(level=1)

    _expect_error(top, "it has no instance", generate=True)

class _OwnCode(Module):
    """
    A module with its own 'generate'. 'set_attributes' is called at the end of its body.
    """
    a = Input(Unsigned(4))
    y = Output(Unsigned(4))
    pair = Output(_Pair)
    unused = Input(logic, can_be_deleted=True)
    set_attributes = lambda self: None
    def body(self):
        self.w = Wire(Unsigned(4))
        self.w <<= self.a
        self.y <<= self.w
        self.pair.x <<= self.w
        self.pair.y <<= 1
        self.set_attributes()
    def generate(self, netlist, back_end):
        return self.generate_module_header(back_end) + "\n\tassign y = a;\nendmodule"

def _use_own_code(attributes, base = _OwnCode):
    class Own(base):
        set_attributes = attributes
    class top(_Top):
        def body(self):
            self.own = Own()
            self.own.a <<= self.a
            self.y <<= self.own.y
    return top

def test_port_attributes_with_own_code():
    def attributes(self):
        self.a.set_rtl_attributes(first=1)
        self.a.set_rtl_attributes(second=True)
        self.pair.set_rtl_attributes(third="x")
        self.unused.set_rtl_attributes(fourth=1)
        self.y.mark_synchronizer()

    netlist = _elaborate(_use_own_code(attributes))
    expected = {"a": "first = 1, second", "y": None, "pair_x": 'third = "x"', "pair_y": 'third = "x"'}
    assert _declarations(_generate(netlist), "Own") == expected
    # The same design with another back-end
    declarations = _declarations(_generate(netlist, QuartusSystemVerilog), "Own")
    assert "SYNCHRONIZER" in declarations.pop("y")
    del expected["y"]
    assert declarations == expected

def test_lost_attributes_with_own_code():
    _expect_error(_use_own_code(lambda self: self.w.set_rtl_attributes(keep=True)), "RTL attributes (keep)", generate=True)

    # Marks only get lost if the back-end has attributes for them
    netlist = _elaborate(_use_own_code(lambda self: self.w.mark_synchronizer()))
    _generate(netlist)
    with pytest.raises(SyntaxErrorException) as exc_info:
        _generate(netlist, QuartusSystemVerilog)
    assert "would get lost" in " ".join(str(exc_info.value).split())

    class OwnHeader(_OwnCode):
        def generate(self, netlist, back_end):
            return "module Own(input logic [3:0] a, output logic [3:0] y); endmodule"
    _expect_error(_use_own_code(lambda self: self.a.set_rtl_attributes(keep=True), OwnHeader), "RTL attributes (keep)", generate=True)

    class Inlined(_OwnCode):
        def get_inline_block(self, back_end, target_namespace):
            for port in (self.y, self.pair.x, self.pair.y):
                yield InlineExpression(port, "1'b0", 0)
    for name in ("w", "a"):
        _expect_error(_use_own_code(lambda self: getattr(self, name).set_rtl_attributes(keep=True), Inlined), "RTL attributes (keep)", generate=True)

@pytest.mark.parametrize("inlined", (False, True))
@pytest.mark.parametrize("accepts", (False, True))
def test_default_marks_with_own_code(inlined, accepts):
    """
    Defaults from further up in the hierarchy are for the modules that can use them. It's not an error if a module doesn't.
    """
    class Own(_OwnCode):
        def accepts_default_mark(self, mark, **arguments):
            return accepts and mark == "mark_test"
        if inlined:
            def get_inline_block(self, back_end, target_namespace):
                for port in (self.y, self.pair.x, self.pair.y):
                    yield InlineExpression(port, "1'b0", 0)
    class Middle(Module):
        a = Input(Unsigned(4))
        y = Output(Unsigned(4))
        def body(self):
            self.own = Own()
            self.own.a <<= self.a
            self.y <<= self.own.y
    class top(_Top):
        def body(self):
            self.middle = Middle()
            self.middle.a <<= self.a
            self.y <<= self.middle.y
            self.middle.mark_default("mark_memory_style", style=MemoryStyle.block)
            self.mark_default("mark_test", value=1)
    class BackEnd(QuartusSystemVerilog):
        def mark_test(self, module, value):
            return {"test": value}

    rtl = _generate(_elaborate(top), BackEnd)
    # The attributes are on the instance, if there is one
    assert ("test = 1" in rtl) == (accepts and not inlined)

def test_attributes_with_extended_code():
    class Extended(_OwnCode):
        def generate(self, netlist, back_end):
            return "// A comment\n" + Module.generate(self, netlist, back_end)
    def attributes(self):
        self.a.set_rtl_attributes(first=1)
        self.w.set_rtl_attributes(second=1)
    rtl = _generate(_elaborate(_use_own_code(attributes, Extended)))
    assert "// A comment" in rtl
    declarations = _declarations(rtl, "Own")
    assert declarations["a"] == "first = 1"
    assert declarations["w"] == "second = 1"

def _quartus(stream):
    return QuartusSystemVerilog(stream, block_ram="M10K")

@pytest.mark.parametrize("port_count", (1, 2))
@pytest.mark.parametrize("back_end, is_rom, expected", (
    (SystemVerilog, False, (None, None, None)),
    (YosysSystemVerilog, False, ('ram_style = "block"', 'ram_style = "distributed"', 'ram_style = "registers"')),
    (YosysSystemVerilog, True, ('rom_style = "block"', 'rom_style = "logic"', 'rom_style = "logic"')),
    (VivadoSystemVerilog, False, ('ram_style = "block"', 'ram_style = "distributed"', 'ram_style = "registers"')),
    (VivadoSystemVerilog, True, ('rom_style = "block"', 'rom_style = "distributed"', None)),
    (GowinSystemVerilog, False, ('syn_ramstyle = "block_ram"', 'syn_ramstyle = "distributed_ram"', 'syn_ramstyle = "registers"')),
    (GowinSystemVerilog, True, ('syn_romstyle = "block_rom"', 'syn_romstyle = "distributed_rom"', 'syn_romstyle = "logic"')),
    (_quartus, False, ('ramstyle = "M10K"', 'ramstyle = "MLAB"', 'ramstyle = "logic"')),
    (_quartus, True, ('romstyle = "M10K"', 'romstyle = "MLAB"', 'romstyle = "logic"')),
))
def test_memory_style(back_end, is_rom, expected, port_count):
    styles = (MemoryStyle.block, MemoryStyle.distributed, MemoryStyle.registers)
    for style, attributes in zip(styles + (MemoryStyle.auto, ), expected + (None, )):
        top = _memory_top(lambda memory: memory.mark_memory_style(style), is_rom=is_rom, port_count=port_count)
        rtl = _generate(_elaborate(top), back_end)
        assert _array_attributes(rtl) == [attributes]
        assert set(_instance_attributes(rtl).values()) == {None}

def test_memories_with_different_styles():
    def mark(style):
        return lambda memory: memory.mark_memory_style(style)
    top = _memory_top(mark(MemoryStyle.block), mark(MemoryStyle.registers), lambda memory: memory, mark(MemoryStyle.block))
    rtl = _generate(_elaborate(top), YosysSystemVerilog)
    assert sorted(_array_attributes(rtl), key=str) == [None, 'ram_style = "block"', 'ram_style = "registers"']

def test_memory_attributes():
    rtl = _generate(_elaborate(_memory_top(lambda memory: memory.set_rtl_attributes(ramstyle="M10K, no_rw_check"))))
    assert _array_attributes(rtl) == ['ramstyle = "M10K, no_rw_check"']

def test_same_memory_for_different_back_ends():
    """
    The attributes from a back-end are not stored in the netlist
    """
    top = _memory_top(lambda memory: memory.mark_memory_style(MemoryStyle.block).set_rtl_attributes(note="x"))
    netlist = _elaborate(top)
    for back_end, attributes in 2 * (
        (SystemVerilog, 'note = "x"'),
        (YosysSystemVerilog, 'note = "x", ram_style = "block"'),
        (GowinSystemVerilog, 'note = "x", syn_ramstyle = "block_ram"'),
        (_quartus, 'note = "x", ramstyle = "M10K"'),
    ):
        assert _array_attributes(_generate(netlist, back_end)) == [attributes]

def test_quartus_memory_warnings(capsys):
    def generate(style, *, back_end=_quartus, **kwargs):
        netlist = _elaborate(_memory_top(lambda memory: memory.mark_memory_style(style), **kwargs))
        capsys.readouterr()
        rtl = _generate(netlist, back_end)
        return _array_attributes(rtl), "WARNING" in capsys.readouterr().out

    assert generate(MemoryStyle.block, back_end=QuartusSystemVerilog) == ([None], True)
    assert generate(MemoryStyle.block) == (['ramstyle = "M10K"'], False)
    assert generate(MemoryStyle.block, is_rom=True) == (['romstyle = "M10K"'], True)
    assert generate(MemoryStyle.block, is_rom=True, registered_output=True) == (['romstyle = "M10K"'], False)
    assert generate(MemoryStyle.distributed) == (['ramstyle = "MLAB"'], True)
    assert generate(MemoryStyle.distributed, registered_output=True) == (['ramstyle = "MLAB"'], False)
    assert generate(MemoryStyle.distributed, is_rom=True) == (['romstyle = "MLAB"'], False)
    assert generate(MemoryStyle.registers) == (['ramstyle = "logic"'], False)

def test_memory_style_as_generic_mark():
    """
    The generic form is only for the module itself, so that has to be a memory
    """
    class NotAMemory(Module):
        clk = ClkPort()
        a = Input(logic)
        o = Output(logic)
        def body(self):
            self.o <<= Reg(self.a)

    def create(set_style):
        class top(Module):
            clk = ClkPort()
            a = Input(logic)
            o = Output(logic)
            def body(self):
                self.inner = NotAMemory()
                set_style(self.inner)
                self.inner.a <<= self.a
                self.o <<= self.inner.o
        return top

    _expect_error(create(lambda inner: inner.mark("mark_memory_style", style=MemoryStyle.block)), "mark_memory_style doesn't apply to")
    # As a default, it doesn't matter if there's no memory inside
    for set_style in (
        lambda inner: inner.mark_memory_style(MemoryStyle.block),
        lambda inner: inner.mark_default("mark_memory_style", style=MemoryStyle.block)
    ):
        for back_end in (YosysSystemVerilog, VivadoSystemVerilog, GowinSystemVerilog, QuartusSystemVerilog):
            assert "(*" not in _generate(_elaborate(create(set_style)), back_end)

    # Both forms are the same for a memory
    generic, normal = (
        _generate(_elaborate(_memory_top(set_style)), GowinSystemVerilog) for set_style in (
            lambda memory: memory.mark("mark_memory_style", style=MemoryStyle.block),
            lambda memory: memory.mark_memory_style(MemoryStyle.block)
        )
    )
    assert generic == normal and "syn_ramstyle" in normal
    _expect_error(_memory_top(lambda memory: memory.mark("mark_memory_style", style="block")), "must be a MemoryStyle")
    _expect_error(_memory_top(lambda memory: memory.mark("mark_memory_style")), "must be a MemoryStyle")

def test_bad_memory_style():
    _expect_error(_memory_top(lambda memory: memory.mark_memory_style("block")), "must be a MemoryStyle")
    _expect_error(_memory_top(lambda memory: memory.mark_memory_style(MemoryStyle.block), registered=False), "can't be a block RAM")
    _elaborate(_memory_top(lambda memory: memory.mark_memory_style(MemoryStyle.distributed), registered=False))
    _expect_error(
        _memory_top(lambda memory: memory.mark_memory_style(MemoryStyle.block).mark_memory_style(MemoryStyle.registers)),
        "different values on Memory instance"
    )

class _Stream(ReadyValid):
    data = Unsigned(8)

def _fifo_top(*fifos):
    """
    Creates a class with a chain of FIFOs. Each function in 'fifos' creates one.
    """
    class top(Module):
        clk = ClkPort()
        rst = RstPort()
        input_port = Input(_Stream)
        output_port = Output(_Stream)
        def body(self):
            stream = self.input_port
            self.fifos = tuple(function() for function in fifos)
            for fifo in self.fifos:
                fifo.input_port <<= stream
                stream = fifo.output_port
                if isinstance(fifo, CdcFifo):
                    fifo.input_clock_port <<= self.clk
                    fifo.input_reset_port <<= self.rst
                    fifo.output_clock_port <<= self.clk
                    fifo.output_reset_port <<= self.rst
            self.output_port <<= stream
            del fifo, stream
    return top

@pytest.mark.parametrize("fifo_class", (Fifo, ZeroDelayFifo, CdcFifo))
def test_fifo_memory_style(fifo_class):
    netlist = _elaborate(_fifo_top(lambda: fifo_class(16).mark_memory_style(MemoryStyle.block)))
    for back_end, attributes in ((YosysSystemVerilog, 'ram_style = "block"'), (_quartus, 'ramstyle = "M10K"'), (SystemVerilog, None)):
        rtl = _generate(netlist, back_end)
        assert _array_attributes(rtl) == [attributes]
        assert set(_instance_attributes(rtl).values()) == {None}

def test_fifos_with_different_memory_styles():
    rtl = _generate(_elaborate(_fifo_top(
        lambda: Fifo(16),
        lambda: Fifo(16).mark_memory_style(MemoryStyle.block),
        lambda: Fifo(16).mark_memory_style(MemoryStyle.distributed),
        lambda: Fifo(16).mark_memory_style(MemoryStyle.block).mark_memory_style(MemoryStyle.block),
    )), YosysSystemVerilog)
    assert sorted(_array_attributes(rtl), key=str) == [None, 'ram_style = "block"', 'ram_style = "distributed"']

@pytest.mark.parametrize("depth", (0, 1))
def test_fifo_without_memory_ignores_style(depth):
    """
    A design can mark all of its FIFOs, whatever their depth is
    """
    def generate(mark):
        return _generate(_elaborate(_fifo_top(lambda: mark(Fifo(depth)))), YosysSystemVerilog)
    assert generate(lambda fifo: fifo.mark_memory_style(MemoryStyle.block)) == generate(lambda fifo: fifo)

def test_bad_fifo_memory_style():
    _expect_error(_fifo_top(lambda: Fifo(16).mark_memory_style("block")), "must be a MemoryStyle")
    _expect_error(
        _fifo_top(lambda: Fifo(16).mark_memory_style(MemoryStyle.block).mark_memory_style(MemoryStyle.registers)),
        "different values on Fifo instance"
    )

class _Rams(GenericModule):
    """
    Three memories: one that can be anything, one that can't be a block RAM, and one that's two levels down
    """
    addr = Input(Unsigned(4))
    data_in = Input(Unsigned(8))
    data_out = Output(Unsigned(8))
    clk = ClkPort()
    def construct(self, own_style=None, inner_style=None):
        self.own_style = own_style
        self.inner_style = inner_style
    def body(self):
        def create(registered):
            return Memory(MemoryConfig((MemoryPortConfig(Unsigned(4), Unsigned(8), registered_input=registered), )))
        self.ram = create(True)
        self.asynchronous = create(False)
        self.inner = _InnerRam()
        if self.own_style is not None:
            self.ram.mark_memory_style(self.own_style)
        if self.inner_style is not None:
            self.inner.mark_memory_style(self.inner_style)
        for memory in (self.ram, self.asynchronous, self.inner):
            memory.addr <<= self.addr
            memory.data_in <<= self.data_in
        del memory
        self.data_out <<= self.ram.data_out ^ self.asynchronous.data_out ^ self.inner.data_out

class _InnerRam(Module):
    addr = Input(Unsigned(5))
    data_in = Input(Unsigned(8))
    data_out = Output(Unsigned(8))
    clk = ClkPort()
    def body(self):
        # The size tells it apart from the other ones
        self.ram = Memory(MemoryConfig((MemoryPortConfig(Unsigned(5), Unsigned(8)), )))
        self.ram.addr <<= self.addr
        self.ram.data_in <<= self.data_in
        self.data_out <<= self.ram.data_out

def _rams_top(*cores):
    class top(Module):
        clk = ClkPort()
        addr = Input(Unsigned(4))
        data_in = Input(Unsigned(8))
        data_out = Output(Unsigned(8))
        def body(self):
            self.cores = tuple(function() for function in cores)
            for core in self.cores:
                core.addr <<= self.addr
                core.data_in <<= self.data_in
            del core
            outputs = tuple(core.data_out for core in self.cores)
            self.data_out <<= xor_gate(*outputs) if len(outputs) > 1 else outputs[0]
    return top

def _get_styles(core, netlist) -> tuple:
    """
    Returns the styles of the three memories
    """
    back_end = YosysSystemVerilog(StrStream())
    netlist.generate(back_end)
    rtl = str(back_end.stream_class)
    def get_style(memory):
        text = re.search(rf"^module {back_end.get_module_name(memory)} \(.*?^endmodule", rtl, re.DOTALL | re.MULTILINE).group(0)
        attributes, = _array_attributes(text)
        return attributes and re.fullmatch('ram_style = "(.*)"', attributes).group(1)
    return tuple(get_style(memory) for memory in (core.ram, core.asynchronous, core.inner.ram))

BLOCK, DISTRIBUTED, REGISTERS, AUTO = MemoryStyle.block, MemoryStyle.distributed, MemoryStyle.registers, MemoryStyle.auto

@pytest.mark.parametrize("top_style, core_style, own_style, inner_style, expected", (
    (None, None, None, None, (None, None, None)),
    (None, DISTRIBUTED, None, None, ("distributed", "distributed", "distributed")),
    (REGISTERS, None, None, None, ("registers", "registers", "registers")),
    (REGISTERS, DISTRIBUTED, None, None, ("distributed", "distributed", "distributed")), # The closest one counts
    (None, DISTRIBUTED, BLOCK, None, ("block", "distributed", "distributed")),
    (None, DISTRIBUTED, None, REGISTERS, ("distributed", "distributed", "registers")),
    (None, DISTRIBUTED, AUTO, AUTO, (None, "distributed", None)), # Back to what the tool decides
    (None, BLOCK, None, None, ("block", None, "block")), # Ignored where it's impossible
    (REGISTERS, BLOCK, None, None, ("block", None, "block")), # Not even the one from further out
))
def test_inherited_memory_style(top_style, core_style, own_style, inner_style, expected):
    def create_core():
        core = _Rams(own_style, inner_style)
        return core if core_style is None else core.mark_memory_style(core_style)
    with Netlist().elaborate() as netlist:
        inst = _rams_top(create_core)()
        if top_style is not None:
            inst.mark_memory_style(top_style)
    assert _get_styles(inst.cores[0], netlist) == expected

def test_module_sharing_with_inherited_marks():
    styles = (BLOCK, REGISTERS, None, BLOCK)
    def create(style):
        return lambda: _Rams() if style is None else _Rams().mark_memory_style(style)
    with Netlist().elaborate() as netlist:
        inst = _rams_top(*(create(style) for style in styles))()
    assert [_get_styles(core, netlist) for core in inst.cores] == [
        ("block", None, "block"), ("registers", "registers", "registers"), (None, None, None), ("block", None, "block")
    ]
    names = [netlist.get_module_class_name(core) for core in inst.cores]
    assert names[0] == names[3] and len(set(names)) == 3

def test_default_marks():
    """
    Only modules that accept a default get it. 'mark' is only for the module itself.
    """
    class _Marked(_AddOne):
        def accepts_default_mark(self, mark, **arguments):
            return mark == "mark_custom" and arguments["value"] != 0

    class _Middle(Module):
        data_in = Input(Unsigned(4))
        data_out = Output(Unsigned(4))
        def body(self):
            self.plain = _AddOne()
            self.inherits = _Marked()
            self.has_own = _Marked().mark("mark_custom", value=3)
            self.refuses = _Marked().mark_default("mark_custom", value=0)
            self.data_out <<= self.refuses(self.has_own(self.inherits(self.plain(self.data_in))))

    class top(_Top):
        def body(self):
            self.middle = _Middle().mark_default("mark_custom", value=1, other=2).mark("mark_custom", value=4)
            self.y <<= self.middle(self.a)

    assert _instance_attributes(_generate(_elaborate(top), _MarkingBackEnd)) == {
        "middle": "custom = 4, other = 0",
        "plain": None,
        "inherits": "custom = 1, other = 2",
        "has_own": "custom = 3, other = 0",
        "refuses": None
    }

def test_bad_default_marks():
    def create(function):
        class top(_Top):
            def body(self):
                self.inner = _AddOne()
                self.y <<= self.inner(self.a)
                function(self.inner)
        return top

    _expect_error(create(lambda inner: inner.mark_default("custom")), "must start with 'mark_'")
    _expect_error(create(lambda inner: inner.mark_default("mark_custom", value=[1])), "must be hashable")
    _expect_error(create(lambda inner: inner.mark_default("mark_custom", value=1).mark_default("mark_custom", value=2)), "value=1 and value=2")
