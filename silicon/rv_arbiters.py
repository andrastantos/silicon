from typing import List, Dict, Optional, Sequence, Tuple
from .module import GenericModule, Module,has_port
from .port import JunctionBase, Input, Output, Wire, Port
from .net_type import NetType
from .auto_input import ClkPort, RstPort
from .primitives import Select, Reg, SelectFirst, concat
from .exceptions import SyntaxErrorException, InvalidPortError
from .rv_interface import ReadyValid
from .rv_buffers import Fifo
from .number import Number, logic, Unsigned
from .composite import GenericMember
from collections import OrderedDict
from dataclasses import dataclass
from .sim_asserts import AssertOnPosClk
from .utils import ScopedAttr
from .arbiters import FixedPriorityArbiter, StickyFixedPriorityArbiter, RoundRobinArbiter, ArbiterGrantEncoding

"""
A rather generic arbiter.

For now, it's a fixed priority arbiter, where arbitration order is given
in the 'arbitration_order' member variable. This is a list of strings, which
are the port prefixes in decreasing priority (i.e. first element is the highest
priority).
"""

class GenericRVArbiter(GenericModule):
    clk = ClkPort()
    rst = RstPort()

    @dataclass
    class PortDesc(object):
        req: JunctionBase
        rsp: JunctionBase
        priority: int = None

    class ClientDesc(object):
        def __init__(self, parent: 'GenericRVArbiter', base_name, priority):
            self.base_name = base_name
            self.priority = priority
            self.parent = parent
            # Create the ports (through calling create_named_port_callback eventually)
            self.request = getattr(parent, f"{base_name}_request")
            self.response = getattr(parent, f"{base_name}_response")



    output_request = Output()
    output_response = Input()
    grant = Output()

    def construct(self, request_if, response_if, max_outstanding_responses, arbitration_algorithm):
        if type(max_outstanding_responses) is not int or max_outstanding_responses < 1:
            raise SyntaxErrorException(f"The number of outstanding responses must be a positive integer. It is {max_outstanding_responses}")
        self.request_if = request_if
        self.response_if = response_if
        # See if response port supports back-pressure
        self.response_has_back_pressure = "ready" in self.response_if.get_members()
        self.arbitration_algorithm = arbitration_algorithm

        self.output_request.set_net_type(self.request_if)
        self.output_response.set_net_type(self.response_if)
        self.max_outstanding_responses = max_outstanding_responses
        self.in_get_client = False

        # Request/response ports are dynamically created using the 'get_client'
        # method below. That in turn will create a 'client' class that will
        # contain a reference to the appropriate '_request' and '_response' ports.
        self.clients: Dict[str, 'GenericRVArbiter.ClientDesc'] = OrderedDict()

    def get_client(self, base_name, priority):
        if base_name == "output":
            raise SyntaxErrorException(f"Can't create client port named 'output'. That is a reserved name.")
        with ScopedAttr(self, "in_get_client", True):
            if base_name in self.clients:
                client = self.clients[base_name]
                if priority != client.priority and priority is not None:
                    raise SyntaxErrorException(f"Client {base_name} already has a different priority assigned to it")
                if client.priority is None:
                    client.priority = priority
                return client
            client = GenericRVArbiter.ClientDesc(self, base_name, priority)
            self.clients[base_name] = client
            return client

    def create_named_port_callback(self, name: str, net_type: Optional[NetType] = None) -> Optional[Port]:
        """
        Called from the framework when unknown ports are accessed. This allows for dynamic port creation, though the default is to do nothing.
        Port creation should be as restrictive as possible and for any non-supported name, return None.
        This allows for regular attribute creation for non-port attributes.
        NOTE: create_named_port_callback should return the created port object instead of directly adding it to self
        """
        if not self.in_get_client:
            raise InvalidPortError()

        if name.endswith("_request"):
            if net_type is not None and net_type is not self.request_if:
                raise SyntaxErrorException("Net type '{net_type}' is not valid for port '{name}'")
            port = Input(self.request_if)
            return port
        if name.endswith("_response"):
            if net_type is not None and net_type is not self.response_if:
                raise SyntaxErrorException("Net type '{net_type}' is not valid for port '{name}'")
            port = Output(self.response_if)
            return port

        raise InvalidPortError()

    def body(self):
        if len(self.clients) == 0:
            raise SyntaxErrorException("The arbiter has no clients. Use 'get_client' to add them")
        for client in self.clients.values():
            if client.priority is None:
                raise SyntaxErrorException(f"Client {client.base_name} has no priority assigned to it")

        ordered_clients = sorted(self.clients.values(), key=lambda x: x.priority, reverse=False)
        arbitration_order = [client.base_name for client in ordered_clients]

        SelectorType = Number(min_val=0, max_val=len(self.clients)-1)
        SelectorFifoIf = type(f"SelectorFifoIf_{self.max_outstanding_responses}", (ReadyValid,), {})
        SelectorFifoIf.add_member("data", SelectorType)

        # Create a FIFO for the replies
        selector_fifo_output = Wire(SelectorFifoIf)
        selector_fifo_input = Wire(SelectorFifoIf)
        selector_fifo_output <<= Fifo(depth=self.max_outstanding_responses)(selector_fifo_input)

        # A Fifo with a depth of 1 can accept an item while the previous one is leaving. That would make 'valid' of the request depend on
        # 'ready' of the responses.
        can_request = selector_fifo_input.ready if self.max_outstanding_responses > 1 else ~selector_fifo_output.valid

        response_port = Wire(SelectorType)

        binary_requestors = Wire(Unsigned(len(self.clients)))
        binary_requestor_indices = {}
        for idx, (name, client) in enumerate(self.clients.items()):
            binary_requestors[idx] <<= client.request.valid
            binary_requestor_indices[name] = idx
        # It seems there should be an easier way to create binary_arbitration_order.
        # However, there's no guarantee that priorities are actually compacted by
        # the user; something that the underlying arbiter depends upon. Given that,
        # and the fact that you probably won't have hundreds of hundreds of clients,
        # I think this is sufficient, if clunky for now.
        binary_arbitration_order = []
        for client_name in arbitration_order:
            binary_arbitration_order.append(binary_requestor_indices[client_name])

        arbiter_logic = self.arbitration_algorithm(arbitration_order=binary_arbitration_order, grant_encoding=ArbiterGrantEncoding.binary)
        selected_port = arbiter_logic(binary_requestors)
        self.grant <<= selected_port

        request_progress = self.output_request.ready & self.output_request.valid & can_request
        response_progress = self.output_response.ready & self.output_response.valid if self.response_has_back_pressure else self.output_response.valid

        if has_port(arbiter_logic, "advance"):
            arbiter_logic.advance <<= request_progress

        selector_fifo_input.data <<= selected_port
        response_port <<= selector_fifo_output.data
        selector_fifo_output.ready <<= response_progress

        # Create request mux
        req_selectors = OrderedDict() # Contains a lists for each member
        req_distributors = OrderedDict() # Same for reversed members
        for output_member in self.output_request.get_leaf_member_junctions(reversed=False): req_selectors[output_member] = []
        for output_member in self.output_request.get_leaf_member_junctions(reversed=True): req_distributors[output_member] = []

        req_ready_port = self.output_request.ready
        req_valid_port = self.output_request.valid
        for client in self.clients.values():
            req_port = client.request
            for req_selector, member in zip(req_selectors.values(), req_port.get_leaf_member_junctions(reversed=False)):
                req_selector.append(member)

            for req_distributor, member in zip(req_distributors.values(), req_port.get_leaf_member_junctions(reversed=True)):
                req_distributor.append(member)

        for output_member, req_selector in req_selectors.items():
            if output_member is req_valid_port:
                output_member <<= Select(selected_port, *req_selector) & can_request
                fifo_valid = Select(selected_port, *req_selector) & self.output_request.ready
                selector_fifo_input.valid <<= fifo_valid if self.max_outstanding_responses > 1 else fifo_valid & can_request
            else:
                output_member <<= Select(selected_port, *req_selector)

        for output_member, req_distributor in req_distributors.items():
            if output_member is req_ready_port:
                for idx, req_wire in enumerate(req_distributor):
                    req_wire <<= Select(selected_port == idx, 0, output_member & can_request)
            else:
                for idx, req_wire in enumerate(req_distributor):
                    req_wire <<= Select(selected_port == idx, 0, output_member)

        # Create response mux
        # NOTE: This *IS* a reference to the wire object. We will use it later
        #       to find the one reveresed port that needs a 'Select' statement.
        #       All others are just pass-through
        rsp_valid_port = self.output_response.valid
        rsp_distributors = OrderedDict() # Contains a list of lists for each member
        rsp_selectors = OrderedDict() # Same for reversed members
        for output_member in self.output_response.get_leaf_member_junctions(reversed=False): rsp_distributors[output_member] = []
        for output_member in self.output_response.get_leaf_member_junctions(reversed=True): rsp_selectors[output_member] = []

        for client in self.clients.values():
            rsp_port = client.response
            for rsp_distributor, member in zip(rsp_distributors.values(), rsp_port.get_leaf_member_junctions(reversed=False)):
                rsp_distributor.append(member)

            for rsp_selector, member in zip(rsp_selectors.values(), rsp_port.get_leaf_member_junctions(reversed=True)):
                rsp_selector.append(member)

        for output_member, rsp_distributor in rsp_distributors.items():
            for idx, rsp_wire in enumerate(rsp_distributor):
                if output_member is rsp_valid_port:
                    rsp_wire <<= Select((response_port == idx) & selector_fifo_output.valid, 0, output_member)
                else:
                    rsp_wire <<= output_member

        for output_member, rsp_selector in rsp_selectors.items():
            output_member <<= Select(response_port, *rsp_selector)

        # Clean up the namespace
        del can_request
        del fifo_valid

        # Make sure the response fifo is never empty if we do get a response
        AssertOnPosClk(selector_fifo_output.valid | ~self.output_response.valid, "Response FIFO is empty while response is received")

class FixedPriorityRVArbiter(GenericRVArbiter):
    def construct(self, request_if, response_if, max_outstanding_responses):
        return super().construct(request_if, response_if, max_outstanding_responses, FixedPriorityArbiter)

class StickyFixedPriorityRVArbiter(GenericRVArbiter):
    def construct(self, request_if, response_if, max_outstanding_responses):
        return super().construct(request_if, response_if, max_outstanding_responses, StickyFixedPriorityArbiter)

class RoundRobinRVArbiter(GenericRVArbiter):
    def construct(self, request_if, response_if, max_outstanding_responses):
        return super().construct(request_if, response_if, max_outstanding_responses, RoundRobinArbiter)

class RVMerge(GenericModule):
    """
    Merges any number of ready/valid streams of the same type into one.

    'arbiter' decides which stream is next, if several of them have something to send: FixedPriorityArbiter, RoundRobinArbiter or
    StickyFixedPriorityArbiter. The first input is the most important one for those that have priorities.

    The inputs can be connected by position, or by any name that starts with 'input_'. There's no delay, and an item stays on the output
    until it's taken.

    'grant' is the index of the stream that the item on the output comes from, starting with 0 for the first input.

    For requests that need a response, use one of the RV arbiters instead.
    """
    clk = ClkPort()
    rst = RstPort()
    output_port = Output()
    grant = Output(keyword_only=True)

    def construct(self, arbiter: type = FixedPriorityArbiter) -> None:
        self.arbiter_type = arbiter
        self.streams: List[Port] = []

    def create_named_port_callback(self, name: str, net_type: Optional[NetType] = None) -> Optional[Port]:
        if not name.startswith("input_"):
            raise InvalidPortError()
        port = Input(net_type)
        self.streams.append(port)
        return port

    def create_positional_port_callback(self, idx: int, net_type: Optional[NetType] = None) -> Tuple[str, Port]:
        name = f"input_{idx}"
        return name, self.create_named_port_callback(name, net_type)

    def body(self) -> None:
        if len(self.streams) == 0:
            raise SyntaxErrorException("RVMerge needs at least one input")
        stream_type = self.streams[0].get_net_type()
        for stream in self.streams:
            if stream.get_net_type() is not stream_type:
                raise SyntaxErrorException(f"All inputs of RVMerge must have the same type. There's {stream_type.__name__} and {stream.get_net_type().__name__}")
            if not (isinstance(stream_type, type) and issubclass(stream_type, ReadyValid)):
                raise SyntaxErrorException(f"RVMerge only works with ReadyValid streams, not with {stream_type.__name__}")
        self.output_port.set_net_type(stream_type)

        if len(self.streams) == 1:
            self.output_port <<= self.streams[0]
            self.grant <<= 0
            return

        requestors = Wire(Unsigned(len(self.streams)))
        requestors <<= concat(*(stream.valid for stream in reversed(self.streams)))
        self.arbiter = self.arbiter_type(arbitration_order=tuple(range(len(self.streams))), grant_encoding=ArbiterGrantEncoding.binary)
        self.arbiter.requestors <<= requestors
        if has_port(self.arbiter, "advance"):
            self.arbiter.advance <<= self.output_port.valid & self.output_port.ready
        selected = self.arbiter.grant
        self.grant <<= selected

        self.output_port.valid <<= Select(selected, *(stream.valid for stream in self.streams))
        for idx, stream in enumerate(self.streams):
            stream.ready <<= self.output_port.ready & (selected == idx)

        data_type = self.output_port.get_data_member_type()
        if len(data_type.get_members()) > 0:
            data = Wire(data_type)
            data <<= Select(selected, *(stream.get_data_members() for stream in self.streams))
            self.output_port.set_data_members(data)

        # Clean up the namespace
        del stream
        del selected
