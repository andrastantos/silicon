#!/usr/bin/python3
import sys
from pathlib import Path
sys.path.append(str(Path(__file__).parent / ".."))


from typing import *

from silicon import *
from test_utils import *
import inspect
import enum

def test_enum1(mode = "rtl"):
    class E1(Enum):
        first=1
        second=2
        third=3

    class top(Module):
        in_a = Input(EnumNet(E1))
        out_a = Output(EnumNet(E1))

        def body(self):
            self.out_a <<= self.in_a

    class top_tb(top):
        def simulate(self):
            yield 10
            for e in E1:
                self.in_a <<= e
                yield 10
            self.in_a <<= None
            yield 10
            print("Done")

    if mode == "rtl":
        test.rtl_generation(top, inspect.currentframe().f_code.co_name)
    else:
        test.simulation(top_tb, "test_enum1")

def test_enum_const():
    class E1(Enum):
        first=1
        second=2
        third=3

    class top(Module):
        in_a = Input(EnumNet(E1))
        out_a = Output(EnumNet(E1))

        def body(self):
            self.out_a <<= E1.first

    test.rtl_generation(top, inspect.currentframe().f_code.co_name)

@pytest.mark.parametrize("support_enum", [False, True])
def test_local_enum_names(support_enum):
    class First(Module):
        class States(Enum):
            idle = 0
            busy = 1

        state = Output(EnumNet(States))
        def body(self):
            self.state <<= First.States.busy

    class Second(Module):
        class States(Enum):
            idle = 1
            done = 0

        state = Output(EnumNet(States))
        def body(self):
            self.state <<= Second.States.done

    class top(Module):
        a = Output(EnumNet(First.States))
        b = Output(EnumNet(Second.States))
        def body(self):
            self.a <<= First()()
            self.b <<= Second()()

    with Netlist().elaborate() as netlist:
        top()
    rtl = StrStream()
    back_end = SystemVerilog(rtl)
    back_end.support_enum = support_enum
    netlist.generate(back_end)
    text = str(rtl)
    if support_enum:
        assert text.count("typedef enum") == 2
        assert "output States a" in text
        assert "output States_1 b" in text
        assert "States__idle=1'h0" in text
        assert "States_1__idle=1'h1" in text
    else:
        assert text.count("`define States__idle 1'h0") == 1
        assert text.count("`define States_1__idle 1'h1") == 1
    prefix = "" if support_enum else "`"
    assert f"assign state = {prefix}States__busy;" in text
    assert f"assign state = {prefix}States_1__done;" in text

@pytest.mark.parametrize("kind", ["struct", "nested", "array"])
@pytest.mark.parametrize("support_enum", [False, True])
def test_enum_only_in_composite(support_enum, kind):
    """
    The definition of an enum is needed even if there's nothing with that type, except for the members of a Struct or an Array. Two of them
    can have the same name in this case as well.
    """
    def make_type(enum_net):
        class Inner(Struct):
            state = enum_net
            data = Unsigned(4)
        class Outer(Struct):
            inner = Inner
            valid = logic
        return {"struct": Inner, "nested": Outer, "array": Array(enum_net, 2)}[kind]

    first = make_type(EnumNet(Enum("States", "idle busy", start=0)))
    second = make_type(EnumNet(Enum("States", "idle ready done", start=0)))

    class top(Module):
        clk = ClkPort()
        a = Input(first)
        b = Input(second)
        reg_a = Output(first)
        reg_b = Output(second)
        def body(self):
            self.reg_a <<= Reg(self.a)
            self.reg_b <<= Reg(self.b)

    with Netlist().elaborate() as netlist:
        top()
    rtl = StrStream()
    back_end = SystemVerilog(rtl)
    back_end.support_enum = support_enum
    netlist.generate(back_end)
    text = str(rtl)
    if support_enum:
        assert text.count("typedef enum") == 2
        assert text.count("} States;") == 1
        assert text.count("} States_1;") == 1
        member = {"struct": "state", "nested": "inner_state", "array": "element_0"}[kind]
        assert f"input States a_{member}," in text
        assert f"input States_1 b_{member}," in text
    else:
        assert text.count("`define States__busy 1'h1") == 1
        assert text.count("`define States_1__done 2'h2") == 1

def _create_module(name):
    def body(self):
        self.o <<= self.i
    return type(name, (Module,), {"i": Input(logic), "o": Output(logic), "body": body})

@pytest.mark.parametrize("enum_names, module_name, top_name, name_prefix, expected", (
    (("States", "States"), "States_1", "top", None, ("States", "States_2")),
    (("States", ), "States", "top", None, ("States_1", )),
    (("States", ), "Inner", "States", None, ("States_1", )),
    (("my_States", ), "States", "top", "my", ("my_States_1", )), # The prefix counts as well
    (("States", ), "States__busy", "top", None, ("States_1", )), # The values are global names too
    (("buf", ), "Inner", "top", None, ("buf_1", )), # A keyword
    (("wire_name", ), "Inner", "top", None, ("wire_name_1", )),
    (("inst_name", ), "Inner", "top", None, ("inst_name_1", )),
    (("States", ), "Inner", "top", None, ("States", )),
), ids=("numbered", "module", "top", "prefix", "value", "keyword", "wire", "instance", "none"))
def test_enum_name_collision(enum_names, module_name, top_name, name_prefix, expected):
    """
    Nothing else in the generated code can have the name of an enum
    """
    enums = [EnumNet(Enum(name, f"idle busy value_{idx}", start=0)) for idx, name in enumerate(enum_names)]
    def body(self):
        self.inst_name = _create_module(module_name)()
        self.inst_name.i <<= self.i
        self.wire_name = Wire(logic)
        self.wire_name <<= ~self.inst_name.o
        self.o <<= self.wire_name
        for idx in range(len(enums)):
            port = getattr(self, f"b{idx}")
            port <<= getattr(self, f"a{idx}")
    ports = {"i": Input(logic), "o": Output(logic)}
    for idx, net_type in enumerate(enums):
        ports.update({f"a{idx}": Input(net_type), f"b{idx}": Output(net_type)})
    top = type(top_name, (Module,), {**ports, "body": body})

    with Netlist().elaborate() as netlist:
        top()

    def generate(support_enum):
        rtl = StrStream()
        back_end = SystemVerilog(rtl)
        back_end.support_enum = support_enum
        netlist.generate(back_end, name_prefix=name_prefix)
        return str(rtl)

    text = generate(True)
    for idx, name in enumerate(expected):
        assert f"}} {name};" in text
        assert f"{name}__busy=2'h1" in text
        assert f"input {name} a{idx}," in text
    # Macros have nothing to do with other names
    text = generate(False)
    assert f"`define {enum_names[0]}__busy 2'h1" in text

@pytest.mark.parametrize("support_enum", [False, True])
def test_enum_value_name_collision(support_enum):
    """
    The names of the values have the name of the enum in them, and these can be the same for different enums
    """
    first = Enum("A", "x b__c", start=0)
    second = Enum("A__b", "c x", start=0)

    class top(Module):
        a = Output(EnumNet(first))
        b = Output(EnumNet(second))
        def body(self):
            self.a <<= first.b__c
            self.b <<= second.c

    with Netlist().elaborate() as netlist:
        top()
    rtl = StrStream()
    back_end = SystemVerilog(rtl)
    back_end.support_enum = support_enum
    netlist.generate(back_end)
    text = str(rtl)
    prefix, assign = ("", "=") if support_enum else ("`", " ")
    assert text.count(f"A__b__c{assign}1'h1") == 1
    assert text.count(f"A__b_1__c{assign}1'h0") == 1
    assert f"assign a = {prefix}A__b__c;" in text
    assert f"assign b = {prefix}A__b_1__c;" in text

def _generate_with_local_enums(base, values, support_enum, with_fsm=False):
    """
    Returns the generated code and the names of the modules in it. There's an instance of the same module for each pair of 'values'. All of
    these execute the same class statement in their body.
    """
    remaining_values = list(values)
    class Inner(Module):
        clk = ClkPort()
        rst = RstPort()
        i = Input(logic)
        o = Output(logic)
        def body(self):
            idle_value, busy_value = remaining_values.pop(0)
            class States(base):
                idle = idle_value
                busy = busy_value
            if with_fsm:
                self.fsm = FSM()
                self.fsm.reset_value <<= States.idle
                self.fsm.default_state <<= States.idle
                self.fsm.add_transition(States.idle, self.i, States.busy)
                self.fsm.add_transition(States.busy, ~self.i, States.idle)
                self.o <<= self.fsm.state == States.busy
            else:
                self.state = Wire(EnumNet(States))
                self.state <<= Reg(Select(self.i, States.idle, States.busy))
                self.o <<= self.state == States.busy

    class top(Module):
        clk = ClkPort()
        rst = RstPort()
        i = Input(logic)
        o = Output(Unsigned(len(values)))
        def body(self):
            for idx in range(len(values)):
                setattr(self, f"inner{idx}", Inner())
                getattr(self, f"inner{idx}").i <<= self.i
            self.o <<= concat(*(getattr(self, f"inner{idx}").o for idx in range(len(values))))

    with Netlist().elaborate() as netlist:
        top()
    rtl = StrStream()
    back_end = SystemVerilog(rtl)
    back_end.support_enum = support_enum
    netlist.generate(back_end)
    text = str(rtl)
    definition = "typedef enum" if support_enum else "__idle "
    return (
        sum(definition in line for line in text.split("\n") if line.startswith(("typedef", "`define"))),
        sorted(line.split()[1] for line in text.split("\n") if line.startswith("module "))
    )

@pytest.mark.parametrize("support_enum", [False, True])
@pytest.mark.parametrize("with_fsm", [False, True])
def test_enum_in_body_shares_module(with_fsm, support_enum):
    fsm_modules = ["FSM", "FSMLogic"] if with_fsm else []
    assert _generate_with_local_enums(Enum, [(0, 1)] * 3, support_enum, with_fsm) == (1, fsm_modules + ["Inner", "top"])

@pytest.mark.parametrize("support_enum", [False, True])
def test_enum_in_body_with_different_values(support_enum):
    assert _generate_with_local_enums(Enum, [(0, 1), (1, 0), (0, 1)], support_enum) == (2, ["Inner", "Inner_2", "top"])

@pytest.mark.parametrize("support_enum", [False, True])
def test_python_enum_in_body(support_enum):
    """
    These still work, but there's no way to share them
    """
    assert _generate_with_local_enums(enum.Enum, [(0, 1)] * 3, support_enum) == (3, ["Inner", "Inner_2", "Inner_3", "top"])

def test_shared_enum():
    def create(busy_value=1):
        class States(Enum):
            """
            An enum with a description
            """
            idle = 0
            busy = busy_value
        return States

    def create_other():
        class States(Enum):
            idle = 0
            busy = 1
        return States

    def create_with_auto():
        @enum.unique
        class States(Enum):
            idle = enum.auto()
            busy = enum.auto()
        return States

    states = create()
    assert create() is states
    assert create().busy is states.busy
    assert create_with_auto() is create_with_auto()
    # Different values, also if these are equal
    assert create(2) is not states
    assert create(True) is not states
    # It has to be the same class statement
    assert create_other() is not states
    # We don't know where these were created
    assert Enum("States", "idle busy") is not Enum("States", "idle busy")
    # These can't be hashed
    assert create([1]) is not create([1])

    assert issubclass(states, enum.Enum)
    assert [(state.name, state.value) for state in states] == [("idle", 0), ("busy", 1)]
    assert states(0) is states.idle and states["busy"] is states.busy

def test_enum_with_attributes_is_not_shared():
    """
    Methods and other attributes can be different every time, even if the values are the same
    """
    def create_with_method(offset):
        class States(Enum):
            idle = 0
            busy = 1
            def get_next(self):
                return self.value + offset
        return States

    def create_with_special_method(text):
        class States(Enum):
            idle = 0
            busy = 1
            def __str__(self):
                return text
        return States

    def create_with_property(offset):
        class States(Enum):
            idle = 0
            busy = 1
            @property
            def next_value(self):
                return self.value + offset
        return States

    assert [create_with_method(offset).idle.get_next() for offset in (1, 2)] == [1, 2]
    assert [str(create_with_special_method(text).idle) for text in ("a", "b")] == ["a", "b"]
    assert [create_with_property(offset).idle.next_value for offset in (1, 2)] == [1, 2]

class _GlobalStates(Enum):
    idle = 0
    busy = 1

@pytest.mark.parametrize("kind", ["local", "with_attributes", "global", "called", "derived"])
def test_enum_is_read_only(kind):
    """
    The body of a module is executed later than the module is created, so it would see all the changes that were made in the meantime
    """
    def create_local():
        class States(Enum):
            idle = 0
            busy = 1
        return States

    def create_with_attributes():
        class States(Enum):
            idle = 0
            busy = 1
            def __init__(self, value):
                self.next_value = value + 1
            @property
            def label(self):
                return f"{self.name}{self.next_value}"
        return States

    def create_derived():
        class Base(Enum):
            def get_name(self):
                return self.name
        @final
        class States(Base):
            idle = 0
            busy = 1
        assert States.idle.get_name() == "idle"
        return States

    create = {
        "local": create_local,
        "with_attributes": create_with_attributes,
        "global": lambda: _GlobalStates,
        "called": lambda: Enum("States", "idle busy", start=0),
        "derived": create_derived,
    }[kind]
    for _ in range(2):
        states = create()
        for target, name in ((states, "note"), (states.idle, "note"), (states, "__doc__"), (states.idle, "_value_")):
            with pytest.raises(AttributeError, match=f"Can't change '{name}'"):
                setattr(target, name, "a")
            with pytest.raises(AttributeError, match=f"Can't change '{name}'"):
                delattr(target, name)
        with pytest.raises(AttributeError):
            states.busy = 5
        assert not hasattr(states, "note") and not hasattr(states.idle, "note")
        assert [(state.name, state.value) for state in states] == [("idle", 0), ("busy", 1)]
    if kind == "with_attributes":
        assert states.busy.label == "busy2"

def test_enum_copies():
    import copy
    import pickle
    assert copy.deepcopy(_GlobalStates.busy) is _GlobalStates.busy
    assert pickle.loads(pickle.dumps(_GlobalStates.busy)) is _GlobalStates.busy

def test_exported_enum():
    import silicon
    from silicon.sil_enum import Enum as SiliconEnum
    assert silicon.Enum is SiliconEnum

def test_local_enum_cast():
    first = EnumNet(Enum("States", "idle busy", start=0))
    second = EnumNet(Enum("States", "idle done", start=0))
    numbered = EnumNet(Enum("States_1", "idle active", start=0))

    class top(Module):
        a = Input(first)
        b = Output(second)
        c = Input(numbered)
        def body(self):
            self.b <<= explicit_adapt(self.a, second)

    with Netlist().elaborate() as netlist:
        top()
    rtl = StrStream()
    back_end = SystemVerilog(rtl)
    back_end.support_enum = True
    netlist.generate(back_end)
    assert "input States_1 c" in str(rtl)
    assert "output States_2 b" in str(rtl)
    assert "assign b = States_2'(a);" in str(rtl)

def test_local_enum_names_custom_order():
    """
    The names don't depend on 'generate_order', which back-ends can override
    """
    class CustomOrder(SystemVerilog):
        def generate_order(self, netlist, file_names=None, out_dir=None):
            modules = [instances[0] for variants in netlist.module_variants.values() for instances in variants.values()]
            net_types = [net_type for net_types in netlist.net_types.values() for net_type in dict.fromkeys(net_types)]
            return {self.stream_class("all.sv", "w"): (modules, net_types)}

    first = EnumNet(Enum("States", "idle busy", start=0))
    second = EnumNet(Enum("States", "idle done", start=0))
    class top(Module):
        a = Input(first)
        b = Input(second)
        o = Output(logic)
        def body(self):
            self.o <<= (self.a == first.base_type.busy) & (self.b == second.base_type.done)

    with Netlist().elaborate() as netlist:
        top()
    rtl = StrStream()
    netlist.generate(CustomOrder(rtl))
    assert "`define States__busy 1'h1" in str(rtl)
    assert "`define States_1__done 1'h1" in str(rtl)
    assert "`States__busy" in str(rtl).split("module top")[1]
    assert "`States_1__done" in str(rtl).split("module top")[1]

def test_enum_add(mode = "rtl"):
    class E1(Enum):
        first=1
        second=2
        third=3

    class top(Module):
        in_a = Input(EnumNet(E1))
        out_a = Output()

        def body(self):
            self.out_a <<= E1.first + self.in_a

    class top_tb(top):
        def simulate(self):
            yield 10
            for e in E1:
                self.in_a <<= e
                yield 10
            self.in_a <<= None
            yield 10
            print("Done")

    if mode == "rtl":
        test.rtl_generation(top, inspect.currentframe().f_code.co_name)
    else:
        test.simulation(top_tb, "test_enum_add")

def test_enum_and1():
    class E1(Enum):
        zero=0
        first=1
        second=2
        third=3

    class top(Module):
        in_a = Input(EnumNet(E1))
        out_a = Output(EnumNet(E1))

        def body(self):
            self.out_a <<= E1.first & self.in_a

    with ExpectError(SyntaxErrorException):
        test.rtl_generation(top, inspect.currentframe().f_code.co_name)

def test_enum_and2():
    class E1(Enum):
        first=1
        second=2
        third=3

    class top(Module):
        in_a = Input(EnumNet(E1))
        out_a = Output()

        def body(self):
            self.out_a <<= E1.first & self.in_a

    test.rtl_generation(top, inspect.currentframe().f_code.co_name)

@skip_iverilog
def test_enum_adapt():
    class E1(Enum):
        zero=0
        first=1
        second=2
        third=3

    class top(Module):
        in_a = Input(logic)
        out_a = Output(EnumNet(E1))

        def body(self):
            self.out_a <<= explicit_adapt(self.in_a, EnumNet(E1))

    test.rtl_generation(top, inspect.currentframe().f_code.co_name)

def test_enum_adapt_95():
    class E1(Enum):
        zero=0
        first=1
        second=2
        third=3

    class top(Module):
        in_a = Input(Unsigned(15))
        out_a = Output(EnumNet(E1))
        out_b = Output(Unsigned(15))

        def body(self):
            self.out_a <<= explicit_adapt(self.in_a, EnumNet(E1))
            self.out_b <<= explicit_adapt(self.out_a, Unsigned(15))

    def customizer(back_end):
        back_end.support_cast = False

    test.rtl_generation(top, inspect.currentframe().f_code.co_name, back_end_customizer=customizer)



@skip_iverilog
def test_enum_adapt2(mode = "rtl"):
    class E1(Enum):
        zero=0
        first=1
        second=2
        third=3

    class top(Module):
        in_a = Input(Unsigned(5))
        out_a = Output(EnumNet(E1))

        def body(self):
            self.out_a <<= explicit_adapt(self.in_a, EnumNet(E1))

    class top_tb(top):
        def simulate(self):
            yield 10
            for e in range(4):
                self.in_a <<= e
                yield 10
            self.in_a <<= None
            yield 10
            print("Done")

    if mode == "rtl":
        test.rtl_generation(top, inspect.currentframe().f_code.co_name)
    else:
        test.simulation(top_tb, "test_enum_adapt2")


def test_enum_adapt2_sim():
    test_enum_adapt2("sim")


@pytest.mark.parametrize("enum_type", (Enum, enum.Enum), ids=("silicon", "python"))
@pytest.mark.parametrize("junction", (Input, Output, Wire))
def test_enum_is_not_a_net_type(junction, enum_type):
    class States(enum_type):
        idle = 0
        busy = 1
    with pytest.raises(SyntaxErrorException, match="States is an enum, not a net type. Use EnumNet\\(States\\) instead"):
        junction(States)
    junction(EnumNet(States))

@pytest.mark.parametrize("not_a_type", (8, "logic", int, Unsigned), ids=("number", "string", "class", "function"))
@pytest.mark.parametrize("junction", (Input, Output, Wire))
def test_junction_needs_a_net_type(junction, not_a_type):
    with pytest.raises(SyntaxErrorException) as error:
        junction(not_a_type)
    assert "is not a net type. Use something like logic, Unsigned(8) or a Struct instead" in " ".join(str(error.value).split())

@pytest.mark.parametrize("enum_type", (Enum, enum.Enum), ids=("silicon", "python"))
@pytest.mark.parametrize("composite", (Struct, Interface, ReadyValid), ids=lambda t: t.__name__)
def test_enum_is_not_a_member(composite, enum_type, capsys):
    """It's legal to have an enum in a composite, but it's not a member. There's a single warning, for the class that has it"""
    class States(enum_type):
        idle = 0
        busy = 1
    class Item(composite):
        count = Unsigned(8)
        state = States
    class Derived(Item):
        pass
    Input(Item)
    Output(Derived)
    assert "state" not in Item.get_members() and "count" in Item.get_members()
    assert Item.state is States
    assert capsys.readouterr().out == "WARNING: 'state' is not a member of Item: States is an enum, not a net type. Use EnumNet(States) for a member\n"

@pytest.mark.parametrize("enum_type", (Enum, enum.Enum), ids=("silicon", "python"))
@pytest.mark.parametrize("composite", (Struct, Interface), ids=lambda t: t.__name__)
def test_enum_defined_in_composite(composite, enum_type, capsys):
    """The definition of an enum is not a member, but it's not a mistake either"""
    class Base(composite):
        count = Unsigned(8)
        class Color(enum_type):
            red = 0
            green = 1
        color = EnumNet(Color)
    class Derived(Base):
        other_color = EnumNet(Base.Color)
    assert list(Derived.get_members()) == ["count", "color", "other_color"]
    Input(Derived)
    assert capsys.readouterr().out == ""

@pytest.mark.parametrize("create", (Reverse, lambda net_type: Array(net_type, 2)), ids=("Reverse", "Array"))
def test_enum_needs_a_net_type(create):
    class States(Enum):
        idle = 0
        busy = 1
    with pytest.raises(SyntaxErrorException, match="States is an enum, not a net type. Use EnumNet\\(States\\) instead"):
        create(States)
    create(EnumNet(States))

if __name__ == "__main__":
    #test_enum1()
    #test_enum_const()
    #test_enum_add()
    #test_enum_and1()
    #test_enum_and2()
    #test_enum_adapt()
    test_enum_adapt_95()
    #test_enum_adapt2("sim")
