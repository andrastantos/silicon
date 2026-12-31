from typing import Tuple, Union, Any, Dict, Set, Optional, Generator, Sequence

from .net_type import NetType, KeyKind, NetTypeFactory, NetTypeMeta, suppress_init
from .netlist import Netlist
from .back_end import BackEnd
from .exceptions import SimulationException, SyntaxErrorException
from .module import Module, GenericModule, InlineExpression, InlineBlock, InlineStatement, InlineComposite
from .port import Input, Output, Junction
from .utils import TSimEvent, adapt, Context, first, is_net_type, check_net_type, get_sim_bits
from collections import OrderedDict
from enum import EnumMeta
from .number import Unsigned, Number, has_exact_width, is_number
from .port import Wire
from .exceptions import AdaptTypeError

import types

# TODO: interface nesting in SystemVerilog is not supported. What to do about that? Maybe it's better if interfaces are modelled as individual wires???

class GenericMember(object):
    """
    A member with a type that is only determined by what's connected to it. Use it either as 'GenericMember' or 'GenericMember()'.
    """
class Reverse(object):
    """
    If added to an interface member, it reverses the direction of the member. Useful for handshake signals.
    """
    def __init__(self, net_type: NetType):
        if not is_generic_member(net_type):
            check_net_type(net_type)
        self.net_type = net_type if not is_generic_member(net_type) else None

def is_reverse(thing: Any) -> bool:
    return isinstance(thing, Reverse)

def is_generic_member(thing: Any) -> bool:
    return thing is GenericMember or isinstance(thing, GenericMember)

def is_composite_member(thing: Any) -> bool:
    if is_net_type(thing): return True
    if is_generic_member(thing): return True
    return is_reverse(thing)
class Composite(NetType):
    """
    A Composite type is the base for both interfaces and structs
    """

    def __init_subclass__(cls, support_reverse: bool):
        cls._support_reverse = support_reverse
        cls._init_members()

    @classmethod
    def _init_members(cls):
        cls.members = OrderedDict()
        # Members are in the order of their declaration, the ones of the base classes first. This is the order of the bits as well, the
        # first member being the lowest. (dir() would return the names in alphabetical order.)
        # We need our own list of names, because add_member changes __dict__.
        names = OrderedDict.fromkeys(name for base in reversed(cls.__mro__) for name in vars(base))
        for name in names:
            # Skip all dunder attributes
            # The reason for it is that the type system is recursive. That is to say, that __base__ and such
            # might contain things that are NetTypes, thus would qualify as a composite member.
            if name.startswith("__") and not name.startswith("___"):
                continue
            try:
                val = getattr(cls,name)
            except AttributeError:
                continue
            if is_composite_member(val):
                cls.add_member(name, val)
            elif isinstance(val, EnumMeta) and name in vars(cls) and val.__qualname__ != f"{cls.__qualname__}.{name}":
                # This is legal, but it was probably meant to be a member. (Enums that are defined inside the composite are not.)
                print(f"WARNING: '{name}' is not a member of {cls.__name__}: {val.__name__} is an enum, not a net type. Use EnumNet({val.__name__}) for a member")

    @classmethod
    def add_member(cls, name: str, member: Union[type, Reverse]) -> None:
        if not hasattr(cls, "members"):
            raise SyntaxErrorException("Can only add members to a Composite-derived type")
        if name in cls.members:
            raise SyntaxErrorException(f"Member {name} already exists on composite type {cls}")
        if hasattr(cls, name) and getattr(cls, name) is not member:
            raise SyntaxErrorException(f"Type {cls} already has an attribute named {name}")
        if is_net_type(member):
            cls.members[name] = (member, False)
            setattr(cls, name, member)
        elif is_generic_member(member):
            cls.members[name] = (None, False)
            setattr(cls, name, member)
        elif is_reverse(member):
            if cls._support_reverse:
                cls.members[name] = (member.net_type, True)
                setattr(cls, name, member)
            else:
                raise SyntaxErrorException(f"Composite type {cls} doesn't support reverse members")
        else:
            check_net_type(member)

    @classmethod
    def get_members(cls) -> Dict[str, Tuple[Union[NetType, bool]]]:
        return cls.members

    @classmethod
    def sort_source_keys(cls, keys: Dict['Key', 'Junction'], back_end: 'BackEnd') -> Tuple['Key']:
        """ Sort the set of blobs as required by the back-end """
        assert back_end.language == "SystemVerilog"
        return tuple(keys.keys())

    @classmethod
    def sort_sink_keys(cls, keys: Dict['Key', Set['Junction']], back_end: 'BackEnd') -> Tuple['Key']:
        """ Sort the set of blobs as required by the back-end """
        return cls.sort_source_keys(keys, back_end)

    @classmethod
    def generate_type_ref(cls, back_end: 'BackEnd') -> str:
        assert back_end.language == "SystemVerilog"
        return str(cls.__name__)

    @classmethod
    def generate_net_type_ref(cls, for_port: 'Junction', back_end: 'BackEnd') -> str:
        assert back_end.language == "SystemVerilog"
        return f"{cls.generate_type_ref(back_end)}.{for_port.generate_junction_ref(back_end)}_port"

    @classmethod
    def get_num_bits(cls) -> int:
        for member_name, (member_type, _) in cls.get_members().items():
            if member_type is None:
                raise SyntaxErrorException(f"The size of {cls.__name__} is not known, because the type of its member '{member_name}' is generic")
        return sum(member_type.get_num_bits() for member_type, member_reverse in cls.get_members().values())

    @classmethod
    @property
    def vcd_type(cls) -> str:
        return None

    @classmethod
    def generate_assign(cls, sink_name: str, source_expression: str, xnet: 'XNet', back_end: 'BackEnd') -> str:
        # This function cannot be implemented (easily) for composite types. Luckily it should never be called as we never create XNets of composites.
        raise NotImplementedError

    @classmethod
    def setup_junction(cls, junction: 'Junction') -> None:
        for (member_name, (member_type, member_reverse)) in cls.get_members().items():
            junction.create_member_junction(member_name, member_type, member_reverse)
        super().setup_junction(junction)

    @classmethod
    def resolve_partial_source(cls, junction: 'Junction', key_chain: Sequence[Tuple[Any, KeyKind]], source: 'Junction') -> Sequence[Tuple['Junction', Sequence[Tuple[Any, KeyKind]], 'Junction']]:
        """
        Finds the members of 'junction' that a partial assignment, such as 'junction[3][2:0] <<= source' drives.

        Returns these members, each with the remaining keys (that is, the part of the member that's driven, if not all of it) and its source.
        """
        raise SyntaxErrorException(f"{junction} can't be assigned through an index: only Arrays and Numbers can")

    @classmethod
    def get_unconnected_sim_value(cls) -> Any:
        assert False, "Simulation should never enquire about unconnected values of Composites"

    @classmethod
    def get_default_sim_value(cls) -> Any:
        assert False, "Simulation should never enquire about default values of Composites"

    @classmethod
    def adapt_from(cls, input: Any, implicit: bool, force: bool, allow_memberwise_adapt: bool) -> Any:
        context = Context.current()
        if context == Context.simulation:
            raise SimulationException("Don't support simulation yet")
        elif context == Context.elaboration:
            input_type = input.get_net_type()
            if input_type is cls:
                return input
            # If we *only* have generics on one side that are specialized on the other, we can do member-wise adaptation
            if allow_memberwise_adapt and input.is_composite():
                if len(input.get_member_junctions()) != len(cls.get_members()):
                    # Either there's nothing to drive some of our members, or nothing to connect some members of the input to
                    raise AdaptTypeError
                for name, (sub_input, sub_input_is_reversed) in input.get_member_junctions().items():
                    try:
                        sub_output, sub_output_is_reversed = cls.get_members()[name]
                    except KeyError:
                        raise AdaptTypeError
                    if sub_input_is_reversed != sub_output_is_reversed:
                        raise AdaptTypeError
                    if sub_input_is_reversed:
                        if sub_input.get_net_type() is not None and sub_output is not sub_input.get_net_type():
                            raise AdaptTypeError
                    else:
                        if sub_output is not None and sub_output is not sub_input.get_net_type():
                            raise AdaptTypeError
                outputs = OrderedDict()
                for name, (sub_port, is_reveresed) in input.get_member_junctions().items():
                    outputs[name] = sub_port
                return outputs
            raise AdaptTypeError
        else:
            assert False, f"Unknown context: {context}"

def has_reversed_members(net_type: NetTypeMeta) -> bool:
    """
    Returns True if any member of 'net_type' is reversed, including the members of its members
    """
    if not (is_net_type(net_type) and issubclass(net_type, Composite)):
        return False
    return any(reversed or has_reversed_members(member) for member, reversed in net_type.get_members().values())

class _PackedComposite(Composite, support_reverse=False):
    """
    The base of the composites that can be converted to and from numbers: Structs and Arrays.

    The bits of the number are the bits of the members, the first member being the lowest. For Arrays, that's 'element_0'.
    This way, the index of an element tells where its bits are.
    """
    def __init_subclass__(cls):
        cls._init_members()

    class ToNumber(GenericModule):
        input_port = Input()
        output_port = Output()
        def construct(self, input_type):
            self.input_port.set_net_type(input_type)
            self.output_port.set_net_type(Unsigned(input_type.get_num_bits()))

        def get_inline_block(self, back_end: 'BackEnd', target_namespace: Module) -> Generator[InlineBlock, None, None]:
            assert len(self.get_outputs()) == 1
            yield InlineExpression(self.output_port, *self.generate_inline_expression(back_end, target_namespace))

        def generate_inline_expression(self, back_end: 'BackEnd', target_namespace: Module) -> Tuple[str, int]:
            assert back_end.language == "SystemVerilog"
            ret_val = ""
            op_precedence = back_end.get_operator_precedence("{}")
            ret_val += "{"
            # The first member has the lowest bits, but Verilog starts with the highest ones
            members = reversed(self.input_port.get_leaf_member_junctions())
            for idx, (member) in enumerate(members):
                name, _ = member.get_rhs_expression(back_end, target_namespace)
                if idx != 0:
                    ret_val += ", "
                ret_val += f"{name}"
            ret_val += "}"
            return ret_val, op_precedence

        def simulate(self) -> TSimEvent:
            inputs = tuple(self.get_inputs().values())
            while True:
                yield inputs
                xnets = self._impl.netlist.get_xnets_for_junction(self.input_port)
                value = 0
                for xnet, _ in reversed(xnets.values()):
                    # We need the bit-pattern of the members and not their value: these are different for fractional and negative numbers.
                    bits = get_sim_bits(xnet.sim_value)
                    if bits is None:
                        value = None
                        break
                    num_bits = xnet.get_num_bits()
                    value = (value << num_bits) | (bits & ((1 << num_bits) - 1))
                self.output_port <<= value

        def is_combinational(self) -> bool:
            """
            Returns True if the module is purely combinational, False otherwise
            """
            return True

    class FromNumber(GenericModule):
        input_port = Input()
        output_port = Output()
        def construct(self, input_type: NetType, output_type: NetType):
            # Implicit conversions are inserted so late that types don't propagate anymore, and that 'body' isn't called
            self.input_port.set_net_type(input_type)
            self.output_port.set_net_type(output_type)
            in_bits = input_type.get_num_bits()
            out_bits = output_type.get_num_bits()
            if in_bits > out_bits:
                raise SyntaxErrorException(f"Can't convert a Number of {in_bits} bits into {output_type.__name__}, which has only {out_bits} bits.")

        def get_inline_block(self, back_end: 'BackEnd', target_namespace: Module) -> Generator[InlineBlock, None, None]:
            assert len(self.get_outputs()) == 1
            member_values = self._get_constant_member_values()
            if member_values is None:
                yield InlineStatement((self.output_port,), self.generate_inline_statement(back_end, target_namespace))
                return
            # Generate a constant for each member instead of assigning all of them at once. Apart from being easier to read,
            # these can be used directly in expressions. That matters for initial values: an 'initial' assignment that
            # reads a net could be executed before the net gets its value.
            inline_block = InlineComposite(self.output_port)
            for member, value in member_values:
                expression = member.get_net_type().generate_const_val(value, back_end)
                inline_block.add_member_inlines((InlineExpression(member, expression, 0), ))
            yield inline_block

        def _get_constant_input(self) -> Optional[int]:
            """
            Returns the bit-pattern of the input if that's a (known) constant, None otherwise
            """
            from .constant import ConstantModule
            from .trivial_adaptor import TrivialAdaptor
            port = self.input_port
            while True:
                source = self._impl.netlist.get_xnet_for_junction(port).get_source()
                module = source.get_parent_module() if source is not None else None
                if not isinstance(module, (TrivialAdaptor, Number.TrivialAdaptor)):
                    break
                # These don't change the value
                port = module.input_port
            if not isinstance(module, ConstantModule) or not is_number(module.constant.net_type) or module.constant.value is None:
                return None
            return module.constant.value & ((1 << self.input_port.get_num_bits()) - 1)

        def _get_constant_member_values(self) -> Optional[Sequence[Tuple[Junction, Any]]]:
            """
            Returns the leaf members of the output with their constant values, or None if those aren't known
            """
            from .sil_enum import is_enum
            value = self._get_constant_input()
            if value is None:
                return None
            ret_val = []
            for member in self.output_port.get_leaf_member_junctions():
                net_type = member.get_net_type()
                num_bits = net_type.get_num_bits()
                bits = value & ((1 << num_bits) - 1)
                value >>= num_bits
                if not is_number(net_type):
                    return None
                member_value = get_sim_bits(net_type.bits_to_net_value(bits))
                if is_enum(net_type):
                    try:
                        member_value = net_type.base_type(member_value)
                    except ValueError:
                        # Not one of the values of the enum, so there's no name for it
                        return None
                ret_val.append((member, member_value))
            return ret_val

        def generate_inline_statement(self, back_end: 'BackEnd', target_namespace: Module) -> str:
            from .gates import get_operand_expression
            assert back_end.language == "SystemVerilog"
            ret_val = "assign "
            ret_val += "{"
            xnets = self._impl.netlist.get_xnets_for_junction(self.output_port)
            # The first member has the lowest bits, but Verilog starts with the highest ones
            for idx, (xnet, _) in enumerate(reversed(xnets.values())):
                name = xnet.get_lhs_name(target_namespace, back_end, allow_implicit=True)
                assert name is not None
                if idx != 0:
                    ret_val += ", "
                ret_val += f"{name}"
            ret_val += "}"
            # The number can be narrower: it must be evaluated at its own width, or '~a' would set the bits above it
            output_type = self.output_port.get_net_type()
            input_expression, _ = get_operand_expression(self.input_port, back_end, target_namespace, output_type, None, output_type.get_num_bits())
            ret_val += f" = {input_expression};"
            return ret_val

        def simulate(self) -> TSimEvent:
            inputs = tuple(self.get_inputs().values())
            while True:
                yield inputs
                members = self.output_port.get_leaf_member_junctions()
                value = get_sim_bits(self.input_port.sim_value)
                for member in members:
                    if value is None:
                        member <<= None
                    else:
                        num_bits = member.get_num_bits()
                        bits = value & ((1 << num_bits) - 1)
                        # We have the bit-pattern of the member and not its value: these are different for fractional and negative numbers.
                        net_type = member.get_net_type()
                        member <<= net_type.bits_to_net_value(bits) if is_number(net_type) else bits
                        value >>= num_bits

        def is_combinational(self) -> bool:
            """
            Returns True if the module is purely combinational, False otherwise
            """
            return True

    @classmethod
    def adapt_to(cls, output_type: 'NetType', input: 'Junction', implicit: bool, force: bool, allow_memberwise_adapt: bool) -> Optional['Junction']:
        assert input.get_net_type() is cls
        if output_type is cls:
            return input
        # We don't support implicit conversion
        if implicit or has_reversed_members(cls):
            raise AdaptTypeError
        # We only support conversion to Numbers
        raw_number = cls.ToNumber(input.get_net_type())(input)
        if raw_number.get_net_type() is output_type:
            return raw_number
        return adapt(raw_number, output_type, implicit, force, allow_memberwise_adapt)

    @classmethod
    def adapt_from(cls, input: Any, implicit: bool, force: bool, allow_memberwise_adapt: bool) -> Any:
        from .constant import NoneNetType
        if input.get_net_type() is NoneNetType:
            raise AdaptTypeError # Not a number: NoneNetType can make every member unknown
        try:
            return super().adapt_from(input, implicit, force, allow_memberwise_adapt)
        except AdaptTypeError:
            # Going through a number would re-interpret the bits of the other type: that needs to be explicit
            if implicit and input.is_composite():
                raise
            # A number can't drive the members that go the other way
            if has_reversed_members(cls):
                raise
            # We support anything that can convert to a number
            input_type = input.get_net_type()
            input_as_num = adapt(input, Unsigned(length=input_type.get_num_bits()), implicit, force, allow_memberwise_adapt)
            if input_as_num is not None:
                return cls.FromNumber(input_as_num.get_net_type(), cls)(input_as_num)

def is_struct(thing: Any) -> bool:
    try:
        return issubclass(thing, Struct)
    except TypeError:
        return False

class Struct(_PackedComposite):
    def __new__(cls, *args, **kwargs) -> Union['Struct', 'Junction']:
        """
        Here we should support the following formats:

            my_wire <<= RGB(r_net, g_net, b_net) # which would assign the three constituents to the appropriate sections
            my_wire <<= RGB(some_other_wire) # which is an explicit type-conversion
            my_wire <<= RGB(5,7,9) # which is a constant assignment and should probably be interpreted as:
            my_wire <<= RGB(Constant(5), Constant(7), Constant(9)) # so, essentially the first format.

        There is a degenerate case if the struct contains only a single member. In that case, we can't determine which format we're using, but
        that's fine: in that case, it doesn't really even matter.

        NOTE: we can use named arguments to make the assignment to elements cleaner:

            my_wire <<= RGB(r=something, g=other, b=a_third_thing)

        We should also support:

            my_wire = Input(RGB)

        This will end up calling RGB() (eventually, when the type becomes part of the inheritance hierarchy), because the above is equivalent to:

            my_wire = RGB_Input()

        In this case we should simply return a Struct instance.
        """
        if len(args) == 0 and len(kwargs) == 0:
            # This is the port creation case
            return super().__new__(cls)
        if len(args) == 1 and len(kwargs) == 0:
            # This is te explicit type-conversion path
            return super().__new__(cls, *args)
        # We're in the element-wise assignment regime
        if Context.current() == Context.simulation:
            raise SyntaxErrorException(f"{cls.__name__} can't be composed of its members during simulation. Assign a tuple or a dictionary with the values instead")
        args_idx = 0
        assigned_names = set()
        # First assign positional arguments, only after exhausting that list, start looking at named ones
        members = cls.get_members()
        output_junction = Wire(cls)
        for member_name, (member, reversed) in members.items():
            if args_idx < len(args):
                if (reversed):
                    raise SyntaxErrorException("Can't assign to reversed members of a Composite type")
                member = getattr(output_junction, member_name)
                member <<= args[args_idx]
                assigned_names.add(member_name)
                args_idx += 1
        # Make sure we've actually exhausted all positional arguments
        if args_idx < len(args):
            raise SyntaxErrorException("Too many positional arguments for Struct composition")
        # Go through all named arguments
        for member_name, value in kwargs.items():
            if member_name not in members:
                raise SyntaxErrorException(f"{cls.__name__} has no member called '{member_name}'. It has {', '.join(members)}")
            if member_name in assigned_names:
                raise SyntaxErrorException(f"Struct member {member_name} is already assigned")
            member, reversed = members[member_name]
            if (reversed):
                raise SyntaxErrorException("Can't assign to reversed members of a Composite type")
            member = getattr(output_junction, member_name)
            member <<= value
            assigned_names.add(member_name)
        missing_names = tuple(name for name in members if name not in assigned_names)
        if len(missing_names) > 0:
            raise SyntaxErrorException(
                f"There's no value for member{'s' if len(missing_names) > 1 else ''} {', '.join(missing_names)} of {cls.__name__}. Use None if it doesn't matter"
            )
        return suppress_init(output_junction)

    @classmethod
    def result_type(cls, net_types: Sequence[Optional['NetType']], operation: str) -> 'NetType':
        """
        Returns the NetType that can describe any possible result of the specified operation,
        given the paramerters to said operation are (in order) are of the specified types.

        Currently supported operations (strings are used instead of numbers for easier extensibility):
            SELECT
            OR
            AND
            XOR
            SUM
            SUB
            PROD
            SHL
            SHR
            NOT
            NEG
            ABS
        """
        assert len(net_types) > 0
        from .constant import NoneNetType
        net_types = list(n for n in net_types if n is not NoneNetType)
        if len(net_types) == 0:
            return NoneNetType
        for net_type in net_types:
            if not is_struct(net_type):
                raise SyntaxErrorException("Can only determine union type if all constituents are Structs")
        if operation == "SELECT":
            first_type = net_types[0]
            for net_type in net_types[1:]:
                if first_type is not net_type:
                    raise SyntaxErrorException("SELECT is only supported on structs of the same type")
            if has_reversed_members(first_type):
                raise SyntaxErrorException("SELECT is not supported on structs that contain interfaces with reversed members")
            return first_type
        else:
            return super().result_type(net_types, operation) # Will raise an exception.

    @classmethod
    def get_lhs_name(cls, for_junction: Junction, back_end: BackEnd, target_namespace: Module, allow_implicit: bool=True) -> Optional[str]:
        assert back_end.language == "SystemVerilog"
        ret_val = "{"
        xnets = target_namespace._impl.netlist.get_xnets_for_junction(for_junction)
        for idx, (xnet, _) in enumerate(xnets.values()):
            name = xnet.get_lhs_name(target_namespace, back_end, allow_implicit=allow_implicit)
            if name is None:
                return None
            if idx != 0:
                ret_val += ", "
            ret_val += f"{name}"
        ret_val += "}"
        return ret_val

class Interface(Composite, support_reverse=True):
    def __init_subclass__(cls):
        cls._init_members()

    @classmethod
    def get_unconnected_value(cls, back_end: 'BackEnd') -> str:
        raise SyntaxErrorException(f"Unconnected interfaces are not supported")
    @classmethod
    def get_default_value(cls, back_end: 'BackEnd') -> str:
        raise SyntaxErrorException(f"Unconnected interfaces are not supported")


class _ArrayType(_PackedComposite):
    Key = Number.Instance.Key

    def __init_subclass__(cls):
        cls._init_members()

    @classmethod
    def _add_member_override(cls, name: str, member: Union[NetType, Reverse]) -> None:
        raise SyntaxErrorException(f"Arrays don't support dynamic members")
    @classmethod
    def _init_members_override(cls):
        pass


    @classmethod
    def result_type(cls, net_types: Sequence[Optional['NetType']], operation: str) -> 'NetType':
        """
        Returns the NetType that can describe any possible result of the specified operation. Only SELECT is supported, see Struct.result_type
        """
        from .constant import NoneNetType
        net_types = list(n for n in net_types if n is not NoneNetType)
        if len(net_types) == 0:
            return NoneNetType
        if operation != "SELECT":
            return super().result_type(net_types, operation) # Will raise an exception.
        first_type = net_types[0]
        if any(net_type is not first_type for net_type in net_types[1:]):
            raise SyntaxErrorException("SELECT is only supported on Arrays of the same type")
        if has_reversed_members(first_type):
            raise SyntaxErrorException("SELECT is not supported on Arrays of interfaces with reversed members")
        return first_type

    @classmethod
    def _get_key(cls, key: Any, size: int, error_context: str = "") -> '_ArrayType.Key':
        """
        Converts an index or a slice to a Key and makes sure that it's within an array of 'size' elements
        """
        # The elements are numbered the same way as the bits of a number that has one bit for each of them
        key = cls.Key(key, Unsigned(size))
        if key.end < 0 or key.start >= size:
            slice_str = f"[{key.start}]" if key.start == key.end else f"[{key.start}:{key.end}]"
            raise SyntaxErrorException(f"Slice {slice_str} is out of bounds for an Array of {size} elements{error_context}")
        return key

    class Accessor(GenericModule):
        """
        Accessor instances are used to implement the following constructs:

        b <<= a[3]
        b <<= a[3:0]
        b <<= a[3:0][2]

        They are instantiated from _ArrayType.get_rhs_slicer. A single index gives an element, a range gives a smaller array.
        """
        def construct(self, slice: Union[int, slice], array: '_ArrayType') -> None:
            self.key = array._get_key(slice, array.size)
            self.input_port = Input(array)
            self.output_port = Output(array.member_type if self.key.length == 1 else Array(array.member_type, self.key.length))

        def _get_leaf_pairs(self) -> Sequence[Tuple[Junction, Junction]]:
            """
            Returns the leaf members of the output, each with the leaf member of the input that drives it
            """
            def leafs_of(junction: Junction) -> Sequence[Junction]:
                return junction.get_leaf_member_junctions() if junction.is_composite() else (junction, )

            elements = tuple(element for element, _ in self.input_port.get_member_junctions().values())
            inputs = []
            for element in elements[self.key.end:self.key.start + 1]:
                inputs += leafs_of(element)
            outputs = leafs_of(self.output_port)
            assert len(inputs) == len(outputs)
            return tuple(zip(outputs, inputs))

        def get_inline_block(self, back_end: 'BackEnd', target_namespace: Module) -> Generator[InlineBlock, None, None]:
            inline_blocks = tuple(
                InlineExpression(output, *input.get_rhs_expression(back_end, target_namespace, output.get_net_type()))
                for output, input in self._get_leaf_pairs()
            )
            if self.output_port.is_composite():
                yield InlineComposite(self.output_port, inline_blocks)
            else:
                yield inline_blocks[0]
        def has_exact_width(self, output_port: Junction, back_end: 'BackEnd', target_namespace: Module) -> bool:
            # The elements are passed through as they are
            input = first(input for output, input in self._get_leaf_pairs() if output is output_port)
            return has_exact_width(input, back_end, target_namespace)

        def simulate(self) -> TSimEvent:
            leaf_pairs = self._get_leaf_pairs()
            inputs = tuple(input for _, input in leaf_pairs)
            while True:
                yield inputs
                for output, input in leaf_pairs:
                    output <<= input.sim_value

        def generate(self, netlist: 'Netlist', back_end: 'BackEnd') -> str:
            assert False
        def is_combinational(self) -> bool:
            """
            Returns True if the module is purely combinational, False otherwise
            """
            return True

    @classmethod
    def get_iterator(cls, parent_junction: Junction) -> Any:
        """
        Returns an iterator that goes through the elements, starting with the first one
        """
        return (parent_junction[idx] for idx in range(cls.size))

    @classmethod
    def get_length(cls) -> int:
        return cls.size

    def get_rhs_slicer(self, key: Any, key_kind: KeyKind) -> 'Module':
        if key_kind != KeyKind.Index:
            raise SyntaxErrorException("Arrays only support array-style member access.")
        return _ArrayType.Accessor(key, self.get_net_type())

    @classmethod
    def get_slice(cls, key: Any, junction: Junction) -> Any:
        # Only called during simulation. As with the members of other composites, the result is a junction and not a value.
        key = cls._get_key(key, cls.size)
        if key.length != 1:
            raise SimulationException("Only single elements of an Array can be accessed during simulation", junction)
        return junction.get_member_junctions()[f"element_{key.start}"][0]

    @classmethod
    def resolve_partial_source(cls, junction: Junction, key_chain: Sequence[Tuple[Any, KeyKind]], source: Junction) -> Sequence[Tuple[Junction, Sequence[Tuple[Any, KeyKind]], Junction]]:
        elements = tuple(element for element, _ in junction.get_member_junctions().values())
        for idx, (raw_key, _) in enumerate(key_chain):
            key = cls._get_key(raw_key, len(elements), f" in assignment to {junction}")
            elements = elements[key.end:key.start + 1]
            if len(elements) == 1:
                return ((elements[0], key_chain[idx + 1:], source), )
        # We have a range of elements: these need an array of the same size
        source_type = source.get_net_type()
        if not (is_net_type(source_type) and issubclass(source_type, _ArrayType) and source_type.size == len(elements)):
            raise SyntaxErrorException(f"Only an Array of {len(elements)} elements can be assigned to this slice of {junction}. {source} is not one, or its type is not known yet")
        return tuple((element, (), source_element) for element, (source_element, _) in zip(elements, source.get_member_junctions().values()))

    @classmethod
    def set_member_access(cls, key: Any, value: Any, junction: Junction) -> None:
        # The junction conversion *has* to happen before the creation of the Concatenator.
        # Otherwise, the auto-created converter object (such as Constant) will be evaluated in the wrong order
        # and during the evaluation of the Concatenator, the inlined expression forwarding logic will break.
        from .utils import convert_to_junction
        real_junction = convert_to_junction(value, type_hint=None)
        junction.raw_input_map.append((key, real_junction))
    @classmethod
    def resolve_key_sequence_for_get(cls, keys: Sequence[Tuple[Any, KeyKind]], for_junction: Junction) -> Tuple[Optional[Sequence[Tuple[Any, KeyKind]]], Junction]:
        # Implements junction[3:2][2:1] or junction[3:2][0] type recursive slicing
        # Returns the final junction and the remaining keys if they cannot be processed.
        # NOTE: for Numbers, this is easy, as the chain always produces more Numbers,
        #       so we should be able to fully process the chain. For other types, such
        #       as structs or interfaces, things get more complicated.
        # NOTE: Again, for Numbers only, set and get variants are nearly identical.
        remaining_keys, key = cls.resolve_key_sequence_for_set(keys)
        if len(remaining_keys) == 0:
            remaining_keys = None
        return remaining_keys, _ArrayType.Accessor(slice=key, array=for_junction.get_net_type())(for_junction)
    @classmethod
    def resolve_key_sequence_for_set(cls, keys: Sequence[Tuple[Any, KeyKind]]) -> Any:
        # Implements junction[3:2][2:1] or junction[3:2][0] type recursive slicing for concatenators (set context)
        # Returns remaining keys (if any) and the resolved slice

        def _slice_of_slice(outer_key: Any, inner_key: Any) -> Any:
            # Implements junction[3:2][2:1] or junction[3:2][0] type recursive slicing
            outer_key = _ArrayType.Key(outer_key)
            inner_key = _ArrayType.Key(inner_key)
            result_key = outer_key.apply(inner_key)
            if result_key.start == result_key.end:
                return result_key.start
            else:
                return slice(result_key.start, result_key.end, -1)

        def key_length(key):
            try:
                _ = int(key)
                return 1
            except TypeError:
                return key.end - key.start + 1

        key = keys[0]
        assert key[1] is KeyKind.Index, "Array doesn't support member access, only slices"
        key = key[0]
        idx = 0
        if key_length(key) > 1:
            for idx, sub_key in enumerate(keys[1:]):
                assert sub_key[1] is KeyKind.Index, "Array doesn't support member access, only slices"
                key = _slice_of_slice(key, sub_key[0])
                if key.length < 1:
                    SyntaxErrorException("Invalid slicing of array: at least one member must be selected.")
                if key_length(key) == 1:
                    break
        return keys[1:][idx:-1], key


class Array(NetTypeFactory, net_type=_ArrayType):
    instances = {}

    @classmethod
    def construct(cls, net_type, member_type: NetTypeMeta, size: int):
        try:
            size = int(size)
        except TypeError:
            raise SyntaxErrorException("Array size must be an integer")

        # NOTE: the name of the type could be anything really, doesn't have to be something that's a valid identifier.
        #       This could be important, because we can avoid name-collisions this way.
        type_name = f"Array_{member_type.__name__}[{size}]"
        key = (member_type, size)
        if net_type is not None:
            net_type.member_type = member_type
            net_type.size = size
            for idx in range(size):
                net_type.add_member(f"element_{idx}", member_type)
            # Disabling further adding of members, even when the Array is further sub-classed
            net_type.add_member = net_type._add_member_override
            net_type._init_members = net_type._init_members_override
        return type_name, key


# DUST-BIN: these objects aren't used at the momemnt, but might be in the future...
    '''
    class Key(object):
        def __init__(self, thing: Any):
            self.key = str(thing)

    class Key(object):
        def __init__(self, thing: Any):
            self.key = str(thing)
        def __eq__(self, other) -> bool:
            return self.key == other.key
        def __ne__(self, other) -> bool:
            return self.key != other.key
        def __hash__(self) -> str:
            return self.key.__hash__()

    class InterfaceAccessor(GenericModule):
        input_port = Input()
        output_port = Output()

        def construct(self, for_type: 'Interface', member: str) -> None:
            if member not in for_type.get_members():
                raise SyntaxErrorException(f"Interface {for_type} doesn't have a member named {member}")
            self.member = member

        def get_inline_block(self, back_end: 'BackEnd', target_namespace: Module) -> Generator[InlineBlock, None, None]:
            assert len(self.get_outputs()) == 1
            yield (self.output_port, *self.generate_inline_expression(back_end, target_namespace), InlineKind.expression)

        def generate_inline_expression(self, back_end: 'BackEnd', target_namespace: Module) -> Tuple[str, int]:
            assert back_end.language == "SystemVerilog"
            op_precedence = back_end.get_operator_precendence(".")
            input_expression, _ = self.input_port.get_rhs_expression(back_end, target_namespace, None, op_precedence)
            return f"{input_expression}.{self.member}", op_precedence


        def generate(self, netlist: 'Netlist', back_end: 'BackEnd') -> str:
            assert False

        def is_combinational(self) -> bool:
            """
            Returns True if the module is purely combinational, False otherwise
            """
            return True

        def simulate(self) -> TSimEvent:
            inputs = tuple(self.get_inputs().values())
            while True:
                yield inputs
                self.output_port <<= getattr(self.input_port.sim_value, self.member)

    class StructCombiner(GenericModule):
        def construct(self, output_net_type: 'Struct') -> None:
            from .port import Input, Output
            self.output_port = Output(output_net_type)
            self.output_port.set_parent_module(self)
            members = output_net_type.members
            self.member_names = tuple(member[0] for member in members)
            for (member_name, member_type) in members:
                port = Input(member_type)
                port.set_parent_module(self)
                setattr(self, member_name, port)
        def generate(self, netlist: 'Netlist', back_end: 'BackEnd') -> str:
            ret_val = ""
            assert back_end.language == "SystemVerilog"
            ret_val += self.generate_module_header(back_end)
            ret_val += "\nassign output_port = '{"
            last_key = len(self.member_names)-1
            for idx, member_name in enumerate(self.member_names):
                ret_val += "{}: {}".format(member_name, member_name)
                if idx != last_key:
                    ret_val += ", "
            ret_val += "}\n"
            ret_val += "endmodule\n\n\n"
            return ret_val
    '''