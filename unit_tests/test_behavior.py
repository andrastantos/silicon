import sys
from pathlib import Path

sys.path.append(str(Path(__file__).parent / ".."))
sys.path.append(str(Path(__file__).parent / ".."/ "unit_tests"))

from typing import *

from silicon import *
from test_utils import *
import pytest

iadd_call_cnt = 0

class BehaviorBase(object):
    base_attribute = "basic"
    def say_hello(self):
        print("oh, hello!")

class BehavingType(NetType, BehaviorBase):
    class_member = 42
    regular_value = "normal"
    prop_value = "hello"
    @classmethod
    def setup_junction(cls, junction):
        super().setup_junction(junction)
        # Class attributes are shared, but this one belongs to a single port
        junction.own_list = []
    def behavior_method(self, x):
        return x+1
    @property
    def prop(self):
        return self.prop_value
    @prop.setter
    def prop(self, x):
        self.prop_value = x
    def __iadd__(self, other):
        globals()['iadd_call_cnt'] += 1
        super().say_hello()
        return self


class _OldBehaviors:
    def hello(self):
        return 1

@pytest.mark.parametrize("base", (Struct, Interface, NetType))
@pytest.mark.parametrize("members", ({"Behaviors": _OldBehaviors}, {"get_behaviors": classmethod(lambda cls: None)}), ids=("class", "method"))
def test_old_behaviors(base, members):
    """Types used to have a 'Behaviors' class for their methods. It must not be ignored silently"""
    old_type = type("OldType", (base, ), dict(members))
    derived_type = type("DerivedType", (old_type, ), {})
    for net_type in (old_type, derived_type):
        for create in (Input, Output, Wire, lambda net_type: Wire().set_net_type(net_type)):
            with pytest.raises(SyntaxErrorException, match=r"aren't\s+supported\s+anymore"):
                create(net_type)

def test_main():
    j1 = Junction()
    i1 = Input()
    o1 = Output()
    w1 = Wire()
    j2 = Junction(BehavingType)
    i2 = Input(BehavingType)
    o2 = Output(BehavingType)
    w2 = Wire(BehavingType)

    print(f"o2.class_member: {o2.class_member}")
    w2 += w1
    assert iadd_call_cnt == 1
    i2 += w2
    assert iadd_call_cnt == 2
    w1.set_net_type(BehavingType)
    w1 += w2
    assert iadd_call_cnt == 3
    assert w2.class_member == 42
    try:
        print(j1.class_member)
        assert False, "This should have failed!"
    except AttributeError:
        pass
    assert w1.regular_value == "normal"
    w1.regular_value = "not so much anymore"
    assert w1.regular_value == "not so much anymore"
    assert w2.regular_value == "normal"
    assert w1.prop == "hello"
    w1.prop = "goodbye"
    assert w1.prop == "goodbye"
    assert w2.prop == "hello"
    assert w2.base_attribute == "basic"
    w1.own_list.append(1)
    assert w1.own_list == [1] and w2.own_list == []
    assert w1.behavior_method(1) == 2 and w1.set_net_type(BehavingType) is None
    assert type(w1) is type(w2)
if __name__ == "__main__":
    test_main()

