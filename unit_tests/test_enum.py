#!/usr/bin/python3
import sys
from pathlib import Path
sys.path.append(str(Path(__file__).parent / ".."))


from typing import *

from silicon import *
from test_utils import *
import inspect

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


if __name__ == "__main__":
    #test_enum1()
    #test_enum_const()
    #test_enum_add()
    #test_enum_and1()
    #test_enum_and2()
    #test_enum_adapt()
    test_enum_adapt_95()
    #test_enum_adapt2("sim")
