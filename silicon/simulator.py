from typing import Literal, Optional, List, Set, Dict, Tuple, Callable, Generator, IO, Union, Iterable, Any, Sequence
from .module import Module
from vcd import VCDWriter
from .netlist import Netlist, XNet
from .ordered_set import OrderedSet
from collections import OrderedDict
from heapq import heappush, heappop
from .port import is_junction_base, EdgeType
from .utils import Context, EdgeTrigger, raise_for_caller, profile
from .exceptions import SimulationException, SyntaxErrorException
from .sim_compiler import compile_module, compile_clocked_module, get_constant_values
from pathlib import Path

"""
A discrete time simulator for Silicon
"""

"""
We are going to keep around one cached event object for every XNet in the netlist.

This is sort of equivalent to 'nets' or 'wires', though there are significant differences:
    1. These events cross hierarchy boundaries and contain the true source, that is the source that can impart a value change to the wire
    2. A sink can be part of multiple events because - for compound types, its possible that a single sink's value can be influenced by many sources
    3. It is however true that every source can be part of at most one event: the one that it sources
    4. Alias management is a bit tricky as the sinks can be part of many events, so their aliases are not uniquely assigned to any particular event.
       This is going to be problematic for waveform generation, when we'll have to figure out what to dump into the VCD files.
       We also need to come up with fully qualified, unique names for each alias, which sort of exists right now in the bowels of RTL generation,
       but that needs to be abstracted out.
    5. These event objects can then be assigned to each port object

    An alternative way of describing the problem is to generate 'convergence' nodes just for the simulator.
"""

def debug_print(*args, **kwargs):
    #print(*args, **kwargs)
    pass

class SimXNetState(object):
    """
    A state object to be attached to each XNet in the system during simulation.
    """
    _not_evaluated = object()

    def __init__(self, sim_context: 'Simulator.SimulatorContext', parent_xnet: XNet):
        # All the modules that registered to get call-backs on value-change of this port
        # NOTE: never replace this set with another one, only change its content: it's cached in SimulatorContext.sensitivity_lists
        # NOTE: sets of generators must be ordered. Generators that run at the same time must always do so in the same order: they can
        #       print messages or share Python objects.
        self.listeners: Set[Generator] = OrderedSet()
        # The same for the ones that only want to know about one of the edges (see EdgeTrigger). Most nets have none of these.
        self.edge_listeners: Dict[EdgeType, Set[Generator]] = {}
        # The compiled modules that use this net. These never stop listening. See sim_compiler.py
        self.compiled_listeners: List['CompiledModule'] = []
        net_type = parent_xnet.get_net_type()
        self.value: Any = net_type.get_unconnected_sim_value() if net_type is not None else None
        self.previous_value: Any = None # Previous value
        self.sim_context: 'Simulator.SimulatorContext' = sim_context
        self.parent_xnet = parent_xnet
        self.vcd_var = None # Set if the net is in the VCD file. All the names of the net share this
        self._last_changed = None
        self._last_changed_delta = None
        self._last_edge = None # The result of get_last_edge, until the next change
        self._condition = SimXNetState._not_evaluated # The result of get_condition, until the next change
        self._vcd_value_converter = None
        self.has_int_values = net_type is not None and net_type.has_int_sim_values()
        if self.has_int_values:
            self.min_val = net_type.min_val
            self.max_val = net_type.max_val
        self.value_validator = net_type.validate_sim_value if net_type is not None else (lambda x, y: x)

    def is_edge(self) -> bool:
        """
        Returns True if there is a change on the port at the current moment in the simulation.
        """
        return self._last_changed_delta == self.sim_context._delta and self._last_changed == self.sim_context.now

    def get_last_edge(self) -> EdgeType:
        """
        Returns the kind of the last change, no matter when that happened
        """
        # Everything that is clocked by the same net asks for this at every clock edge
        if self._last_edge is None:
            if self.previous_value == 0 and self.value == 1:
                self._last_edge = EdgeType.Positive
            elif self.previous_value == 1 and self.value == 0:
                self._last_edge = EdgeType.Negative
            else:
                self._last_edge = EdgeType.Undefined
        return self._last_edge

    def get_condition(self) -> Optional[bool]:
        """
        Returns if the value is 1, or None if that's unknown. Meant for nets, such as resets and enables, that are used by many modules
        """
        if self._condition is SimXNetState._not_evaluated:
            is_unknown = self.value is None or getattr(self.value, "value", self.value) is None
            self._condition = None if is_unknown else bool(self.value == 1)
        return self._condition

    def get_edge_listeners(self, edge: EdgeType) -> Set[Generator]:
        return self.edge_listeners.setdefault(edge, OrderedSet())

    def set_value(self, new_value: Any, now: int, delta: int) -> None:
        #print(f"--- at {self.sim_context.now} {self.parent_xnet.get_diagnostic_name(self.sim_context.netlist)} setting value from {self.previous_value} to {new_value}, last changed at {self._last_changed}")
        #assert self._last_changed != self.sim_context.now, "Combinational loop detected???"

        new_value = self.value_validator(new_value, self.parent_xnet.get_source())
        # We have to be careful here: operator != might not do what we think it should, especially if one of the values is None.
        # It really is the simulation implementation of the != operation, not a simulation value comparison.
        # For complex sim values (Number.NetValue), there's a special method provided to check for value changes.
        # We will revert back to != only if such lookup fails.
        if self.has_int_values:
            changed = self.value != new_value # Integers and None don't have any of these problems
        elif self.value is None or new_value is None:
            changed = self.value is not new_value
        else:
            try:
                changed = self.value.is_different(new_value)
            except AttributeError:
                changed = self.value != new_value # Not a NetValue

        if changed:
            self.change_value(new_value, now, delta)

    def change_value(self, new_value: Any, now: int, delta: int) -> None:
        """
        Changes the value and wakes up everything that listens to it. The new value must be valid and must be different.
        """
        if self._last_changed != now:
            self.previous_value = self.value
        self.value = new_value
        self._last_edge = None
        self._condition = SimXNetState._not_evaluated
        self._last_changed = now
        self._last_changed_delta = delta
        self.record_change(now)

        if self.compiled_listeners:
            add_compiled_module = self.sim_context.simulator.current_event.add_compiled_module
            for compiled_module in self.compiled_listeners:
                if not compiled_module.is_scheduled:
                    add_compiled_module(compiled_module)

        if self.listeners:
            # Inlining schedule_generator
            #self.sim_context.schedule_generator(listener) # Schedule the action on all the modules that registered to this value change
            add_generator = self.sim_context.simulator.current_event.add_generator
            for listener in self.listeners:
                add_generator(listener)
            self.listeners.clear()

        if self.edge_listeners:
            last_edge = self.get_last_edge()
            for edge, listeners in self.edge_listeners.items():
                if last_edge is edge or last_edge is EdgeType.Undefined:
                    for listener in listeners:
                        self.sim_context.simulator.current_event.add_generator(listener)
                    listeners.clear()

    def get_last_changed(self) -> Optional[int]:
        return self._last_changed

    def record_change(self, when: int):
        if self.vcd_var is None:
            return
        if self._vcd_value_converter is None:
            self._vcd_value_converter = self.parent_xnet.get_net_type().convert_to_vcd_type
        self.sim_context.vcd_writer.change(self.vcd_var, when, self._vcd_value_converter(self.value))



class Simulator(object):
    _not_constant = object() # Never the same as anything that a generator yields

    @staticmethod
    def _process_yield(generator: Generator, yielded_value: Any, sim_context: 'SimulatorContext', now: int) -> None:
        # Most generators wait for the same thing all the time. Only the net that woke the generator forgot about it,
        # so in that case there's nothing to remove it from.
        waiting_for = sim_context.waiting_generators.get(generator)
        if waiting_for is not None and waiting_for[0] is yielded_value:
            for listeners in waiting_for[1]:
                listeners.add(generator)
        elif isinstance(yielded_value, int):
            Simulator._stop_waiting(generator, sim_context)
            next_trigger_time = now + yielded_value
            sim_context.schedule_generator(generator, next_trigger_time)
        else:
            # Generators keep yielding the same few sensitivity lists, so we only look up the nets for each of them once.
            # NOTE: the key must be the identity of the ports: comparing them would be a comparison in the simulated hardware.
            if is_junction_base(yielded_value):
                ports = yielded_value
                key = id(yielded_value)
            else:
                try:
                    ports = tuple(yielded_value)
                except TypeError:
                    raise Simulator._invalid_yield(yielded_value)
                key = tuple(map(id, ports))
            try:
                listener_sets = sim_context.sensitivity_lists[key][0]
            except KeyError:
                listener_sets = Simulator._get_listener_sets(ports, sim_context)
                # Also store the ports: that makes sure that their ids don't get re-used
                sim_context.sensitivity_lists[key] = (listener_sets, ports)
            # If the generator waits for something else now, remove it from the nets it was waiting for before.
            if waiting_for is None or waiting_for[1] is not listener_sets:
                Simulator._stop_waiting(generator, sim_context)
                # Remember the yielded object as well, but only if its content can't change
                is_constant = ports is yielded_value
                sim_context.waiting_generators[generator] = (yielded_value if is_constant else Simulator._not_constant, listener_sets)
            for listeners in listener_sets:
                listeners.add(generator)

    @staticmethod
    def _stop_waiting(generator: Generator, sim_context: 'SimulatorContext') -> None:
        """
        Removes the generator from the listeners of all the nets it was waiting for
        """
        waiting_for = sim_context.waiting_generators.pop(generator, None)
        if waiting_for is not None:
            for listeners in waiting_for[1]:
                listeners.discard(generator)

    @staticmethod
    def _invalid_yield(value: Any) -> SimulationException:
        return SimulationException(f"The simulate method can only yield an integer, a Port or a sequence of Port objects. The type of the yielded value is {type(value)}")

    @staticmethod
    def _get_listener_sets(ports: Union['JunctionBase', Tuple['JunctionBase']], sim_context: 'SimulatorContext') -> Tuple[Set[Generator]]:
        """
        Returns the 'listeners' of all the nets that belong to a port, or to a sequence of ports (including the members of composites)
        """
        if is_junction_base(ports):
            return (sim_context.netlist.get_xnet_for_junction(ports).sim_state.listeners, )
        # Several ports can belong to the same net, but we need every net only once
        listener_sets = OrderedDict()
        for port in ports:
            if isinstance(port, EdgeTrigger):
                listeners = sim_context.netlist.get_xnet_for_junction(port.port).sim_state.get_edge_listeners(port.edge)
                listener_sets[id(listeners)] = listeners
                continue
            if not is_junction_base(port):
                raise Simulator._invalid_yield(port)
            for member_port in port.get_all_member_junctions(add_self=True):
                if member_port.is_composite():
                    continue
                listeners = sim_context.netlist.get_xnet_for_junction(member_port).sim_state.listeners
                listener_sets[id(listeners)] = listeners
        return tuple(listener_sets.values())

    class Event(object):
        """
        An object that captures all the XNet value changes and callbacks that need to happen at a certain point in time.

        In the Netlist, we have each module assigned a rank. Every non-combinational module is forced to rank 0.
        This means that events flow from rank 0 down to all other ranks. During this flow, we might schedule
        new events for rank-0 elements, but never for others. By processing events in rank-order we can greatly minimize
        the amount of churn in XNet value updates and make the simulation that much faster.
        """
        def __init__(self, when: int, sim_context: 'SimulatorContext'):
            self.value_changes: Dict[XNet, Any] = OrderedDict()
            self.when = when
            self.generator_ranks = sim_context.generator_ranks

            # The generators to be called for each rank. Only contains ranks that have any: usually, that's just a few of them.
            self.generators: Dict[int, Set[Generator]] = {}
            self.compiled_modules: Dict[float, List['CompiledModule']] = {} # The same for compiled modules
            self.current_rank = -1
            self.next_ranks: List[float] = [] # A heap of all the ranks in the two above that are higher than current_rank

        def add_generator(self, generator: Generator) -> None:
            module_rank = self.generator_ranks[generator]
            # Disabling assert for perf reasons...
            #assert module_rank == 0 or module.is_combinational()
            try:
                self.generators[module_rank].add(generator)
            except KeyError:
                generators_in_rank = self.generators[module_rank] = OrderedSet()
                generators_in_rank.add(generator)
                if module_rank > self.current_rank:
                    heappush(self.next_ranks, module_rank)

        def add_compiled_module(self, compiled_module: 'CompiledModule') -> None:
            compiled_module.is_scheduled = True
            rank = compiled_module.rank
            try:
                self.compiled_modules[rank].append(compiled_module)
            except KeyError:
                self.compiled_modules[rank] = [compiled_module]
                heappush(self.next_ranks, rank)

        def add_value_change(self, xnet: XNet, value: Any) -> None:
            self.value_changes[xnet] = value

        def trigger(self, sim_context: 'SimulatorContext', now: int) -> None:
            netlist = sim_context.simulator.netlist
            assert now is not None
            #debug_print(f"========= {now}")

            sim_context.reset_delta()

            for xnet, value in self.value_changes.items():
                xnet.sim_state.set_value(value, now, sim_context.delta)
            self.value_changes = OrderedDict()

            # Sort the generators into two groups: ones that belong to combinational modules and ones that are not.
            # Then, we do the following in a loop:
            # 1. Order combinational generators by their rank in the network
            # 2. Call all the lowest-ranked generators, capturing all their updates and the generators that listen to those updates
            # 3. Execute all updates
            # 4. Sort all listeners into rank-order (or non-combinational listeners to their appropriate container)
            # Exit the loop when no more combinational modules are pending generator-call
            # Now call all remaining generators in the normal way

            while True:
                while self.next_ranks:
                    self.current_rank = heappop(self.next_ranks) # The same rank can come up twice, if it has both kinds of modules
                    compiled_modules = self.compiled_modules.pop(self.current_rank, None)
                    if compiled_modules is not None:
                        # Nothing in the same rank depends on the outputs of these, so they can change right away
                        delta = sim_context.delta + 1
                        for compiled_module in compiled_modules:
                            compiled_module.is_scheduled = False
                            compiled_module.run(now, delta)
                    if self.current_rank not in self.generators:
                        continue
                    # When yielding to generators, it's possible that they re-schedule themselves at 0 time.
                    # That would result in them being re-inserted into the same generators[current_rank] set.
                    # As such, we can't clear the set after-the-fact. We have to remove it before entering the
                    # for loop below. Anything added to this (or a lower) rank from now on is for the next delta.
                    generators_in_rank = self.generators.pop(self.current_rank)
                    for generator in generators_in_rank:
                        #debug_print(f"--- CG: {generator.gi_frame.f_locals['self']}")
                        try:
                            sensitivity_list = generator.send(now)
                            Simulator._process_yield(generator, sensitivity_list, sim_context, now)
                        except StopIteration:
                            # The generator decided not to yield again: don't schedule it and make sure that nothing else wakes it up either
                            Simulator._stop_waiting(generator, sim_context)
                    # The previous loop re-populated value_changes with new things, so let's apply those changes (which will trigger a bunch of listeners, added to the generators)
                    if self.value_changes:
                        for xnet, value in self.value_changes.items():
                            xnet.sim_state.set_value(value, now, sim_context.delta+1)
                        self.value_changes = OrderedDict()
                # What's left are the ones in rank 0, and every other one that yielded 0: these continue in the next delta
                if not self.generators:
                    break
                sim_context.inc_delta()
                if sim_context.simulator.max_deltas is not None and sim_context.delta > sim_context.simulator.max_deltas:
                    raise self._too_many_deltas(sim_context, now)
                self.current_rank = -1
                self.next_ranks = sorted(self.generators.keys()) # A sorted list is a valid heap
            assert len(self.generators) == 0

        def _too_many_deltas(self, sim_context: 'SimulatorContext', now: int) -> SimulationException:
            MAX_NAMES = 10

            def join_names(names: Sequence[str]) -> str:
                return ", ".join(names[:MAX_NAMES]) + (f" and {len(names) - MAX_NAMES} more" if len(names) > MAX_NAMES else "")

            # Nets that have only changed at the beginning don't belong to the loop
            netlist = sim_context.simulator.netlist
            changing_nets = OrderedDict() # Several nets can share the same state
            for xnet in netlist.xnets:
                state = xnet.sim_state
                if state._last_changed == now and state._last_changed_delta > sim_context.delta // 2:
                    changing_nets.setdefault(id(state), xnet)
            if changing_nets:
                reason = f"These nets are still changing: {join_names([xnet.get_diagnostic_name(netlist) for xnet in changing_nets.values()])}."
            else:
                generators = (generator for generators in self.generators.values() for generator in generators)
                names = tuple(OrderedDict.fromkeys(generator.gi_code.co_qualname for generator in generators))
                reason = f"No net is changing anymore, but these still yield 0: {join_names(names)}."
            return SimulationException(
                f"The simulation doesn't get any further than {now}: there were more than {sim_context.simulator.max_deltas} deltas at this time. "
                f"{reason} If this is not an endless loop, set 'max_deltas' to a higher value, or to None for no limit."
            )

    class SimulatorContext(object):
        def __init__(self, simulator: 'Simulator', vcd_stream: Optional[IO], timescale: str):
            from .utils import FQN_DELIMITER

            self.simulator = simulator
            self.vcd_writer = VCDWriter(vcd_stream, timescale=timescale, scope_sep=FQN_DELIMITER) if vcd_stream is not None else None
            self.netlist = simulator.netlist # Cache the netlist object
            self._last_now = None
            self._delta = 0
            self.sensitivity_lists: Dict[Union[int, Tuple[int]], Tuple] = {} # See Simulator._process_yield
            # What each generator yielded last (or _not_constant, if its content could change) and the 'listeners' sets it was added to because of that
            self.waiting_generators: Dict[Generator, Tuple[Any, Tuple[Set[Generator]]]] = {}
            self.generator_ranks: Dict[Generator, int] = {} # The rank of the module each generator belongs to

        def _setup(self) -> None:
            """
            Second phase initialization of simulator context.
            This is needed because we call 'simulate' functions of modules
            here and so we want 'active_context' to be set up properly
            """
            for xnet in self.simulator.netlist.xnets:
                xnet.sim_state = SimXNetState(self, xnet)
            skipped_modules = self._merge_buffered_nets()
            constants = get_constant_values(self.netlist)

            # The key is the clock, its edge, the rank and if the modules need to be initialized
            clocked_modules: Dict[Tuple[SimXNetState, EdgeType, int, bool], List['CompiledClockedModule']] = OrderedDict()

            # Schedule an event to call all 'simulate' methods. This will start the simulation.
            for module in self.simulator.netlist.modules:
                if module in skipped_modules:
                    continue
                compiled_module = compile_module(module, self.netlist, constants, is_optional=not self.simulator.compiled)
                if compiled_module is not None:
                    # Some of the inputs might be constants, that never change
                    self.simulator.current_event.add_compiled_module(compiled_module)
                    continue
                compiled_module = compile_clocked_module(module, self.netlist, constants) if self.simulator.compiled else None
                if compiled_module is not None:
                    clock_state = self.netlist.get_xnet_for_junction(compiled_module.clock_port).sim_state
                    key = (clock_state, compiled_module.edge, self.netlist.rank_map[module], compiled_module.initialize is not None)
                    clocked_modules.setdefault(key, []).append(compiled_module)
                    continue
                # We extract all generators from the 'simulate' methods and run them to the first yield.
                # This means that:
                # - All xnets have a sim value of None
                # - These generators can schedule value-changes to time 0 or otherwise
                # - Most importantly they return their sensitivity list (or delayed schedule time) so we can
                #   put them on the appropriate xnet sensitivity list or event trigger list.
                if hasattr(module, "simulate"):
                    try:
                        generator = module.simulate(self.simulator)
                    except TypeError:
                        generator = module.simulate()

                    from inspect import isgenerator
                    if isgenerator(generator):
                        try:
                            sensitivity_list = generator.send(None)
                        except StopIteration:
                            continue
                        self.generator_ranks[generator] = self.netlist.rank_map[module]
                        Simulator._process_yield(generator, sensitivity_list, self, 0)

            for (clock_state, edge, rank, _), modules in clocked_modules.items():
                generator = self._run_clocked_modules(clock_state, edge, modules)
                self.generator_ranks[generator] = rank
                Simulator._process_yield(generator, generator.send(None), self, 0)

        def _run_clocked_modules(self, clock_state: SimXNetState, edge: EdgeType, modules: Sequence['CompiledClockedModule']) -> Generator:
            """
            Runs all the compiled modules that have the same clock and edge. Waking up each of them would take longer than what most of
            them do. The order doesn't matter: their changes only take effect after all of them are done.
            """
            wait_for = (EdgeTrigger(modules[0].clock_port, edge), )
            functions = tuple(module.run for module in modules)
            if modules[0].initialize is not None:
                # Modules like these run first at time 0, so it takes two rounds for the logic that provides the initial values to settle
                yield 0
                yield 0
                for module in modules:
                    module.initialize()
            while True:
                now = yield wait_for
                if not clock_state.is_edge():
                    continue
                value_changes = self.simulator.current_event.value_changes
                if clock_state.get_last_edge() is edge:
                    for run in functions:
                        run(now, value_changes)
                else:
                    # The clock changed from or to X
                    for module in modules:
                        for xnet in module.output_xnets:
                            value_changes[xnet] = None

        def _merge_buffered_nets(self) -> Set[Module]:
            """
            Elaboration breaks up some nets by inserting a TrivialAdaptor, so that the generated RTL can have different names
            for the pieces. For simulation, these are still a single net: let them share their state. This is not just faster,
            but also makes sure that all the pieces change at the same time. This is important if the net is a clock.

            Returns the buffers that don't need to be simulated because of this.
            """
            from .trivial_adaptor import TrivialAdaptor

            # Buffers can drive other buffers, so start with the ones closest to the source
            rank_map = self.netlist.rank_map
            buffers = sorted((module for module in self.netlist.modules if type(module) is TrivialAdaptor), key=lambda module: rank_map[module])
            merged = set()
            for buffer in buffers:
                if buffer.input_port.is_composite():
                    continue # Members can go in both directions: simulate these as any other module
                output_xnet = self.netlist.get_xnet_for_junction(buffer.output_port)
                output_xnet.sim_state = self.netlist.get_xnet_for_junction(buffer.input_port).sim_state
                merged.add(buffer)
            return merged

        def dump_signals(self, signal_pattern: str = ".", add_unnamed_scopes: bool = False) -> None:
            if self.vcd_writer is None:
                return
            from re import compile
            filter = compile(signal_pattern)
            for xnet in self.simulator.netlist.xnets:
                port = xnet.get_source() #if xnet.get_source() is not None else first(xnet._sinks)
                if port is None:
                    continue
                if not port.is_specialized():
                    continue
                for scope in xnet.scoped_names.keys():
                    module_name = scope._impl.get_fully_qualified_name()
                    if not self.netlist.symbol_table[scope._impl.parent].is_auto_symbol(scope) or add_unnamed_scopes:
                        names_in_scope = xnet.get_names(scope)
                        for name in names_in_scope:
                            if filter.match(name):
                                sim_state = xnet.sim_state
                                if sim_state.vcd_var is not None:
                                    self.vcd_writer.register_alias(module_name, name, sim_state.vcd_var)
                                    continue
                                sim_state.vcd_var = self.vcd_writer.register_var(
                                    scope = module_name,
                                    name = name,
                                    var_type = port.vcd_type,
                                    size = port.get_num_bits()
                                )

        @property
        def now(self) -> int:
            return self.simulator.now

        @property
        def delta(self) -> int:
            return self._delta

        def inc_delta(self) -> None:
            self._delta += 1

        def reset_delta(self) -> None:
            self._delta = 0

        def schedule_generator(self, generator: Generator, when: Optional[int] = None) -> None:
            """
            Called by Event.trigger (through Simulator._process_yield) to re-schedule generator calls
            """
            if when is None or when == self.simulator.now:
                self.simulator.current_event.add_generator(generator)
            else:
                self.simulator._get_event(when).add_generator(generator)

        def schedule_value_change(self, xnet: XNet, value: Any, when: Optional[int] = None) -> None:
            """
            Called by generators or modules to initiate value changes
            """
            if when is None or when == self.simulator.now:
                self.simulator.current_event.add_value_change(xnet, value)
            else:
                self.simulator._get_event(when).add_value_change(xnet, value)

        def tick(self) -> None:
            #print(f"== SIM: tick at {self.now}")
            self.simulator.current_event = self.simulator.timeline.pop(0)
            assert self.now != self._last_now
            self._last_now = self.now
            now = self.now
            self.simulator.current_event.trigger(self, now)

        @profile
        def simulate(self, end_time: Optional[int] = None) -> int:
            while len(self.simulator.timeline) > 0 and (end_time is None or self.simulator.now < end_time):
                self.tick()
                if self.vcd_writer is not None:
                    self.vcd_writer.flush()
            return self.now

        def _done(self):
            # It's very annoying that simulation asserts clear up the simulation state before raising the exception.
            # So for now, keep xnet.sim_state around
            if self.vcd_writer is not None:
                # All value changes are already recorded. What's missing is the end of the simulation, if nothing changed at that time.
                self.vcd_writer.close(self.now)

    def __init__(self, netlist: Netlist, vcd_file: Union[IO, str, Path, Literal[False]], timescale='1ns', compiled: bool = True, max_deltas: Optional[int] = 10000):
        self.timeline: List['Simulator.Event'] = []
        self.current_event: Optional[Simulator.Event] = None

        self.vcd_file = vcd_file if vcd_file is not False else None # No waveform
        self.timescale = timescale
        self.compiled = compiled # See sim_compiler.py
        self.max_deltas = max_deltas # None, if there's no limit
        self.context = None
        self.top_level = netlist.top_level
        self.netlist = netlist

    def __enter__(self):
        assert self.context is None
        assert self.top_level._impl.netlist.simulator_context is None, "Can't start multiple simulations on a single netlist"
        if isinstance(self.vcd_file, (str, Path)):
            self.vcd_stream = open(str(self.vcd_file), "w")
        else:
            self.vcd_stream = self.vcd_file
        self.context = Simulator.SimulatorContext(self, self.vcd_stream, self.timescale)
        self.top_level._impl.netlist.simulator_context = self.context
        Context.push(Context.simulation)
        # We put the top module back to the Module.Context stack as well. That way, anyone knows what the top level is and can query it.
        # This is particularly important to get to the active context (simulation that is) in cases where we have no idea, where in the
        # hierarchy we sit.
        self.module_context = Module.Context(self.top_level._impl)
        self.module_context.__enter__()

        self.current_event = self._get_event(0)
        try:
            self.context._setup()
        except BaseException as ex:
            # This already runs all the 'simulate' methods up to their first 'yield', so user code can fail here.
            # Python doesn't call __exit__ in this case, but we must not stay in simulation context.
            self.__exit__(type(ex), ex, ex.__traceback__)
            raise
        return self.context

    def __exit__(self, exception_type, exception_value, traceback):
        try:
            self.context._done()
        finally:
            if self.vcd_stream is not self.vcd_file:
                self.vcd_stream.close() # We've opened it, we have to close it
        self.context = None
        self.top_level._impl.netlist.simulator_context = None
        self.module_context.__exit__(exception_type, exception_value, traceback)
        self.module_context = None
        old_context = Context.pop()
        assert old_context == Context.simulation
        self.current_event = None

    #TODO: test if we can safely enter and exit a simulator multiple times

    @property
    def now(self) -> int:
        if self.current_event is None:
            return 0
        return self.current_event.when

    @property
    def delta(self) -> int:
        return self.context.delta

    def _get_event(self, when: Optional[int] = None) -> 'Simulator.Event':
        if when is None:
            when = self.now
        insert_idx = len(self.timeline)
        # TODO: since it's an ordered list, bisection could be used for an O(log(n)) complexity search
        for idx, entry in enumerate(self.timeline):
            if entry.when == when:
                return entry
            if entry.when > when:
                insert_idx = idx
                break
        # The exact time doesn't exist in the timeline yet, create a new entry...
        ret_val = Simulator.Event(when, self.context)
        self.timeline.insert(insert_idx, ret_val)
        return ret_val

    def log(self, *args, **kwargs):
        prefix = f"{self.now}:{self.delta}"
        print(f"{prefix:>7} ", end="")
        print(*args, **kwargs)

    def sim_assert(self, condition, *args, **kwargs):
        if not condition:
            prefix = f"{self.now}:{self.delta}"
            print(f"{prefix:>7} ASSERT FAILED ", end="")
            from io import StringIO
            msg = StringIO()
            print(*args, **kwargs, file=msg, end="")
            msg = msg.getvalue()
            print(msg)
            raise_for_caller(SimulationException() if msg == "" else SimulationException(msg))

    def sim_check_cond(self, condition, *args, **kwargs):
        if not condition:
            prefix = f"{self.now}:{self.delta}"
            print(f"{prefix:>7} CONDITION CHECK FAILED ", end="")
            from io import StringIO
            msg = StringIO()
            print(*args, **kwargs, file=msg, end="")
            msg = msg.getvalue()
            print(msg)


# Some utility functions to fish out the simulator object from a net or a module
def get_simulator(obj) -> Simulator:
    if is_junction_base(obj):
        obj = obj.get_parent_module()
    # Let's try it as a module and hope for the best
    return obj._impl.netlist.simulator_context.simulator


    """
    ================================= preparation =================================
    Step 0:
        We need to elaborate (call bodies) to generate and *freeze* the netlist
    Step 1:
        Identify and allocate simulator state for all ports
    Step 2:
        For each port, look at the 'inner_aliases' and 'outer_aliases' and generate FQNs for them. This could be as simple as:
        - Making them unique within the hierarchy
        - Prepend the hierarchy FQN to them
    Step 3:
        Walk the netlist from sink to source and build notification lists.
        These lists will splinter on sub-sources, but should keep snow-balling, until they reach a terminal source, that is one with no sink.
        This terminal source will have the notification list of all ports that in some shape or form sink the value attached to it
        During this walk, we can also build a list of the terminal sources.
        Also during this walk, link up all non-terminal ports with their terminal sources, so their 'value' can be easily obtained from the terminal ports.
    Step 4:
        Set initial value on at minimum all terminal sources. This would normally have the impact of having an event scheduled for all terminal ports for a state-change.
        This event scheduling is probably not what we need, so it needs to be squashed
    Step 5:
        For all 'things' that registered an autonomous trigger (these would be all the 'initial' blocks in Verilog), call them. This would result in the first population
        of signal-change events pushed into the timeline (such as reset going active, maybe other initial values). It would also result in the first in-the-future
        events to be pushed into the timeline for all the 'yield' calls. This is how for example clocks would get generated
    ================================= SIMULATION LOOP =================================
    Simulation has two main steps: signal propagation and action activation
    Step 1:
        Take all the events off of the first entry of the timeline. This action updates 'now' as well, if it changes.
    Step 2:
        Look through all the events and call all their 'trigger' method.
        a. For 'GeneratorEvent's this will cause their associated 'yields' being called, that is all expired yields will be called back.
           This action will result in either more PortValueChangeEvents or more GeneratorEvents being put into the timeline.
        b. For 'PortValueChangeEvents', this will cause their associated terminal sources to assume their new value and all the 'sensitive' modules being
           put into the current_action_collector set.
        c. For 'ModuleActionEvents', this will cause the associated modules' 'simulate' method being called.
           This in turn will (potentially) result in a bunch of new 'PortValueChangeEvent's being pushed into the timeline.
    Step 3:
        If there are any new actions (current_action_collector is not empty), schedule that event to the next delta. This is to say that
        PortValueChange events cause a ModuleActionEvent in the next delta time-step.
    PROBLEMS:
        point 2b and 2c nicely ping-pong between them, which is what you want to present a consistent view of the world. However point 2a can ruin that:
        generator events, if ever get mixed up with PortValueChangeEvents in the same time-step, they will generate off-beat port value changes and consequently
        off-beat module updates.
        The solution to that is that, during the call-back to yields (next() calls) we don't register the next event immediately, instead, we throw it in the current_action_collector.
        That guarantees that test-bench actions and module actions happen in the same beat.
    """
