from abc import abstractmethod
from typing import Tuple, Dict, Optional, Set, Any, Type, Sequence, Callable, Union
import inspect
import operator
from .net_type import NetType, KeyKind, NetTypeMeta
from .ordered_set import OrderedSet
from .exceptions import SyntaxErrorException, SimulationException
from .utils import convert_to_junction, is_iterable, is_input_port, is_output_port, get_caller_local_junctions, is_module, MEMBER_DELIMITER, Context, is_net_type, check_net_type, first, adapt, NetValue, get_sim_bits
from .port import KeyKind
from collections import OrderedDict
from collections.abc import Mapping
from enum import Enum


class IgnoreMeAfterIlShift(object):
    pass

class CompositeSimValue(object):
    """
    The simulation value of a composite: the values of the members are attributes of it

    It can be compared to another one, and to anything that can be assigned to a composite during simulation: a tuple or a dictionary with the
    values of the members. As for numbers, the result is None if it's not known: that's if some members are X, but the others are all equal.
    """
    def _is_equal(self, other: Any) -> Optional[int]:
        members = vars(self)
        if is_junction_base(other):
            other = other.sim_value
        if other is None:
            return None
        if isinstance(other, CompositeSimValue):
            other = vars(other)
        elif not isinstance(other, Mapping):
            if not is_iterable(other):
                raise SimulationException(f"The value of a composite can't be compared to {other}")
            other = tuple(other)
            if len(other) != len(members):
                raise SimulationException(f"The value of a composite with {len(members)} members can't be compared to {len(other)} values")
            other = dict(zip(members, other))
        if members.keys() != other.keys():
            raise SimulationException(f"The value of a composite with the members {', '.join(members)} can't be compared to one with {', '.join(other)}")
        ret_val = 1
        for name, value in members.items():
            other_value = other[name]
            if any(v is None or (isinstance(v, NetValue) and v.value is None) for v in (value, other_value)):
                is_equal = None
            else:
                is_equal = JunctionBase._safe_call_by_name(value, "__eq__", other_value)
            if is_equal == 0:
                return 0
            if is_equal is None:
                ret_val = None
        return ret_val

    def __eq__(self, other: Any) -> Optional[int]:
        return self._is_equal(other)

    def __ne__(self, other: Any) -> Optional[int]:
        is_equal = self._is_equal(other)
        return None if is_equal is None else 1 - is_equal

    def __repr__(self) -> str:
        return f"({', '.join(f'{name}={value}' for name, value in vars(self).items())})"

_COMPARISONS = {"__eq__": "__eq__", "__ne__": "__ne__", "__lt__": "__gt__", "__gt__": "__lt__", "__le__": "__ge__", "__ge__": "__le__"}
_BINARY_OPERATORS = ("__add__", "__sub__", "__mul__", "__lshift__", "__rshift__", "__and__", "__xor__", "__or__")

def _get_reflected_name(name: str) -> str:
    """
    Returns the name of the operator that Python calls on the right-hand side, if the one on the left-hand side doesn't support it
    """
    return _COMPARISONS.get(name) or f"__r{name[2:]}"

def get_operator_function(name: str) -> Callable:
    """
    Returns the function that does the same as the operator. For reflected ones, such as '__radd__', that's the normal one: '+'.
    """
    if name not in _BINARY_OPERATORS and name.startswith("__r") and f"__{name[3:]}" in _BINARY_OPERATORS:
        name = f"__{name[3:]}"
    return getattr(operator, name)

def _has_type_operator(operand: Any, name: Optional[str]) -> bool:
    """
    Returns True if 'operand' is a net with a known type, and this type has its own version of an operator
    """
    if isinstance(operand, ScopedPort):
        operand = operand.get_underlying_junction()
    return name in getattr(type(operand), "_type_operators", ())

def _create_operator_gate(gate: type, operands: Sequence[Tuple[Any, Optional[str]]]) -> 'Junction':
    """
    Creates the gate for an operator of a junction. 'operands' has the operands with the name of the operator that they could replace.
    The name is None if the operand doesn't have one, because it's not a net.

    If the type of an operand isn't known yet, we can't know if it has its own version of the operator. The gate can, later: see
    'Gate.get_replacement'.
    """
    output = gate(*(operand for operand, _ in operands))
    output.get_parent_module().replaceable_operands = tuple(operands)
    return output

# The operators of junctions that net types can replace with their own
_REPLACEABLE_OPERATORS = (*_COMPARISONS, *_BINARY_OPERATORS, *map(_get_reflected_name, _BINARY_OPERATORS), "__neg__", "__pos__", "__abs__", "__invert__")

def _get_unknown_type_message(action: str, advice: str = "Use") -> str:
    return (
        f"Can't {action}: the type of this net isn't known yet. Silicon only works out the types after 'body' is done. "
        f"{advice} a net that has a type, such as 'typed_net = Wire(SomeType)' with 'typed_net <<= ...'."
    )

class JunctionBase(object):
    """
    Pretty much same as Junction, but allows for wrappers, such as ScopedPort.

    At this point, the only two things deriving from JunctionBase are
    Junction (d'uh) and ScopedPort.
    """
    def __new__(cls, *args, **kwargs):
        # Clean up all arguments before passing down the __new__-chain.
        # This is important, because - for typed ports - we'll eventually
        # end up in NetType.__new__ which is tricky. It uses the number of
        # arguments passed in to determine if we wanted a type-cast or a new
        # type instance.
        return super().__new__(cls)

    def __init__(self, parent_module: Optional['Module'] = None):
        # !!!!! SUPER IMPORTANT !!!!!
        # In most cases, Ports of a Module are set on the cls level, not inside __init__() (or construct()).
        # There is a generic 'deepcopy' call in _init_phase2 that creates the instance-level copies for all the ports.
        # This means that __init__ for those ports is not getting called, the instance-level port is not a brand new
        # object, it's a copy of an already live one. This means, that none of this code gets executed for instance-level
        # ports. Things that *do* need to get executed in all contexts, should go into '_init_phase2'. That in turn
        # will get called from '_init_phase2' of 'Module'.
        assert parent_module is None or is_module(parent_module)

        super().__init__()
        self._parent_module = parent_module
        self._no_rtl = False # If set to true, we'll try to not generate RTL code for this junction, by not registering it in Tracer or in _body
        self._scoped_ports = []
        if parent_module is not None:
            self._init_phase2(parent_module)

    def _init_phase2(self, parent_module: 'Module'):
        assert parent_module is not None
        self._parent_module = parent_module
        parent_module._impl.netlist.symbol_table[parent_module].add_auto_symbol(self)

    def __getitem__(self, key: Any) -> Any:
        if Context.current() == Context.simulation:
            return self.get_net_type().get_slice(key, self)
        else:
            from .member_access import UniSlicer
            return UniSlicer(self, key, KeyKind.Index, self.get_parent_module())

    def __setitem__(self, key: Any, value: Any) -> None:
        if value is IgnoreMeAfterIlShift:
            return
        raise SyntaxErrorException("Assignment to slices is not supported. Use the '<<=' operator instead")

    def __delitem__(self, key: Any) -> None:
        # I'm not sure what this even means in this context
        raise TypeError()

    def __enter__(self) -> 'Junction':
        scoped_port = ScopedPort(convert_to_junction(self))
        self._scoped_ports.append((scoped_port, get_caller_local_junctions(2)))
        return scoped_port


    def __exit__(self, exception_type, exception_value, traceback):
        # TODO: This can be perf optimized: we iterate twice, once in get_caller_local_junctions and once here...
        junctions_after_scope = get_caller_local_junctions(2)
        found = False
        scoped_port, junctions_before_scope = self._scoped_ports[-1]
        for name, junction in junctions_after_scope.items():
            try:
                junction_scoped_port = junction.get_underlying_scoped_port()
            except AttributeError:
                continue
            if junction_scoped_port is scoped_port:
                old_junction = junctions_before_scope.get(name, None)
                if old_junction is not None and found:
                    raise SyntaxErrorException(f"This is not supported: scoped port {self} got assigned to multiple already existing local net references. Can't restore originals.")
                scoped_port._update_real_port(old_junction)
                found = True
        junction = None
        del junctions_after_scope
        del self._scoped_ports[-1]

    def get_parent_module(self) -> Optional['Module']:
        return self._parent_module

    def _is_type_unknown(self) -> bool:
        """
        Returns True if the type of the net isn't known (yet). This is the normal state of most nets inside 'body'.
        """
        return False

    def __getattr__(self, name: str) -> Any:
        # Only called if the normal lookup failed. If that's because a property raised an AttributeError, 'name' is found in the class:
        # the original exception is the interesting one then. Python looks for many '__names__' by itself. Members can start with a
        # single '_' though: that's a common way to mark active-low signals.
        if name.startswith("__") or hasattr(type(self), name) or not self._is_type_unknown():
            return object.__getattribute__(self, name)
        raise AttributeError(_get_unknown_type_message(f"access '{name}'", f"If '{name}' belongs to the type of the net, use"))

    @staticmethod
    def _safe_call_by_name(obj, name, *kargs, **kwargs):
        if obj is None:
            return None
        if type(obj) is int:
            from .number import int_sim_op
            return int_sim_op(obj, name, *kargs, **kwargs)
        return getattr(type(obj), name)(obj, *kargs, **kwargs)

    def _binary_op(self, other: Any, gate: 'Module', name: str) -> Any:
        if _has_type_operator(other, _get_reflected_name(name)):
            return NotImplemented # Python continues with the operator of the other operand
        context = Context.current()
        if context == Context.simulation:
            my_val = self.sim_value
            return JunctionBase._safe_call_by_name(my_val, name, other)
        elif context == Context.elaboration:
            return _create_operator_gate(gate, ((self, name), (other, _get_reflected_name(name))))
        else:
            sup = super()
            return getattr(sup, name)(other)

    def _rbinary_op(self, other: Any, gate: 'Module', name: str) -> Any:
        context = Context.current()
        if context == Context.simulation:
            my_val = self.sim_value
            return JunctionBase._safe_call_by_name(my_val, name, other)
        elif context == Context.elaboration:
            return _create_operator_gate(gate, ((other, None), (self, name)))
        else:
            sup = super()
            return getattr(sup, name)(other)

    def _unary_op(self, gate: 'Module', name: str) -> Any:
        context = Context.current()
        if context == Context.simulation:
            my_val = self.sim_value
            return JunctionBase._safe_call_by_name(my_val, name)
        elif context == Context.elaboration:
            return _create_operator_gate(gate, ((self, name), ))
        else:
            sup = super()
            return getattr(sup, name)()

    def _ninput_op(self, other: Any, gate: 'Module', name: str) -> Any:
        if _has_type_operator(other, _get_reflected_name(name)):
            return NotImplemented # Python continues with the operator of the other operand
        context = Context.current()
        if context == Context.simulation:
            my_val = self.sim_value
            if my_val is None: return None
            return JunctionBase._safe_call_by_name(my_val, name, other)
        elif context == Context.elaboration:
            return _create_operator_gate(gate, ((self, name), (other, _get_reflected_name(name))))
        else:
            sup = super()
            return getattr(sup, name)(other)

    def _rninput_op(self, other, gate: 'Module', name: str) -> Any:
        context = Context.current()
        if context == Context.simulation:
            my_val = self.sim_value
            return JunctionBase._safe_call_by_name(my_val, name, other)
        elif context == Context.elaboration:
            return _create_operator_gate(gate, ((other, None), (self, name)))
        else:
            sup = super()
            return getattr(sup, name)(other)


    def __add__(self, other: Any) -> Any:
        from .gates import sum_gate as gate
        return self._ninput_op(other, gate, "__add__")

    def __sub__(self, other: Any) -> Any:
        from .gates import sub_gate as gate
        return self._binary_op(other, gate, "__sub__")

    def __mul__(self, other: Any) -> Any:
        from .gates import prod_gate as gate
        return self._ninput_op(other, gate, "__mul__")

    #def __floordiv__(self, other: Any) -> Any:
    #def __mod__(self, other: Any) -> Any:
    #def __divmod__(self, other: Any) -> Any:
    #def __pow__(self, other: Any, modulo = None) -> Any:
    #def __truediv__(self, other: Any) -> Any:

    def __lshift__(self, other: Any) -> Any:
        from .gates import lshift_gate as gate
        return self._binary_op(other, gate, "__lshift__")

    def __rshift__(self, other: Any) -> Any:
        from .gates import rshift_gate as gate
        return self._binary_op(other, gate, "__rshift__")

    def __and__(self, other: Any) -> Any:
        from .gates import and_gate as gate
        return self._ninput_op(other, gate, "__and__")

    def __xor__(self, other: Any) -> Any:
        from .gates import xor_gate as gate
        return self._ninput_op(other, gate, "__xor__")

    def __or__(self, other: Any) -> Any:
        from .gates import or_gate as gate
        return self._ninput_op(other, gate, "__or__")



    def __radd__(self, other: Any) -> Any:
        from .gates import sum_gate as gate
        return self._rninput_op(other, gate, "__radd__")

    def __rsub__(self, other: Any) -> Any:
        from .gates import sub_gate as gate
        return self._rbinary_op(other, gate, "__rsub__")

    def __rmul__(self, other: Any) -> Any:
        from .gates import prod_gate as gate
        return self._rninput_op(other, gate, "__rmul__")

    #def __rtruediv__(self, other: Any) -> Any:
    #def __rfloordiv__(self, other: Any) -> Any:
    #def __rmod__(self, other: Any) -> Any:
    #def __rdivmod__(self, other: Any) -> Any:
    #def __rpow__(self, other: Any) -> Any:

    def __rlshift__(self, other: Any) -> Any:
        from .gates import lshift_gate as gate
        return self._rbinary_op(other, gate, "__rlshift__")

    def __rrshift__(self, other: Any) -> Any:
        from .gates import rshift_gate as gate
        return self._rbinary_op(other, gate, "__rrshift__")

    def __rand__(self, other: Any) -> Any:
        from .gates import and_gate as gate
        return self._rninput_op(other, gate, "__rand__")

    def __rxor__(self, other: Any) -> Any:
        from .gates import xor_gate as gate
        return self._rninput_op(other, gate, "__rxor__")

    def __ror__(self, other: Any) -> Any:
        from .gates import or_gate as gate
        return self._rninput_op(other, gate, "__ror__")


    #def __iadd__(self, other: Any) -> Any:
    #def __isub__(self, other: Any) -> Any:
    #def __imul__(self, other: Any) -> Any:
    #def __idiv__(self, other: Any) -> Any:
    #def __itruediv__(self, other: Any) -> Any:
    #def __ifloordiv__(self, other: Any) -> Any:
    #def __imod__(self, other: Any) -> Any:
    #def __ipow__(self, other: Any, modulo = None) -> Any:
    #def __ilshift__(self, other: Any) -> Any:
    #def __irshift__(self, other: Any) -> Any:
    #def __iand__(self, other: Any) -> Any:
    #def __ixor__(self, other: Any) -> Any:
    #def __ior__(self, other: Any) -> Any:

    def __neg__(self) -> Any:
        from .gates import neg_gate as gate
        return self._unary_op(gate, "__neg__")

    def __pos__(self) -> Any:
        from .gates import pos_gate as gate
        junction = self.get_underlying_junction() if isinstance(self, ScopedPort) else self
        # Slices aren't junctions, they don't have a type until they are converted to one
        has_type = isinstance(junction, Junction) and junction.is_specialized()
        if Context.current() == Context.elaboration and not has_type:
            return self._unary_op(gate, "__pos__") # The type could have its own version
        return self

    def __abs__(self) -> Any:
        from .gates import abs_gate as gate
        return self._unary_op(gate, "__abs__")

    def __invert__(self) -> Any:
        from .gates import not_gate as gate, _invert
        from .number import is_number
        if Context.current() == Context.simulation and is_number(self.get_net_type()):
            # Values don't know their length, so they can't be inverted without knowing the type of the net
            my_val = self.sim_value
            if get_sim_bits(my_val) is None:
                return None
            return _invert(my_val, self)
        return self._unary_op(gate, "__invert__")


    def __complex__(self) -> Any:
        context = Context.current()
        if context == Context.simulation:
            return complex(self.sim_value)
        raise ValueError

    def __int__(self) -> Any:
        context = Context.current()
        if context == Context.simulation:
            return int(self.sim_value)
        raise ValueError

    def __float__(self) -> Any:
        context = Context.current()
        if context == Context.simulation:
            return float(self.sim_value)
        raise ValueError

    def __index__(self) -> Any:
        context = Context.current()
        if context == Context.simulation:
            return self.sim_value.__index__()
        raise ValueError


    def __bool__(self) -> bool:
        if Context.current() == Context.elaboration:
            # Python insists on getting a real bool from here, so this can't create a gate
            raise SyntaxErrorException(
                "Nets don't have a value during elaboration, so they can't be used with 'if', 'and', 'or' and 'not', or in chained "
                "comparisons, such as 0 < a < 9. Use '&', '|' and '~' for logic, and 'Select' to choose between values."
            )
        from .gates import bool_gate as gate
        return self._unary_op(gate, "__bool__")

    def __lt__(self, other: Any) -> bool:
        from .gates import lt_gate as gate
        return self._binary_op(other, gate, "__lt__")

    def __le__(self, other: Any) -> bool:
        from .gates import le_gate as gate
        return self._binary_op(other, gate, "__le__")

    def __eq__(self, other: Any) -> bool:
        from .gates import eq_gate as gate
        return self._binary_op(other, gate, "__eq__")

    def __ne__(self, other: Any) -> bool:
        from .gates import ne_gate as gate
        return self._binary_op(other, gate, "__ne__")

    def __gt__(self, other: Any) -> bool:
        from .gates import gt_gate as gate
        return self._binary_op(other, gate, "__gt__")

    def __ge__(self, other: Any) -> bool:
        from .gates import ge_gate as gate
        return self._binary_op(other, gate, "__ge__")

    def ilshift__elab(self, other: Any) -> 'Junction':
        assert False, "We shouldn't ever be here!!!"

    def ilshift__none(self, other: Any) -> 'Junction':
        assert False, "We shouldn't ever be here!!!"
        return super().__ilshift__(other)

    def __ilshift__(self, other: Any) -> 'Junction':
        context = Context.current()
        if context == Context.simulation:
            return self.ilshift__sim(other)
        elif context == Context.elaboration:
            return self.ilshift__elab(other)
        else:
            return self.ilshift__none(other)

    @abstractmethod
    def ilshift__sim(self, other: Any) -> 'Junction':
        raise NotImplementedError()

    @abstractmethod
    def set_source(self, source: Any, scope: 'Module') -> None:
        raise NotImplementedError()

    def set_rtl_attributes(self, **attributes: Union[str, int]) -> 'JunctionBase':
        """
        Adds attributes to the declaration of this net in the generated RTL, exactly as they are given:

            self.stage = Reg(self.data_in).set_rtl_attributes(ASYNC_REG="TRUE", keep=True)

            (* ASYNC_REG = "TRUE", keep *) logic stage;

        Values are strings, integers or bools. True means an attribute without a value.

        - Only the module whose 'body' (or 'construct') calls this gets the attributes, even if the net goes through others as well.
        - The net always gets a declaration, even if it would be part of an expression otherwise.
        - If the net has several names in the module, the one with the driver gets the attributes. That can be a port.
        - For composites, all members get them.
        - Modules that generate their own code can only use this for their ports, and only if they call 'generate_module_header'.

        It can be called several times, but an attribute can only have a single value. Returns the net.
        """
        junction, scope = self._get_junction_for_attributes()
        for name, value in attributes.items():
            if not isinstance(value, (str, int)):
                raise SyntaxErrorException(f"RTL attribute {name} of {junction} must be a string, an integer or a bool. It is {value!r}")
        scope._impl.add_rtl_attributes(junction, attributes)
        return self

    def mark(self, mark: str, **arguments: Any) -> 'JunctionBase':
        """
        Tells the back-end something about the purpose of this net. This way, a design doesn't have to know which attributes the tools of
        the different vendors need.

        During RTL generation, the method of the back-end with the name 'mark' is called with the net and the arguments. It returns the
        attributes for the net, which follow the same rules as the ones from 'set_rtl_attributes'. Back-ends that don't have such a
        method ignore the mark. The name must start with 'mark_'.

        The marks that Silicon knows have their own methods, such as 'mark_synchronizer'. Returns the net.
        """
        if not mark.startswith("mark_"):
            raise SyntaxErrorException(f"The name of a mark must start with 'mark_'. It is '{mark}'")
        junction, scope = self._get_junction_for_attributes()
        scope._impl.add_mark(junction, mark, arguments)
        return self

    def mark_synchronizer(self) -> 'JunctionBase':
        """
        This net is the output of a register that's a stage of a synchronizer between clock domains. All stages have to be marked.
        """
        return self.mark("mark_synchronizer")

    def _get_junction_for_attributes(self) -> Tuple['Junction', 'Module']:
        """
        Returns the junction that gets the attributes or marks, and the module that sets them.
        """
        junction = self.get_underlying_junction()
        if junction is None:
            raise SyntaxErrorException("Can't set RTL attributes on the name of a 'with' statement after its end")
        from .netlist import Netlist
        scope = Netlist.get_current_scope()
        if scope is None or junction.get_parent_module() is None:
            raise SyntaxErrorException(f"RTL attributes of {junction} can only be set in 'body' or 'construct', after it was added to the module")
        return junction, scope

    def allow_auto_bind(self) -> bool:
        """
        Determines if auto-binding to this junction is allowed.
        Always True, except for scoped ports after __exit__
        """
        return True

    def allow_bind(self) -> bool:
        """
        Determines if binding to this junction is allowed.
        Defaults to True, but for scoped junctions, get set to
        False to disallow shananingans, like this:
            with my_port as x:
                x <<= 3
        """
        return True

    def __hash__(self):
        return id(self)


    def __format__(self, format_spec) -> str:
        try:
            sim_value = self.sim_value
        except AttributeError:
            return super().__format__(format_spec)
        if sim_value is None:
            return "None"
        return sim_value.__format__(format_spec)




class EdgeType(Enum):
    NoEdge = 0
    Positive = 1
    Negative = 2
    Undefined = 3

class JunctionList(list):
    """
    A list of junctions, where 'junction in junctions' works as expected: it looks for the junction itself.

    A normal list would use '==', which creates gates (and fails) during elaboration, and compares values during simulation.
    Slices, copies and sums of these lists work the same way.
    NOTE: whatever creates a new container, such as list(), tuple(), sorted() or a list comprehension, still returns a normal one.
    """
    def __contains__(self, junction: Any) -> bool:
        for item in self:
            if item is junction:
                return True
        return False

    def index(self, junction: Any, start: int = 0, stop: Optional[int] = None) -> int:
        for idx in range(*slice(start, stop).indices(len(self))):
            if super().__getitem__(idx) is junction:
                return idx
        raise ValueError("junction is not in the list")

    def count(self, junction: Any) -> int:
        return sum(1 for item in self if item is junction)

    def remove(self, junction: Any) -> None:
        del self[self.index(junction)]

    def __eq__(self, other: Any) -> bool:
        if not isinstance(other, list):
            return NotImplemented
        return len(self) == len(other) and all(mine is theirs for mine, theirs in zip(self, other))

    def __ne__(self, other: Any) -> bool:
        if not isinstance(other, list):
            return NotImplemented
        return not self == other

    def __getitem__(self, key: Any) -> Any:
        ret_val = super().__getitem__(key)
        return JunctionList(ret_val) if isinstance(key, slice) else ret_val

    def copy(self) -> 'JunctionList':
        return JunctionList(self)

    def __add__(self, other: list) -> 'JunctionList':
        if not isinstance(other, list):
            return NotImplemented
        return JunctionList(super().__add__(other))

    def __radd__(self, other: list) -> 'JunctionList':
        if not isinstance(other, list):
            return NotImplemented
        return JunctionList(other + list(self))

class Junction(JunctionBase):
    class NetEdge(object):
        def __init__(self, far_end: 'Junction', scope: 'Module'):
            self.far_end = far_end
            self.scope = scope

    def __init__(self, net_type: Optional[NetTypeMeta] = None, parent_module: 'Module' = None, *, keyword_only: bool = False):
        # !!!!! SUPER IMPORTANT !!!!!
        # In most cases, Ports of a Module are set on the cls level, not inside __init__() (or construct()).
        # There is a generic 'deepcopy' call in _init_phase2 that creates the instance-level copies for all the ports.
        # This means that __init__ for those ports is not getting called, the instance-level port is not a brand new
        # object, it's a copy of an already live one. This means, that none of this code gets executed for instance-level
        # ports. Things that *do* need to get executed in all contexts, should go into '_init_phase2'. That in turn
        # will get called from '_init_phase2' of 'Module'.
        super().__init__(parent_module)
        from .module import Module
        self._partial_sources: Sequence[Tuple[Optional[Sequence[Tuple[Any, KeyKind]]], 'Junction.NetEdge']] = [] # contains slice/member assignments
        self._sinks: Dict['Junction', 'Module'] = {}
        self._in_attr_access = False
        self.keyword_only = keyword_only
        self._member_junctions = OrderedDict() # Contains members for struct/interfaces/vectors
        self._parent_junction = None # Reverences back to the container for struct/interface/vector members
        self._net_type = None
        self._xnet: 'XNet' = None # This is set by Netlist to cache the result of Netlist.get_xnet_for_junction(self)
        if net_type is not None:
            if not is_net_type(net_type):
                raise SyntaxErrorException(f"Net type for a port must be a subclass of NetType.")
            self.set_net_type(net_type)


    def __str__(self) -> str:
        ret_val = self.get_diagnostic_name()
        if not self.is_specialized():
            return ret_val
        ret_val += ": " + str(self.get_net_type())
        if not hasattr(self, "_xnet") or self._xnet is None:
            return ret_val
        try:
            ret_val += f" = {self._xnet.sim_state.value}"
        except AttributeError:
            pass
        return ret_val

    def __repr__(self) -> str:
        ret_val = self.get_diagnostic_name(add_location=False)
        if not self.is_specialized():
            return ret_val
        ret_val += ": " + str(self.get_net_type())
        if not hasattr(self, "_xnet") or self._xnet is None:
            return ret_val
        try:
            ret_val += f" = {self._xnet.sim_state.value}"
        except AttributeError:
            pass
        return ret_val

    def _check_unbound(self, error_context: str = "") -> None:
        """
        Raises an exception if this junction, or any member of it that would be driven by the same source, is already bound.
        """
        if self.has_source():
            raise SyntaxErrorException(f"{error_context}{self} is already bound to {', '.join((str(src.far_end) for _, src in self._partial_sources))}.")

        def check_members(junction: 'Junction', outer_reverse: bool) -> None:
            for member, reverse in junction.get_member_junctions().values():
                reverse ^= outer_reverse
                # The data flows the other way in reversed members: it's OK for those to have a source
                if not reverse and member.has_source():
                    sources = ', '.join((str(src.far_end) for _, src in member._partial_sources))
                    raise SyntaxErrorException(f"{error_context}Can't assign {self} as a whole: its member {member} is already bound to {sources}.")
                check_members(member, reverse)
        check_members(self, False)

    def ilshift__elab(self, other: Any) -> 'Junction':
        self._check_unbound()
        from .netlist import Netlist
        self.set_source(other, Netlist.get_current_scope())
        return self

    def get_underlying_junction(self) -> Optional['Junction']:
        """
        Returns the underlying port object. For most ports, it's just 'self', but for scoped ports and JunctionRefs, it's the underlying port
        """
        return self

    def set_parent_module(self, parent_module: 'Module') -> None:
        assert parent_module is None or is_module(parent_module)
        assert self._parent_module is None or self._parent_module is parent_module
        assert self._parent_junction is None or self._parent_junction._parent_module is parent_module
        if self._parent_module is None:
            self._init_phase2(parent_module)
        # Recurse into members
        for member_junction, _ in self.get_member_junctions().values():
            member_junction.set_parent_module(parent_module)

    def get_outermost_junction(self) -> 'Junction':
        """
        Returns the junction that this one is a direct or indirect member of, or itself if it's not a member of any
        """
        return self if self._parent_junction is None else self._parent_junction.get_outermost_junction()

    def _distribute_partial_sources(self) -> None:
        """
        Partial assignments to a composite are assignments to (parts of) its members: hand them over to those.
        """
        partial_sources = tuple(self._partial_sources)
        if all(key_chain is None for key_chain, _ in partial_sources):
            return
        # Make sure we don't have both full and partial assignments to the same junction
        if self.has_source(allow_partials=False):
            raise SyntaxErrorException(f"You can't have both partial and full assignment to junction '{self}'")
        for _, source_edge in partial_sources:
            source_edge.far_end._sinks.pop(self, None) # The same source can drive several members
        self._partial_sources.clear()
        for key_chain, source_edge in partial_sources:
            for member, member_key_chain, source in self.get_net_type().resolve_partial_source(self, key_chain, source_edge.far_end):
                if len(member_key_chain) > 0:
                    member.set_partial_source(member_key_chain, source, source_edge.scope)
                else:
                    member._check_unbound()
                    member.set_source(source, source_edge.scope)

    def resolve_multiple_sources(self, scope) -> None:
        if self.is_composite():
            self._distribute_partial_sources()
            for member, _ in self.get_member_junctions().values():
                member.resolve_multiple_sources(scope)
        else:
            if len(self._partial_sources) > 0:
                from silicon.member_access import PhiSlice

                key_chains = tuple(partial_source[0] for partial_source in self._partial_sources if partial_source[0] is not None)
                sources = tuple(partial_source[1].far_end for partial_source in self._partial_sources if partial_source[0] is not None)
                #scopes = tuple(partial_source[1].scope for partial_source in self._partial_sources if partial_source[0] is not None)
                if len(key_chains) > 0:
                    # Make sure we don't have both full and partial assignments to the same junction
                    if len(key_chains) != len(self._partial_sources):
                        raise SyntaxErrorException(f"You can't have both partial and full assignment to junction '{self}'")
                    self.phi_slice = PhiSlice(key_chains)
                    self.set_source(self.phi_slice(*sources), scope)

    def get_junction_type(self) -> type:
        if type(self) is Junction:
            return Junction
        for cls in inspect.getmro(type(self))[1:]:
            if issubclass(cls, Junction):
                return cls

    def turn_into_wire(self, source: Any, scope: 'Module') -> None:
        """
        Turns the output of a sub-module of 'scope' into a wire of 'scope', driven by 'source'. All of its sinks and names stay the same.

        The sub-module must be removed afterwards: it doesn't have this output anymore.
        """
        assert is_output_port(self) and not self.is_composite() and not self.has_source()
        self.__class__ = create_junction_type(WireJunction, self.get_net_type())
        self._parent_module = scope
        scope._impl.register_wire(self)
        scope_table = scope._impl.netlist.symbol_table[scope]
        if not scope_table.exists(self):
            scope_table.add_auto_symbol(self)
        self.set_source(source, scope)

    def set_net_type(self, net_type: Optional[NetType]) -> None:
        # Only allow the net_type to be set if it's not yet set.
        if self._net_type is net_type:
            return
        assert not self.is_specialized()
        if net_type is not None:
            self._net_type = net_type
            self.__class__ = create_junction_type(self.get_junction_type(), net_type)
            net_type.setup_junction(self)
            self.connect_composite_members()
            # If we got a type, our sinks might be able to connect their members too...
            for sink in self._sinks.keys():
                sink.connect_composite_members()

    def has_driver(self, allow_non_auto_inputs: bool = False) -> bool:
        """
        Returns True if the port can possibly have a driver (source-chain ends in a wire or an Output)
        """
        def _has_driver(junction: Junction, allow_non_auto_inputs: bool) -> bool:
            # Deals with non-composite junctions only.
            if junction.has_source():
                for _, source_edge in junction._partial_sources:
                    source = source_edge.far_end
                    # An optional input of an enclosing module might not be connected either
                    if is_input_port(source) and (allow_non_auto_inputs or source._auto or source.can_be_deleted()):
                        src_has_driver = _has_driver(source, allow_non_auto_inputs)
                        if src_has_driver:
                            return True
                    else:
                        return True
            # There's no driver. However, we should assume that top level ports have drivers, no matter what
            if junction.get_parent_module()._impl.is_top_level():
                return True
            return False

        # For composite types, we can't easily answer this question. It's the individual members that may or may not have drivers.
        # However, if *any* of the members have a driver, we should consider the whole thing to have a driver.
        # We have to be careful about reversed ports though: those can have drivers, but they don't count (logically they carry back-flow).
        # There is even more trouble: a double-reversed port (a reversed member of a reversed member) does count!
        # Luckily, get_all_member_junctions_with_names already deals with the recursion and the proper resolving of 'reversed'.
        # It even handles non-composites, by just returning 'self' essentially.
        for _, (junction, reverse) in self.get_all_member_junctions_with_names(add_self=False).items():
            if not reverse and _has_driver(junction, allow_non_auto_inputs):
                return True
        return False



    def __getitem__(self, key: Any) -> Any:
        # A single element of an Array whose type is already known is the element's own junction, the same one
        # simulation returns (and element_<idx> names). So its members can be reached (arr[1].valid) and assigned
        # (arr[1].ready <<= x), which the slicer below can't do. Ranges, variable indices and junctions without a
        # type yet still go through the slicer.
        if Context.current() != Context.simulation and isinstance(key, int) and self.is_specialized():
            from .composite import _ArrayType
            net_type = self.get_net_type()
            if issubclass(net_type, _ArrayType):
                return net_type.get_slice(key, self)
        return super().__getitem__(key)

    def __setitem__(self, key: Any, value: Any) -> None:
        # 'arr[1] <<= x' ends in 'arr[1] = <what <<= returned>>', which for an element junction (see __getitem__) is
        # the element itself: the assignment has happened already.
        if isinstance(key, int) and self.is_specialized():
            from .composite import _ArrayType
            net_type = self.get_net_type()
            if issubclass(net_type, _ArrayType) and value is net_type.get_slice(key, self):
                return
        super().__setitem__(key, value)

    def get_net_type(self) -> Optional[NetType]:
        return self._net_type
    def is_specialized(self) -> bool:
        if "_net_type" not in self.__dict__:
            return False
        return self._net_type is not None
    def _is_type_unknown(self) -> bool:
        return not self.is_specialized()

    def connect_composite_members(self):
        # If called on an untyped port or on an edge with not yet resolved type incompatibilities, bail out
        if not self.is_specialized():
            return
        if not self.has_source(allow_partials=False):
            return
        source = self.get_source()
        assert source is not None
        scope = self.source_scope
        if self.is_composite():
            if not source.is_specialized():
                return
                assert False
                # It's possible that the source doesn't quite yet have a type (for example the result of a Select on a Struct).
                # In that case, we back-propagate the sinks' type to the source.
                sinks = source.get_all_sinks()
                for sink in sinks:
                    if sink.is_specialized() and self.get_net_type() != sink.get_net_type():
                        raise SyntaxErrorException(f"A sink of junction {source} ({sink}) is of the wrong type. All sinks should have type {source.get_net_type()}.")
                source.set_net_type(self.get_net_type())
            if self.get_net_type() is not source.get_net_type():
                return

            for member_name, (member_junction, reversed) in self.get_member_junctions().items():
                if reversed:
                    # We can get here several times for the same source, but a different sink can't drive the reversed members again
                    source_member = source.get_member_junctions()[member_name][0]
                    if source_member.get_source() is not member_junction:
                        source_member._check_unbound(f"Can't connect {source} to {self}, which would drive its reversed member '{member_name}': ")
                    source_member.set_source(member_junction, scope=scope)
                else:
                    member_junction.set_source(source.get_member_junctions()[member_name][0], scope=scope)

            """
            # We have to take care of registering the members as hard or soft-symbols in all the scopes of ourselves
            # There can be two scopes (we don't deal with XNets yet): the parent module and it's parent
            from .sym_table import SymbolTable, ScopeTable
            from typing import List
            symbol_table: SymbolTable = self.get_parent_module()._impl.netlist.symbol_table
            parent_parent = self.get_parent_module()._impl.parent
            scopes: List[ScopeTable] = []
            scopes.append(symbol_table[self._parent_module])
            if parent_parent is not None:
                scopes.append(symbol_table[parent_parent])
            for member_name, (member_junction, reversed) in self.get_member_junctions().items():
                for scope in scopes:
                    for name in scope.get_hard_names(self):
                        m_name = f"{name}{MEMBER_DELIMITER}{member_name}"
                        print(f"*********** REGISTERING HARD SYMBOL {m_name} for {name}")
                        scope.add_hard_symbol(member_junction, m_name)
                    for name in scope.get_soft_names(self):
                        m_name = f"{name}{MEMBER_DELIMITER}{member_name}"
                        print(f"*********** REGISTERING HARD SYMBOL {m_name} for {name}")
                        scope.add_soft_symbol(member_junction, m_name)

            """
    def _del_source(self) -> None:
        """
        Removes all potentially existing binding between this port and its (partial) source(s)
        """
        seen_sources = set() # This is not strictly needed, but I put it in for verification
        for key, source_edge in self._partial_sources:
            source = source_edge.far_end
            if self.is_composite() and source is not None:
                for member_name, (member_junction, reversed) in self.get_member_junctions().items():
                    if reversed:
                        # It's possible that the source doesn't have a type, in which case this will fail. That's fine
                        try:
                            source.get_member_junctions()[member_name][0]._del_source()
                        except KeyError:
                            pass
                    else:
                        member_junction._del_source()
            # For some reason partial sources don't register as sinks on the other end????
            if source not in seen_sources:
                del source._sinks[self]
            seen_sources.add(source)
        self._partial_sources.clear()

    def get_sinks(self) -> Sequence['Junction']:
        return tuple(self._sinks.keys())

    def has_sinks(self) -> bool:
        return len(self._sinks) != 0

    def get_sink_scopes(self) -> Sequence['Module']:
        return tuple(self._sinks.values())

    def get_scope_for_sink(self, sink: 'Junction') -> Optional['Module']:
        return self._sinks.get(sink, None)

    def get_local_sinks(self, add_last: bool = False) -> Set[Tuple['Junction', 'Junction']]:
        """
        Returns all the junctions that this one drives in the
        first element in the tuple. The second element will
        contain the first/last junction on the path between self and
        the sink.

        For a wire or an input, this gives back all the sinks
        within the same scope or inputs within immediate sub-modules
        For an output, this gives back all the sinks in the
        parent scope or inputs of sub-modules of parent.

        Of course this might be incomplete if the netlist
        is still under construction.

        NOTE: first_in_chain can be the same as sink for the first hop.
              In other words:
              - It is always guaranteed to be possible to insert an
                adaptor self and first_in_chain if 'add_last' is False
              - It is always guaranteed to be possible to insert an
                adaptor between sink and last_in_chain if 'add_last' is True
        """
        if is_output_port(self):
            scope = self.get_parent_module()._impl.parent
        else:
            scope = self.get_parent_module()
        if scope is None: return set()

        ret_val = OrderedSet()
        def _get_sinks(for_junction: 'Junction', first_or_last_in_path: Optional['Junction']) -> None:
            for my_sink, my_scope in for_junction._sinks.items():
                if my_scope is scope or (my_scope is not None and my_scope._impl.parent is scope):
                    if add_last:
                        ret_val.add((my_sink, for_junction))
                    else:
                        if first_or_last_in_path is None:
                            ret_val.add((my_sink, my_sink))
                        else:
                            ret_val.add((my_sink, first_or_last_in_path))
                    if first_or_last_in_path is None:
                        _get_sinks(my_sink, my_sink)
                    else:
                        _get_sinks(my_sink, first_or_last_in_path)

        _get_sinks(self, None)
        return ret_val


    def get_all_sinks(self) -> Set['Junction']:
        """
        Returns the transitive closure of the sink-chain,
        that is all junctions that sink from this port.

        Of course this might be incomplete if the netlist
        is still under construction.
        """
        ret_val = OrderedSet()
        for sink in self.get_sinks():
            ret_val.add(sink)
            ret_val |= sink.get_all_sinks()
        return ret_val

    def _get_source_edge(self):
        found_edge = None
        for key, source_edge in self._partial_sources:
            if key is not None:
                continue
            assert found_edge is None
            found_edge = source_edge
        return found_edge

    def has_source(self, allow_partials: bool = True) -> bool:
        """
        Returns True if Port has a source, False otherwise.

        set allow_partials to False, to only count full sources.
        """
        if allow_partials:
            return len(self._partial_sources) > 0
        else:
            for key, source_edge in self._partial_sources:
                if key is None:
                    return True
            return False

    def get_source(self) -> 'JunctionBase':
        # TODO: in fact this should die: we don't have a concept of a unique source anymore.
        source_edge = self._get_source_edge()
        if source_edge is None: return None
        return source_edge.far_end
    @property
    def source_scope(self):
        # TODO: in fact this should die: we don't have a concept of a unique source anymore.
        source_edge = self._get_source_edge()
        if source_edge is None: return None
        return source_edge.scope

    def set_source(self, source: Any, scope: 'Module') -> None:
        """
        Converts 'source' into a Junction (if not one already) and binds it to 'self' as a source.

        Args:
            source (Any):
                Source junction or constant. Even 'None' is considered a source: it get's converted into
                a ConstantModule that that supplies 'None' as it's value and eventually generates an X-assignment.
            scope (Module):
                The encompassing module where the binding should take place

        Raises:
            SyntaxErrorException: Raised if 'source' cannot be converted into a Junction
        """
        passed_in_source = source
        source = convert_to_junction(source, type_hint=None)
        if source is None:
            # We couldn't create a port out of the value:
            raise SyntaxErrorException(f"couldn't convert '{passed_in_source}' to Junction.")
        assert isinstance(source, Junction)

        self._del_source()
        self._partial_sources.append((None, Junction.NetEdge(source, scope)))
        assert self not in source._sinks.keys()
        source._sinks[self] = scope
        self.connect_composite_members()

        # TODO: deal with this through inheritance instead of type-check!
        if is_output_port(source):
            parent_module = source.get_parent_module()
            if parent_module is not None:
                parent_parent_module = parent_module._impl.parent
                if parent_parent_module is not None:
                    # It is OK to call this multiple times for the same sub_module. After the first one, it's a no-op.
                    parent_parent_module._impl.order_sub_module(parent_module)

    def replace_source(self, old_source: Any, new_source: Any, scope: 'Module') -> None:
        """
        Replace all references of old_source to new_source within our sources (partial or otherwise)
        """
        # TODO: is there a faster way than iterating all sources? Seems it scales poorly, but maybe it doesn't matter.
        for key, source_edge in self._partial_sources:
            if source_edge.far_end is old_source:
                source_edge.far_end = new_source
                source_edge.scope = scope
                del old_source._sinks[self]
                new_source._sinks[self] = scope

    def set_partial_source(self, key_chain: Sequence[Tuple[Any, KeyKind]], source: Any, scope: 'Module') -> None:
        passed_in_source = source
        if source is not None:
            source = convert_to_junction(source, type_hint=None)
            if source is None:
                # We couldn't create a port out of the value:
                raise SyntaxErrorException(f"couldn't convert '{passed_in_source}' to Junction.")
            assert isinstance(source, Junction)

        self._partial_sources.append(
            (key_chain, Junction.NetEdge(source, scope))
        )
        # It's possible that a source supplies multiple parts of a sink. For instance: a[3] <<= b ... a[0] <<= b
        if self not in source._sinks.keys():
            source._sinks[self] = scope

        # TODO: deal with this through inheritance instead of type-check!
        if is_output_port(source):
            parent_module = source.get_parent_module()
            if parent_module is not None:
                parent_parent_module = parent_module._impl.parent
                if parent_parent_module is not None:
                    # It is OK to call this multiple times for the same sub_module. After the first one, it's a no-op.
                    parent_parent_module._impl.order_sub_module(parent_module)

    def generate_interface(self, back_end: 'BackEnd', port_name: str, rtl_attributes: Dict[str, Dict[str, Union[str, int]]] = {}) -> Sequence[str]:
        """
        Returns the declaration of the port, or one for each member of a composite. 'rtl_attributes' contains the attributes by port name.
        """
        assert back_end.language == "SystemVerilog"
        if not self.is_composite():
            attributes = back_end.generate_attributes(rtl_attributes.get(port_name, {}))
            return [f"{attributes}{self.get_net_type().generate_net_type_ref(self, back_end)} {port_name}"]
        else:
            ret_val = []
            for member_name, (member_junction, _) in self._member_junctions.items():
                ret_val += member_junction.generate_interface(back_end, f"{port_name}{MEMBER_DELIMITER}{member_name}", rtl_attributes)
            return ret_val

    def __iter__(self) -> Any:
        if not self.is_specialized():
            raise SyntaxErrorException(_get_unknown_type_message("iterate through the elements"))
        return self.get_net_type().get_iterator(self)

    def __len__(self) -> int:
        if not self.is_specialized():
            raise SyntaxErrorException(_get_unknown_type_message("get the length"))
        net_type = self.get_net_type()
        if not hasattr(net_type, "get_length"):
            raise SyntaxErrorException(f"Net {self} of type {net_type} doesn't support 'len'")
        return net_type.get_length()

    @property
    def junction_kind(self) -> str:
        raise NotImplementedError

    @classmethod
    def generate_junction_ref(cls, back_end: 'BackEnd') -> str:
        raise NotImplementedError

    @classmethod
    def is_instantiable(cls) -> bool:
        raise NotImplementedError

    @property
    def sim_value(self) -> Any:
        #if not hasattr(self, "_xnet") or self._xnet is None:
        #    return None
        #assert not self.is_composite(), "Simulator should never ask for the value of compound types"
        #return self._xnet.sim_state.value
        if self._member_junctions: # Same as is_composite, but this is called a lot
            sim_value = CompositeSimValue()
            for member_name, (member_junction, reversed) in self.get_member_junctions().items():
                setattr(sim_value, member_name, member_junction.sim_value)
            return sim_value
        return self._xnet.sim_state.value

    @property
    def previous_sim_value(self) -> Any:
        #if not hasattr(self, "_xnet") or self._xnet is None:
        #    return None
        assert not self.is_composite(), "Simulator should never ask for the value of compound types"
        return self._xnet.sim_state.previous_value

    @property
    def last_changed(self) -> Optional[int]:
        assert not self.is_composite(), "Simulator should never ask for the value of compound types"
        return self._xnet.sim_state.get_last_changed()

    def get_sim_edge(self) -> EdgeType:
        #if not hasattr(self, "_xnet") or self._xnet is None:
        #    return None
        assert not self.is_composite(), "Simulator should never ask for the value of compound types"
        if not self._xnet.sim_state.is_edge():
            return EdgeType.NoEdge
        return self._xnet.sim_state.get_last_edge()

    @property
    def vcd_type(self) -> str:
        """
        Returns the associated VCD type (one of VAR_TYPES inside vcd.writer.py)
        Must be overwritten for all sub-classes
        """
        assert not self.is_composite(), "Simulator should never ask for the vcd type of compound types"
        return self.get_net_type().vcd_type
    def get_num_bits(self) -> int:
        if not self.is_specialized():
            raise SyntaxErrorException(_get_unknown_type_message("get the number of bits"))
        return self.get_net_type().get_num_bits()
    def get_diagnostic_name(self, add_location: bool = True) -> str:
        """
        Returns a name that's best suited for diagnostic messages
        """
        if self.get_parent_module() is None:
            return "<floating>"
        from .utils import FQN_DELIMITER
        parent_module = self.get_parent_module()
        module_name = parent_module._impl.get_diagnostic_name(add_location = False, add_type = False, add_hierarchy = True)
        scope_table = parent_module._impl.netlist.symbol_table[parent_module]
        names = scope_table.get_names(self)
        if len(names) == 0:
            name = "<unknown>"
        else:
            name = first(names)
        name = module_name + FQN_DELIMITER + name
        if add_location:
            name += parent_module._impl.get_diagnostic_location(" at ")
        return name

    def get_names_in_module(self, module: "Module") -> Optional[Sequence[str]]:
        scope_table = module._impl.netlist.symbol_table[module]
        names = scope_table.get_names(self)
        if len(names) == 0:
            return None
        return names

    def ilshift__sim(self, other: Any) -> 'Junction':
        if self.is_composite():
            if other is None:
                for self_member in self.get_leaf_member_junctions():
                    self_member._set_sim_val(None)
            elif is_junction_base(other):
                # If something is connected to an otherwise unconnected port, we should support that.
                if not other.has_source():
                    for self_member in self.get_leaf_member_junctions():
                        self_member._set_sim_val(None)
                else:
                    if self.get_net_type() is not other.get_net_type():
                        from .constant import NoneNetType
                        if other.get_net_type() is NoneNetType:
                            for self_member in self.get_leaf_member_junctions():
                                self_member._set_sim_val(None)
                            return self
                        raise SimulationException(f"Assignment to compound types during simulation is only supported between identical net types", self)
                    for self_member, other_member in zip(self.get_leaf_member_junctions(), other.get_leaf_member_junctions()):
                        self_member._set_sim_val(other_member)
            elif isinstance(other, Mapping):
                members = self.get_member_junctions()
                for name in other.keys():
                    if name not in members:
                        raise SimulationException(f"Attempt to assign to nonexistent member {name}", self)
                # Reversed members are normally driven from the other side, so these are optional
                missing_names = tuple(name for name, (_, reversed) in members.items() if name not in other and not reversed)
                if len(missing_names) > 0:
                    raise SimulationException(f"There's no value for member{'s' if len(missing_names) > 1 else ''} {', '.join(missing_names)} in the assignment", self)
                for name, value in other.items():
                    member, _ = members[name]
                    member <<= value
            elif is_iterable(other):
                members = self.get_member_junctions()
                if len(other) != len(members):
                    raise SimulationException(f"Assignment to composite type should contain {len(members)} elements. It has {len(other)} elements", self)
                for (member, _), value in zip(members.values(), other):
                    member <<= value
            else:
                raise SimulationException(f"Unsupported assignment to composite type simulation", self)
        else:
            self._set_sim_val(other)
        return self

    def _set_sim_val(self, value: Any, when: Optional[int] = None) -> None:
        assert not self.is_composite(), "Simulator should never set the value of compound types"
        xnet = self._xnet
        sim_state = xnet.sim_state
        if value is None or type(value) is int or isinstance(value, NetValue):
            new_sim_value = value
            needs_adapt = True
        else:
            # Not using is_junction_base to speed up simulation. It also catches PortSlices not just Ports
            try:
                new_sim_value = value.sim_value
                needs_adapt = False
            except AttributeError:
                new_sim_value = value
                needs_adapt = True
        if sim_state.has_int_values and type(new_sim_value) is not int and isinstance(new_sim_value, NetValue) and new_sim_value.precision == 0:
            # The value of an enum, for example
            new_sim_value = new_sim_value.value

        xnet_source = xnet.get_source()
        if xnet_source is self and when is None:
            # Most of the time, gates compute the value that their output already has. The simulator ignores these assignments, so
            # save the time to get there. If there's already a change scheduled for this net, we still need to overwrite that.
            current_value = sim_state.value
            is_same = new_sim_value is current_value or (
                new_sim_value == current_value if type(new_sim_value) is int and type(current_value) is int else
                isinstance(new_sim_value, NetValue) and isinstance(current_value, NetValue) and not current_value.is_different(new_sim_value)
            )
            if is_same and xnet not in sim_state.sim_context.simulator.current_event.value_changes:
                return
        if needs_adapt and not (
            sim_state.has_int_values and (new_sim_value is None or (type(new_sim_value) is int and sim_state.min_val <= new_sim_value <= sim_state.max_val))
        ):
            # This also reports the values that don't fit
            new_sim_value = adapt(value, self.get_net_type(), implicit=False, force=False, allow_memberwise_adapt=False)

        if xnet_source is self:
            self._xnet.sim_state.sim_context.schedule_value_change(self._xnet, new_sim_value, when)
            return
        if xnet_source is not None:
            is_transition = self._xnet.is_transition(self)
            is_sink = self._xnet.is_sink(self)
            assert is_transition or is_sink
            raise SimulationException(f"Can't assign to net that has a driver during simulation. This net is a {'transition, which means it both has a driver and sink(s)' if is_transition else 'sink, which means it does not drive anything'}", self)
        else:
            # XNet source is None. This is only allowed if the XNet has a single (output) node on it. So test for that and assign the sim_value if that's the case
            assert xnet_source is None
            if self._xnet.num_junctions(include_source=False) > 1:
                raise SimulationException(f"Can't assigne to XNet that has no driver during simulation. This net is a {'transition, which means it both has a driver and sink(s)' if is_transition else 'sink, which means it does not drive anything'}", self)
            self._xnet.sim_state.sim_context.schedule_value_change(self._xnet, new_sim_value, when)




    ############################################
    # Compound type support
    ############################################
    @classmethod
    def get_member_junction_kind(cls, is_reversed: bool) -> Type:
        raise NotImplementedError

    class MemberJunctionProperty(property):
        def __init__(self, name):
            def fget(obj):
                return obj._member_junctions[name][0]
            def fset(obj, value):
                if obj._member_junctions[name][0] is not value:
                    raise SyntaxErrorException("Can't assign to member junction: use the '<<=' operator")
                #obj._member_junctions[name][0] <<= value
            super().__init__(fget=fget, fset=fset)

    def create_member_junction(self, name: str, net_type: 'NetType', reversed: bool) -> None:
        assert self.is_specialized(), "Can only add members to a specialized port. In fact, create_member_junction should only be called from the junctions type."
        junction_type = self.get_member_junction_kind(reversed)
        member = junction_type(net_type, self.get_parent_module())

        # It's possible that we don't have a parent module if this is a class-level composite port:
        #
        #    class MyModule(Module):
        #        MyInput = Input(MyComposite)
        #    ...
        if self._parent_module is not None:
            scope_table = self._parent_module._impl.netlist.symbol_table[self._parent_module]
            # If the member is a composite as well, it already has its own members, but they couldn't get names as 'member' didn't have any.
            def add_names(add_symbol: Callable, junction: 'Junction', junction_name: str) -> None:
                add_symbol(junction, junction_name)
                for member_name, (member_junction, _) in junction.get_member_junctions().items():
                    add_names(add_symbol, member_junction, f"{junction_name}{MEMBER_DELIMITER}{member_name}")

            for parent_name in scope_table.get_hard_names(self):
                add_names(scope_table.add_hard_symbol, member, f"{parent_name}{MEMBER_DELIMITER}{name}")
            for parent_name in scope_table.get_soft_names(self):
                add_names(scope_table.add_soft_symbol, member, f"{parent_name}{MEMBER_DELIMITER}{name}")
        member._parent_junction = self
        self._member_junctions[name] = [member, reversed]
        setattr(self.__class__, name, Junction.MemberJunctionProperty(name))

    def is_composite(self) -> bool:
        return len(self._member_junctions) > 0

    def is_member(self) -> bool:
        return self._parent_junction is not None

    def get_member_junctions(self) -> Dict[str, Tuple['Junction', bool]]:
        return self._member_junctions

    def get_all_member_junctions(self, add_self: bool, reversed: Optional[bool] = None) -> Sequence['Junction']:
        """
        Returns all member junctions, whether directly or indirectly within this port

        If 'reversed' is specified and False, only non-reversed members are returned. If specified True only reversed members are returned.
        Recursive calls deal with 'reversed' reversal as needed
        """
        ret_val = JunctionList()
        for member, member_reversed in self._member_junctions.values():
            sub_reversed = None if reversed is None else reversed ^ member_reversed
            ret_val += member.get_all_member_junctions(reversed is None or member_reversed == reversed, sub_reversed)
        if add_self:
            ret_val.append(self)
        return ret_val

    def get_leaf_member_junctions(self, reversed: Optional[bool] = None) -> Sequence['Junction']:
        """
        Returns the non-composite member junctions, whether directly or indirectly within this port: the ones that carry signals.

        The order and the meaning of 'reversed' is the same as for 'get_all_member_junctions'.
        """
        ret_val = JunctionList()
        for member, member_reversed in self._member_junctions.values():
            sub_reversed = None if reversed is None else reversed ^ member_reversed
            if member.is_composite():
                ret_val += member.get_leaf_member_junctions(sub_reversed)
            elif not sub_reversed:
                ret_val.append(member)
        return ret_val

    def get_all_member_junctions_with_names(self, add_self: bool) -> Dict[Tuple[str], Tuple['Junction', bool]]:
        """
        Returns all member junctions, whether directly or indirectly within this port
        """
        def _get_all_member_junctions_with_names(junction: 'Junction', add_self: bool, base_names: Tuple[str] = (), outer_reverse: bool = False) -> Dict[Tuple[str], 'Junction']:
            ret_val = OrderedDict()
            if junction.is_composite():
                for name, (member, reverse) in junction.get_member_junctions().items():
                    ret_val.update(_get_all_member_junctions_with_names(member, True, base_names + (name,), outer_reverse ^ reverse))
            elif add_self:
                ret_val[base_names] = (junction, outer_reverse)
            return ret_val
        return _get_all_member_junctions_with_names(self, not self.is_composite())

    def get_lhs_name(self, back_end: 'BackEnd', target_namespace: 'Module', allow_implicit: bool=True) -> Optional[str]:
        return self.get_net_type().get_lhs_name(self, back_end, target_namespace, allow_implicit)

    def get_rhs_expression(self, back_end: 'BackEnd', target_namespace: 'Module', default_type: Optional[NetType] = None, outer_precedence: Optional[int] = None, allow_expression: bool = True) -> Tuple[str, int]:
        if not self.is_specialized():
            assert default_type is not None
            return default_type.get_unconnected_value(back_end), 0
        else:
            return self.get_net_type().get_rhs_expression(self, back_end, target_namespace, outer_precedence, allow_expression)


class Port(Junction):
    def validate_init_args(self, kwargs: Dict[str, Any]):
        for param_name in kwargs.keys():
            if param_name not in ("default_value", ):
                raise SyntaxErrorException(f"Invalid port argument: {param_name}")

    def __init__(self, net_type: Optional[NetType] = None, parent_module: 'Module' = None, *, keyword_only: bool = False, can_be_deleted: bool = False, **kwargs):
        super().__init__(net_type, parent_module, keyword_only=keyword_only)
        self.validate_init_args(kwargs)
        self._auto = False # Set to true for auto-ports
        self._can_be_deleted = can_be_deleted
        self._keep_on_interface = False
        self._has_default_value = "default_value" in kwargs
        if self._has_default_value:
            self._default_value = kwargs["default_value"]


    def can_be_deleted(self) -> bool:
        """
        Returns True if the port (or the one that it's a member of) is left out of the interface if it has no driver
        """
        if self._parent_junction is not None:
            return is_input_port(self._parent_junction) and self._parent_junction.can_be_deleted()
        return self._can_be_deleted

    def is_deleted(self) -> bool:
        """
        Returns True if the port (an optional auto-port with no driver) got deleted from the interface
        """
        return self._can_be_deleted and not self._keep_on_interface and not self.has_driver()

    def keep_on_interface(self) -> None:
        """
        Prevents the port from getting deleted, even if it has no driver
        """
        self._keep_on_interface = True

    def is_optional(self) -> bool:
        """
        Returns True if port is optional, that is, it has a default value to use, if not connected.
        """
        return self._has_default_value and not self.get_parent_module()._impl.is_top_level()

    def assign_default_value(self, scope: object) -> None:
        assert self.is_optional()
        assert not self.has_driver()
        self.set_source(self._default_value, scope)

    def get_default_name(self, scope: object) -> str:
        if scope is not self.get_parent_module()._impl.parent:
            raise SyntaxErrorException(f"Can't generate default name for port except for its parent scope. Did you end up referencing a port in a different scope?")
        return f"{self.get_parent_module()._impl.get_name()}{MEMBER_DELIMITER}{first(self.get_interface_names())}"

    def add_interface_name(self, name: str) -> None:
        assert self._parent_module is not None
        scope_table = self._parent_module._impl.netlist.symbol_table[self._parent_module]
        scope_table.add_hard_symbol(self, name)
        for member_name, (member_junction, _) in self.get_member_junctions().items():
            member_junction.add_interface_name(f"{name}{MEMBER_DELIMITER}{member_name}")

    def get_interface_names(self) -> str:
        assert self._parent_module is not None
        scope_table = self._parent_module._impl.netlist.symbol_table[self._parent_module]
        return scope_table.get_hard_names(self)

    def del_interface_name(self, name: str) -> None:
        assert self._parent_module is not None
        self._parent_module._impl.netlist.symbol_table[self._parent_module].del_hard_symbol(self, name)
        for member_name, (member_junction, _) in self.get_member_junctions().items():
            member_junction.del_interface_name(f"{name}{MEMBER_DELIMITER}{member_name}")

    def generate_default_definition(self, back_end: 'BackEnd', port_name: str) -> Sequence[str]:
        assert back_end.language == "SystemVerilog"
        assert not self.is_composite(), "FIXME: default values for composite ports are not supported at the moment"
        if not self.is_composite():
            return [f"{self.get_net_type().generate_type_ref(back_end)} {port_name};\n"]
        else:
            ret_val = []
            for member_name, (member_junction, _) in self._member_junctions.items():
                ret_val += member_junction.generate_default_definition(back_end, f"{port_name}{MEMBER_DELIMITER}{member_name}")
            return ret_val

    def generate_default_assignment(self, back_end: 'BackEnd', port_name: str) -> Sequence[str]:
        assert back_end.language == "SystemVerilog"
        assert not self.is_composite(), "FIXME: default values for composite ports are not supported at the moment"
        return [f"assign {port_name} = {self._default_value};\n"]






class InputPort(Port):
    def __init__(self, net_type: Optional[NetType] = None, parent_module: 'Module' = None, *, keyword_only: bool = False, **kwargs):
        super().__init__(net_type, parent_module, keyword_only=keyword_only, **kwargs)

    @classmethod
    def generate_junction_ref(cls, back_end: 'BackEnd') -> str:
        assert back_end.language == "SystemVerilog"
        return "input"
    @classmethod
    def get_member_junction_kind(cls, is_reversed: bool) -> Type:
        if is_reversed:
            return Output
        else:
            return Input
    @classmethod
    def is_instantiable(cls) -> bool:
        return True
    junction_kind: str = "input"

    def set_source(self, source: Any, scope: 'Module') -> None:
        """
        We don't allow assignment from 'inside'
        """
        if self.get_parent_module() is scope:
            raise SyntaxErrorException(f"Can't assign to input port {self} from within its module")
        super().set_source(source, scope)



class OutputPort(Port):
    def __init__(self, net_type: Optional[NetType] = None, parent_module: 'Module' = None, *, keyword_only: bool = False):
        super().__init__(net_type, parent_module, keyword_only=keyword_only)
        self.rhs_expression: Optional[Tuple[str, int]] = None # Filled-in by the parent_module during the 'generation' phase to contain the expression for the right-hand-side value, if inline expressions are supported for this port.

    @classmethod
    def generate_junction_ref(cls, back_end: 'BackEnd') -> str:
        assert back_end.language == "SystemVerilog"
        return "output"
    @classmethod
    def get_member_junction_kind(cls, is_reversed: bool) -> Type:
        if is_reversed:
            return Input
        else:
            return Output
    @classmethod
    def is_instantiable(cls) -> bool:
        return True
    junction_kind: str = "output"

    def has_driver(self, allow_non_auto_inputs: bool = False) -> bool:
        return True

    def is_deleted(self) -> bool:
        """
        Returns True if the port (an optional auto-port with no driver) got deleted from the interface
        """
        return False

    def set_source(self, source: Any, scope: 'Module') -> None:
        """
        We don't allow assignment from 'outside'
        """
        if self.get_parent_module() is not scope:
            raise SyntaxErrorException(f"Can't assign to output port {self} from outside its module")
        super().set_source(source, scope)

    '''
    class OutputSliceGetter(object):
        def __ilshift__(self, other: Any) -> 'Junction':
            return other


    def __getitem__(self, key: Any) -> Any:
        # Since we don't allow reading of outputs, we will have to return a special value that only supports the "<<=" notation
        return Output.OutputSliceGetter()
    '''

# Wires are special ports that only exist within a Module and aren't part of the interface.
# These special ports can be created within the body of a Module and can be checked/assigned within simulate.
class WireJunction(Junction):

    def __init__(self, net_type: Optional[NetType] = None, parent_module: 'Module' = None):
        #if net_type is None:
        #    print(f"Wire with NetType None is being created at {hex(id(self))}")
        from .netlist import Netlist
        if parent_module is None:
            parent_module = Netlist.get_current_scope()
        super().__init__(net_type, parent_module)
        if parent_module is not None:
            parent_module._impl.register_wire(self)
        self.rhs_expression: Optional[Tuple[str, int]] = None # Filled-in by the parent_module during the 'generation' phase to contain the expression for the right-hand-side value, if inline expressions are supported for this port.

    def get_default_name(self, scope: object) -> str:
        return "unnamed_wire"

    @classmethod
    def is_instantiable(cls) -> bool:
        return True

    def has_driver(self, allow_non_auto_inputs: bool = False) -> bool:
        return True

    @classmethod
    def get_member_junction_kind(cls, is_reversed: bool) -> Type:
        return Wire

    junction_kind: str = "wire"

class ScopedPort(JunctionBase):
    """
    A Port wrapper that can be used as an alias for a port within a 'with' clause:

    with master_clk as clk:
        something <<= Reg(another_thing)

    Here, master_clk becomes a ScopedPort instance for the duration of the with block.
    Since Python doesn't really get rid of locals introduces in 'with' blocks, master_clk
    as a name still exists within 'locals' after __exit__ is called. What ScopedPort does
    is it disallows automatic binding after __exit__ is executed. This way, while the name
    technically still exists, and can be used explicitly, it won't automatically bind to
    ports anymore.
    """
    attributes = ("_real_junction")
    def __init__(self, real_junction: JunctionBase):
        self._real_junction = real_junction
    def _update_real_port(self, real_junction: Optional[JunctionBase]):
        self._real_junction = real_junction
    def __setattr__(self, name, value):
        if name in ScopedPort.attributes:
            super().__setattr__(name, value)
        else:
            if self._real_junction is None:
                raise AttributeError(f"Can't set '{name}': the 'with' block of this net has ended", name=name, obj=self)
            self.get_underlying_junction().__setattr__(name, value)
    def __getattr__(self, name: str) -> Any:
        if self._real_junction is None:
            raise AttributeError(f"Can't access '{name}': the 'with' block of this net has ended", name=name, obj=self)
        return getattr(self.get_underlying_junction(), name)
    def get_underlying_scoped_port(self) -> 'ScopedPort':
        """
        Recurses through the scoped port hierarchy and returns the bottom-most scoped port
        """
        try:
            return self._real_junction.get_underlying_scoped_port()
        except AttributeError:
            return self
    def get_underlying_junction(self) -> Optional['Junction']:
        if self._real_junction is None:
            return None
        return self._real_junction.get_underlying_junction()
    def allow_auto_bind(self) -> bool:
        """
        Determines if auto-port binding to this port is allowed.
        After __exit__, it's only allowed if the name had another junction before the scope
        """
        return self.get_underlying_junction() is not None
    def allow_bind(self) -> bool:
        """
        Determines if port binding to this port is allowed.
        Defaults to True, but for scoped ports, get set to
        False to disallow shananingans, like this:
            with my_port as x:
                x <<= 3
        """
        return False

def _create_scoped_operator(name: str) -> Callable:
    """
    Returns an operator for ScopedPort. It has its own class, so it doesn't inherit the operators of the type of its net.
    """
    default_operator = getattr(JunctionBase, name)
    reflected_name = _get_reflected_name(name)
    def scoped_operator(self, *args) -> Any:
        if _has_type_operator(self, name):
            return getattr(self.get_underlying_junction(), name)(*args)
        # Python only continues with the operator of the other operand if that has a different class, but both can be a ScopedPort
        if len(args) == 1 and isinstance(args[0], ScopedPort) and _has_type_operator(args[0], reflected_name):
            return getattr(args[0].get_underlying_junction(), reflected_name)(self)
        return default_operator(self, *args)
    return scoped_operator

for _name in _REPLACEABLE_OPERATORS:
    setattr(ScopedPort, _name, _create_scoped_operator(_name))
del _name

class JunctionRef(object):
    """
    A small class that can store references to ports while circumventing the __setattr__ logic in the storer that might attempt to bind ports upon assignment
    """
    def __init__(self, junction: Junction):
        self.junction = junction
    def get_underlying_junction(self) -> Optional['Junction']:
        return self.junction.get_underlying_junction()

def junction_ref(junction: Optional[Junction]) -> Optional[JunctionRef]:
    if junction is None:
        return None
    return JunctionRef(junction)




_JunctionInstances = {}

def _not_equal(self, other: Any) -> Any:
    """
    The '!=' of the net types that define '==', but not '!='. As for any Python class, it's the opposite.
    """
    is_equal = self.__eq__(other)
    if is_equal is None or is_equal is NotImplemented:
        return is_equal
    return ~is_equal if is_junction_base(is_equal) and Context.current() == Context.elaboration else int(not is_equal)

def create_junction_type(junction_type: 'JunctionBase', net_type: Optional[NetTypeMeta] = None) -> 'type':
    try:
        return _JunctionInstances[(junction_type, net_type)]
    except KeyError:
        pass
    if net_type is not None:
        check_net_type(net_type)
    if net_type is None:
        bases = (junction_type, )
        type_name = f"None.{junction_type.__name__}"
    else:
        bases = (junction_type, net_type)
        type_name = f"{net_type.__name__}.{junction_type.__name__}"

    # Junctions come first in the inheritance order, but the operators that a net type defines are more specific than theirs.
    # NOTE: 'getattr' would find the operators of the metaclass as well, such as the '|' in 'int | str'.
    type_operators = {}
    for cls in inspect.getmro(net_type) if net_type is not None else ():
        if cls is not object:
            for name in _REPLACEABLE_OPERATORS:
                if name in vars(cls):
                    type_operators.setdefault(name, vars(cls)[name])
    if "__eq__" in type_operators:
        type_operators.setdefault("__ne__", _not_equal)
    type_dict = {}
    if len(type_operators) > 0:
        type_dict.update(type_operators)
        type_dict["_type_operators"] = frozenset(type_operators)
        # Python removes this from classes with an '__eq__'
        type_dict["__hash__"] = junction_type.__hash__
    typed_junction_type = type(type_name, bases, type_dict)

    _JunctionInstances[(junction_type, net_type)] = typed_junction_type
    return typed_junction_type

def create_junction(junction_type: 'JunctionBase', net_type: Optional[NetTypeMeta] = None, *args, **kwargs) -> 'Junction':
    typed_junction_type = create_junction_type(junction_type, net_type)
    ret_val = typed_junction_type(net_type, *args, **kwargs)
    return ret_val

def Input(net_type: Optional[NetTypeMeta] = None, *args, **kwargs) -> InputPort:
    return create_junction(InputPort, net_type, *args, **kwargs)

def Output(net_type: Optional[NetTypeMeta] = None, *args, **kwargs) -> OutputPort:
    return create_junction(OutputPort, net_type, *args, **kwargs)

def Wire(net_type: Optional[NetTypeMeta] = None, *args, **kwargs) -> WireJunction:
    return create_junction(WireJunction, net_type, *args, **kwargs)

def is_port(thing: Any) -> bool:
    return isinstance(thing, Port)

def is_junction_base(thing: Any) -> bool:
    #return hasattr(thing, "junction_kind")
    return isinstance(thing, JunctionBase)

