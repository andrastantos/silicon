# NOTES:
# We might also need a new selector, that makes choices easier and more explicit. Maybe call it SelectChoice?
# It works the same way as SelectOne, except it constructs the == operations, using the first input.
# Below, I spelled things out using SelectOne though...

from .module import GenericModule, Module
from .port import Input, Output, Wire, Junction, is_junction_base
from .auto_input import ClkPort, RstPort, RstValPort, ClkEnPort
from .primitives import SelectOne, Reg
from .exceptions import SyntaxErrorException
from .number import logic
from .constant import get_net_type_for_const, NoneNetType
from .back_end import str_to_id, SystemVerilog
from .utils import ScopedAttr
from collections import OrderedDict
from copy import copy
from typing import Any, Optional, Tuple
from .sil_enum import is_enum
from enum import Enum as PyEnum

def _format_state_name(state: Any):
    if isinstance(state, PyEnum):
        return state.name
    return str_to_id(state)

def _get_state_name(state: Any) -> str:
    if isinstance(state, PyEnum):
        return state.name
    return str(state)

class FSMLogic(Module):
    state = Input()
    next_state = Output()
    default_state = Input()

    def construct(self) -> None:
        self._state_transition_table = OrderedDict()

    def create_transition(self, current_state: Any, new_state: Any) -> Tuple[Junction, str]:
        if is_junction_base(current_state):
            raise SyntaxErrorException(f"Current state must be a constant, not a net.")
        if is_junction_base(new_state):
            raise SyntaxErrorException(f"New state must be a constant, not a net.")
        edge = (current_state, new_state)
        #if edge in self._state_transition_table:
        #    raise SyntaxErrorException(f"State transition from {current_state} to {new_state} already exists in FSM {self}")
        if edge in self._state_transition_table:
            port_name = f"input_{_format_state_name(current_state)}_to_{_format_state_name(new_state)}_{len(self._state_transition_table[edge])}"
        else:
            port_name = f"input_{_format_state_name(current_state)}_to_{_format_state_name(new_state)}"
        input = self.create_named_port(port_name, port_type=Input)
        if input is None:
            raise SyntaxErrorException(f"Can't create port on '{self}'. Most likely reason is that the interface of it is already frozen.")
        if edge in self._state_transition_table:
            self._state_transition_table[edge].append(input)
        else:
            self._state_transition_table[edge] = [input,]
        return input, port_name

    def add_transition(self, current_state: Any, condition: Junction, new_state: Any) -> None:
        input, _ = self.create_transition(current_state, new_state)
        input <<= condition

    def body(self) -> None:
        # Transform edges to the appropriate format to be able to iterate in the right way
        transitions = OrderedDict()
        for (current_state, new_state), condition_ports in self._state_transition_table.items():
            if current_state not in transitions:
                transitions[current_state] = OrderedDict()
            transitions[current_state][new_state] = condition_ports

        # Generate the outer (current state) and inner (next state) selectors
        next_state_args = []
        for current_state, edges in transitions.items():
            args = []
            for new_state, condition_ports in edges.items():
                for condition_port in condition_ports:
                    args.append(condition_port)
                    args.append(new_state)
            condition_selector = SelectOne(*args, default_port = current_state)
            next_state_args.append(self.state == current_state)
            next_state_args.append(condition_selector)
            setattr(self, f"state_{_format_state_name(current_state)}_selector", condition_selector)
        del condition_selector
        self.next_state <<= SelectOne(*next_state_args, default_port = self.default_state)

    def get_state_name(self, port: Junction, scope: Module, back_end: 'BackEnd') -> str:
        """
        Returns the name of the node in the diagram for the state that 'port' is connected to. That's the generated expression, if the
        port is not connected to one of the states in the transitions.
        """
        expression, _ = port.get_rhs_expression(back_end, scope)
        for edge in self._state_transition_table:
            for state in edge:
                if expression == get_net_type_for_const(state).generate_const_val(state, back_end):
                    return _get_state_name(state)
        return expression

    def draw(self, graph: 'Digraph', scope: Module, back_end: 'BackEnd') -> None:
        """
        Adds the states and the transitions to the graph. 'back_end' must have generated the code of 'scope' already.
        """
        if self.default_state.get_net_type() is not NoneNetType:
            graph.node(name="__others__", label="", xlabel="others", shape="point", fillcolor="gray", style="dashed", height="0.2")
            graph.edge("__others__", self.get_state_name(self.default_state, scope, back_end), style="dashed")

        for (current_state, new_state), condition_ports in self._state_transition_table.items():
            for condition_port in condition_ports:
                condition_str, _ = condition_port.get_rhs_expression(back_end, scope, logic)
                if condition_str == logic.generate_const_val(1, back_end):
                    condition_str = "" # Unconditional
                graph.edge(_get_state_name(current_state), _get_state_name(new_state), label=condition_str)


class FSM(GenericModule):
    clock_port = ClkPort()
    reset_port = RstPort()
    reset_value = RstValPort()
    state = Output()
    next_state = Output()
    clock_en = ClkEnPort()
    default_state = Input(default_value=None)

    def construct(self, reg: Module = Reg) -> None:
        self._reg = reg
        self.fsm_logic = FSMLogic()
        #self._min_state_val = None
        #self._max_state_val = None
        self._state_type = None
        self._state_net_type = None

    def add_transition(self, current_state: Any, condition: Junction, new_state: Any) -> None:
        # We have to be a little shifty here: can't connect condition directly to the logic instance
        # as that would skip hierarchy levels. We'll have to create an intermediary input port and
        # connect through it.

        if self._state_type is None:
            self._state_type = type(current_state)
        if not isinstance(current_state, self._state_type):
            raise SyntaxErrorException(f"All states of an FSM must be of the same type. In this case all are expected to be of {self._state_type}, yet current_state {current_state} is of type {type(current_state)}")
        if not isinstance(new_state, self._state_type):
            raise SyntaxErrorException(f"All states of an FSM must be of the same type. In this case all are expected to be of {self._state_type}, yet current_state {new_state} is of type {type(new_state)}")
        if self._state_net_type is None:
            self._state_net_type = get_net_type_for_const(current_state)
        if self._state_net_type is None:
            raise SyntaxErrorException(f"State junction type can't be determined for state value type {self._state_type}")
        current_state_net_type = get_net_type_for_const(current_state)
        new_state_net_type = get_net_type_for_const(new_state)
        self._state_net_type = self._state_net_type.result_type((self._state_net_type, current_state_net_type, new_state_net_type), "SELECT")

        logic_input, port_name = self.fsm_logic.create_transition(current_state, new_state)

        input = self.create_named_port(port_name, port_type=Input)
        if input is None:
            raise SyntaxErrorException(f"Can't create port on '{self}'. Most likely reason is that the interface of it is already frozen.")
        input <<= condition
        logic_input <<= input
        pass

    def body(self) -> None:
        # Create a wire containing the current state (since outputs can't be read within the body)
        #state_type = Number(min_val=self._min_state_val, max_val=self._max_state_val)
        #local_state = Wire(state_type)
        #local_next_state = Wire(state_type)
        local_state = Wire(self._state_net_type)
        local_next_state = Wire(self._state_net_type)

        self.fsm_logic.default_state <<= self.default_state

        local_next_state <<= self.fsm_logic(local_state)

        # Create register. Registers don't look for an enable called 'clock_en', so it has to be connected explicitly.
        enable = {"clock_en": self.clock_en} if self.clock_en.has_driver() else {}
        local_state <<= self._reg(local_next_state, **enable)

        # Hook up output ports
        self.next_state <<= local_next_state
        self.state <<= local_state

    def draw(self, back_end: Optional['BackEnd'] = None) -> 'Digraph':
        """
        Returns the state diagram, which can be drawn any time after elaboration.

        The conditions are shown as they are in the code generated by 'back_end', which is SystemVerilog by default.
        """
        from graphviz import Digraph

        # The text of the conditions is only known after the module that contains this FSM is generated. We can't use the results of an
        # earlier generation: equivalent instances are only generated once, and that might have been another one.
        # This needs its own back-end, because 'back_end' might be in the middle of generating something.
        back_end = SystemVerilog() if back_end is None else copy(back_end)
        netlist = self._impl.netlist
        scope = self._impl.parent
        back_end.start_generation(netlist)
        with ScopedAttr(scope._impl, "setattr__impl", scope._impl._setattr__generation):
            # Not 'scope.generate': that could be the one who has called us
            Module.generate(scope, netlist, back_end)

        graph = Digraph(name = self._impl.get_diagnostic_name())
        graph.attr(rankdir='LR', size='8,5')
        graph.attr('node', shape='circle')
        if self.reset_value.has_driver():
            graph.node(name="__reset__", label="", xlabel="reset", shape="point", height="0.2")
            graph.edge("__reset__", self.fsm_logic.get_state_name(self.reset_value, scope, back_end))
        self.fsm_logic.draw(graph, scope, back_end)
        return graph
