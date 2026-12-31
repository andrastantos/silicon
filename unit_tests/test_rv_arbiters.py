#!/usr/bin/python3
from random import randint, random, Random
import sys
from pathlib import Path
sys.path.append(str(Path(__file__).parent / ".."))

from typing import *

from silicon import *
from test_utils import *

import inspect
import pytest

class Request(ReadyValid):
    data = Unsigned(16)


class Response(ReadyValid):
    data = Unsigned(16)

responses = []
requests = []

class ReqGenerator(RvSimSource):
    def construct(self, top_byte: int, expectation_queue, max_wait_state: int = 5):
        super().construct(Request, None, max_wait_state)
        self.cnt = -1
        self.top_byte = top_byte
        self.expected_responses = expectation_queue

    def generator(self, is_reset, simulator: Simulator):
        if is_reset:
            return None
        self.cnt += 1
        if self.cnt == 256:
            self.cnt = 0
        val = self.cnt + (self.top_byte << 8)
        requests.append(val)
        self.expected_responses.append(val)
        return val

class ReqChecker(RvSimSink):
    def construct(self, max_wait_state: int = 5):
        super().construct(None, max_wait_state)
    def checker(self, value, simulator: Simulator):
        data = int(value.data)
        simulator.sim_assert(data in requests)
        requests.remove(data)
        responses.append(data)

class RspGenerator(RvSimSource):
    def construct(self, max_wait_state: int = 5):
        super().construct(Response, None, max_wait_state)
        self.cnt = -1
    def generator(self, is_reset, simulator):
        if is_reset:
            return None
        if len(responses) == 0:
            raise RvSimSource.RetryLater
        rsp = responses[0]
        responses.pop(0)
        return rsp

class RspChecker(RvSimSink):
    def construct(self, top_byte: int, expectation_queue, max_wait_state: int = 5):
        super().construct(None, max_wait_state)
        self.cnt = -1
        self.top_byte = top_byte
        self.expected_responses = expectation_queue

    def checker(self, value, simulator: Simulator):
        simulator.sim_assert(value.data == self.expected_responses[0])
        self.expected_responses.pop(0)


#@pytest.fixture(scope="module")
#def mode():
#    return ["sim", "rtl"]
#
#@pytest.fixture(scope="module")
#def arbitration_algorithm():
#    return [FixedPriorityArbiter, StickyFixedPriorityArbiter]


#@pytest.mark.skip(reason="Test is under development")
@pytest.mark.parametrize("mode", ("sim","rtl"))
@pytest.mark.parametrize("arbitration_algorithm", (FixedPriorityArbiter, StickyFixedPriorityArbiter, RoundRobinArbiter))
def test_arbiter(mode: str, arbitration_algorithm):

    def create_arbiter():
        return GenericRVArbiter(request_if=Request, response_if=Response, max_outstanding_responses=10, arbitration_algorithm=arbitration_algorithm)
    class sim_top(Module):
        clk = ClkPort()
        rst = RstPort()

        def body(self):
            self.req1 = Wire(Request)
            self.rsp1 = Wire(Response)
            self.req2 = Wire(Request)
            self.rsp2 = Wire(Response)
            self.req3 = Wire(Request)
            self.rsp3 = Wire(Response)
            self.req4 = Wire(Request)
            self.rsp4 = Wire(Response)

            self.out_req = Wire(Request)
            self.out_rsp = Wire(Response)


            self.expectation_queue1 = []
            self.req1_gen = ReqGenerator(top_byte=0x11, expectation_queue=self.expectation_queue1)
            self.req1_chk = RspChecker(top_byte=0x11, expectation_queue=self.expectation_queue1)

            self.expectation_queue2 = []
            self.req2_gen = ReqGenerator(top_byte=0x22, expectation_queue=self.expectation_queue2)
            self.req2_chk = RspChecker(top_byte=0x22, expectation_queue=self.expectation_queue2)

            self.expectation_queue3 = []
            self.req3_gen = ReqGenerator(top_byte=0x33, expectation_queue=self.expectation_queue3)
            self.req3_chk = RspChecker(top_byte=0x33, expectation_queue=self.expectation_queue3)

            self.expectation_queue4 = []
            self.req4_gen = ReqGenerator(top_byte=0x44, expectation_queue=self.expectation_queue4)
            self.req4_chk = RspChecker(top_byte=0x44, expectation_queue=self.expectation_queue4)

            self.out_chk = ReqChecker()
            self.out_gen = RspGenerator()

            self.req1 <<= self.req1_gen.output_port
            self.req1_chk.input_port <<= self.rsp1
            self.req2 <<= self.req2_gen.output_port
            self.req2_chk.input_port <<= self.rsp2
            self.req3 <<= self.req3_gen.output_port
            self.req3_chk.input_port <<= self.rsp3
            self.req4 <<= self.req4_gen.output_port
            self.req4_chk.input_port <<= self.rsp4

            dut = create_arbiter()
            dut.get_client("req1", 0).request <<= self.req1
            self.rsp1 <<= dut.get_client("req1", None).response
            dut.get_client("req2", 1).request <<= self.req2
            self.rsp2 <<= dut.get_client("req2", None).response
            dut.get_client("req3", 4).request <<= self.req3
            self.rsp3 <<= dut.get_client("req3", None).response
            dut.get_client("req4", 3).request <<= self.req4
            self.rsp4 <<= dut.get_client("req4", None).response
            self.out_req <<= dut.output_request
            dut.output_response <<= self.out_rsp

            self.out_chk.input_port <<= self.out_req
            self.out_rsp <<= self.out_gen.output_port

        def simulate(self) -> TSimEvent:
            global requests, responses

            requests.clear()
            responses.clear()

            def clk() -> TSimEvent:
                yield 10
                self.clk <<= ~self.clk & self.clk
                yield 10
                self.clk <<= ~self.clk
                yield 0

            print("Simulation started")

            self.rst <<= 1
            self.clk <<= 1
            yield 10
            for i in range(5):
                yield from clk()
            self.rst <<= 0
            for i in range(500):
                yield from clk()
            now = yield 10
            print(f"Done at {now}")

    class rtl_top(Module):
        clk = ClkPort()
        rst = RstPort()

        req1 = Input(Request)
        rsp1 = Output(Response)
        req2 = Input(Request)
        rsp2 = Output(Response)
        req3 = Input(Request)
        rsp3 = Output(Response)
        req4 = Input(Request)
        rsp4 = Output(Response)

        out_req = Output(Request)
        out_rsp = Input(Response)

        def body(self):
            dut = create_arbiter()
            dut.get_client("req1", 1).request <<= self.req1
            self.rsp1 <<= dut.get_client("req1", None).response
            dut.get_client("req2", 0).request <<= self.req2
            self.rsp2 <<= dut.get_client("req2", None).response
            dut.get_client("req3", 4).request <<= self.req3
            self.rsp3 <<= dut.get_client("req3", None).response
            dut.get_client("req4", 3).request <<= self.req4
            self.rsp4 <<= dut.get_client("req4", None).response
            self.out_req <<= dut.output_request
            dut.output_response <<= self.out_rsp

    test_name = f"{inspect.currentframe().f_code.co_name.lower()}_{decammelize_name(arbitration_algorithm.__name__)}"
    if mode == "rtl":
        test.rtl_generation(rtl_top, test_name=test_name)
    else:
        test.simulation(sim_top, test_name=test_name)

@pytest.mark.parametrize("arbiter", (FixedPriorityRVArbiter, StickyFixedPriorityRVArbiter, RoundRobinRVArbiter))
@pytest.mark.parametrize("first", (0, 1))
def test_waiting_request_stays(arbiter, first):
    """A request on the output stays there until it's taken, even if another one arrives in the meantime"""
    class top(Module):
        clk = ClkPort()
        rst = RstPort()
        request_0 = Input(Request)
        request_1 = Input(Request)
        response_0 = Output(Response)
        response_1 = Output(Response)
        output_request = Output(Request)
        output_response = Input(Response)

        def body(self):
            self.dut = arbiter(Request, Response, 4)
            self.dut.get_client("client_0", 0).request <<= self.request_0
            self.dut.get_client("client_1", 1).request <<= self.request_1
            self.response_0 <<= self.dut.get_client("client_0", 0).response
            self.response_1 <<= self.dut.get_client("client_1", 1).response
            self.output_request <<= self.dut.output_request
            self.dut.output_response <<= self.output_response

        def simulate(self):
            def clock():
                yield 5
                self.clk <<= 1
                yield 5
                self.clk <<= 0
                yield 1
            requests = (self.request_0, self.request_1)
            for idx, request in enumerate(requests):
                request.valid <<= 0
                request.data <<= 100 + idx
            self.response_0.ready <<= 1
            self.response_1.ready <<= 1
            self.output_request.ready <<= 0
            self.output_response.valid <<= 0
            self.output_response.data <<= 0
            self.clk <<= 0
            self.rst <<= 1
            yield from clock()
            yield from clock()
            self.rst <<= 0
            requests[first].valid <<= 1
            for cycle in range(6):
                if cycle == 2:
                    requests[1 - first].valid <<= 1
                yield 1
                assert (self.output_request.valid.sim_value, self.output_request.data.sim_value) == (1, 100 + first), f"cycle {cycle}"
                assert (self.request_0.ready.sim_value, self.request_1.ready.sim_value) == (0, 0)
                yield from clock()
            self.output_request.ready <<= 1
            yield 1
            assert self.output_request.data.sim_value == 100 + first
            assert (requests[first].ready.sim_value, requests[1 - first].ready.sim_value) == (1, 0)
            yield from clock()
            requests[first].valid <<= 0
            yield 1
            assert (self.output_request.valid.sim_value, self.output_request.data.sim_value) == (1, 101 - first)
    Build.simulation(top, False)

@pytest.mark.parametrize("arbiter", (FixedPriorityRVArbiter, StickyFixedPriorityRVArbiter, RoundRobinRVArbiter))
@pytest.mark.parametrize("max_requests", (1, 2, 4))
def test_arbiter_contract(arbiter, max_requests):
    """
    Random traffic, with these checks in every cycle:
    - no 'valid' (or the data next to it) depends on any 'ready', not even on the one of another stream;
    - they don't change while they are waiting;
    - the requests come out in order, and the responses go to where the request came from.
    """
    class top(Module):
        clk = ClkPort()
        rst = RstPort()
        request_0 = Input(Request)
        request_1 = Input(Request)
        output_response = Input(Response)
        output_request = Output(Request)
        response_0 = Output(Response)
        response_1 = Output(Response)

        def body(self):
            self.dut = arbiter(Request, Response, max_requests)
            self.dut.get_client("client_0", 0).request <<= self.request_0
            self.dut.get_client("client_1", 1).request <<= self.request_1
            self.response_0 <<= self.dut.get_client("client_0", 0).response
            self.response_1 <<= self.dut.get_client("client_1", 1).response
            self.output_request <<= self.dut.output_request
            self.dut.output_response <<= self.output_response

        def simulate(self):
            rnd = Random(1)
            inputs = (self.request_0, self.request_1, self.output_response)
            outputs = (self.output_request, self.response_0, self.response_1)
            def get_outputs():
                return tuple((output.valid.sim_value, output.data.sim_value if output.valid.sim_value else None) for output in outputs)
            self.clk <<= 0
            self.rst <<= 1
            for port in inputs:
                port.valid <<= 0
                port.data <<= 0
            for port in outputs:
                port.ready <<= 0
            yield 5
            self.clk <<= 1
            yield 5
            self.clk <<= 0
            self.rst <<= 0

            next_requests = [0, 1000]
            waiting_requests = [False, False]
            expected_responses = []
            response_waits = False
            pending = [None] * 3
            count = [0] * 3
            for cycle in range(600):
                sink_waits = cycle >= 300 # Sinks are allowed to wait for 'valid'
                for idx in range(2):
                    waiting_requests[idx] |= rnd.random() < 0.5
                    inputs[idx].valid <<= int(waiting_requests[idx])
                    inputs[idx].data <<= next_requests[idx]
                response_waits |= len(expected_responses) > 0 and rnd.random() < 0.6
                self.output_response.valid <<= int(response_waits)
                self.output_response.data <<= expected_responses[0] if response_waits else 0
                for output in outputs:
                    output.ready <<= 0
                yield 1
                values = get_outputs()
                for output in outputs:
                    output.ready <<= 1
                    yield 1
                    assert get_outputs() == values, f"cycle {cycle}: an output depends on ready"
                    output.ready <<= 0
                ready = [int(rnd.random() < 0.5 and (not sink_waits or bool(value[0]))) for value in values]
                for output, output_ready in zip(outputs, ready):
                    output.ready <<= output_ready
                yield 1
                assert get_outputs() == values
                for idx, value in enumerate(values):
                    assert pending[idx] in (None, value), f"cycle {cycle}: output {idx} changed while waiting"
                    pending[idx] = value if value[0] and not ready[idx] else None
                    count[idx] += value[0] & ready[idx]
                if response_waits:
                    assert values[1 + expected_responses[0] // 1000] == (1, expected_responses[0])
                    if self.output_response.ready.sim_value:
                        expected_responses.pop(0)
                        response_waits = False
                accepted = [idx for idx in range(2) if waiting_requests[idx] and inputs[idx].ready.sim_value]
                if values[0][0] and ready[0]:
                    assert accepted == [values[0][1] // 1000] and values[0][1] == next_requests[accepted[0]]
                    expected_responses.append(values[0][1])
                    next_requests[accepted[0]] += 1
                    waiting_requests[accepted[0]] = False
                else:
                    assert accepted == []
                assert len(expected_responses) <= max_requests
                yield 1
                self.clk <<= 1
                yield 5
                self.clk <<= 0
            assert min(count) > 10 and count[0] - sum(count[1:]) <= max_requests
    Build.simulation(top, False)

@pytest.mark.parametrize("arbiter", (FixedPriorityRVArbiter, StickyFixedPriorityRVArbiter, RoundRobinRVArbiter))
@pytest.mark.parametrize("max_requests", (1, 3))
def test_single_client(arbiter, max_requests):
    """There's nothing to decide, but the number of outstanding requests is still limited"""
    class top(Module):
        clk = ClkPort()
        rst = RstPort()
        request = Input(Request)
        response = Output(Response)
        output_request = Output(Request)
        output_response = Input(Response)
        def body(self):
            self.dut = arbiter(Request, Response, max_requests)
            client = self.dut.get_client("client", 0)
            client.request <<= self.request
            self.response <<= client.response
            self.output_request <<= self.dut.output_request
            self.dut.output_response <<= self.output_response
        def simulate(self):
            def clock():
                yield 5
                self.clk <<= 1
                yield 5
                self.clk <<= 0
                yield 1
            self.clk <<= 0
            self.rst <<= 1
            self.request.valid <<= 0
            self.request.data <<= 0
            self.output_response.valid <<= 0
            self.output_response.data <<= 0
            self.output_request.ready <<= 1
            self.response.ready <<= 1
            yield from clock()
            self.rst <<= 0
            self.request.valid <<= 1
            for idx in range(max_requests):
                self.request.data <<= idx
                yield 1
                assert (self.output_request.valid.sim_value, self.output_request.data.sim_value, self.request.ready.sim_value) == (1, idx, 1)
                yield from clock()
            assert (self.output_request.valid.sim_value, self.request.ready.sim_value) == (0, 0)
            self.request.valid <<= 0
            self.output_response.valid <<= 1
            for idx in range(max_requests):
                self.output_response.data <<= 100 + idx
                yield 1
                assert (self.response.valid.sim_value, self.response.data.sim_value, self.output_response.ready.sim_value) == (1, 100 + idx, 1)
                yield from clock()
            self.output_response.valid <<= 0
            self.request.valid <<= 1
            yield 1
            assert (self.output_request.valid.sim_value, self.request.ready.sim_value) == (1, 1)
    Build.simulation(top, False)

@pytest.mark.parametrize("max_requests, message", ((4, "has no clients"), (0, "must be a positive integer")))
def test_arbiter_errors(max_requests, message):
    class top(Module):
        clk = ClkPort()
        rst = RstPort()
        output_request = Output(Request)
        output_response = Input(Response)
        def body(self):
            self.dut = FixedPriorityRVArbiter(Request, Response, max_requests)
            self.output_request <<= self.dut.output_request
            self.dut.output_response <<= self.output_response
    with pytest.raises(SyntaxErrorException) as exception:
        with Netlist().elaborate():
            top()
    assert message in " ".join(str(exception.value).split())

def _merge(count: int, connect: Callable, stream_type=Request, first_type=None):
    """Creates a module where 'connect' merges 'count' streams"""
    class top(Module):
        clk = ClkPort()
        rst = RstPort()
        output_port = Output(stream_type)
        grant = Output()
        def construct(self):
            self.streams = []
            for idx in range(count):
                port = Input(first_type if first_type is not None and idx == 0 else stream_type)
                setattr(self, f"stream_{idx}", port)
                self.streams.append(port)
        def body(self):
            self.merge = connect(self.streams)
            self.output_port <<= self.merge.output_port
            self.grant <<= self.merge.grant
    return top

def _connect_by_position(arbiter=None):
    def connect(streams):
        merge = RVMerge() if arbiter is None else RVMerge(arbiter)
        merge(*streams)
        return merge
    return connect

def _connect_by_name(streams):
    merge = RVMerge(FixedPriorityArbiter)
    for idx, stream in enumerate(streams):
        port = getattr(merge, f"input_name{idx}")
        port <<= stream
    return merge

@pytest.mark.parametrize("count", (1, 2, 3, 5))
@pytest.mark.parametrize("connect, arbiter", (
    (_connect_by_position(), FixedPriorityArbiter),
    (_connect_by_name, FixedPriorityArbiter),
    (_connect_by_position(StickyFixedPriorityArbiter), StickyFixedPriorityArbiter),
    (_connect_by_position(RoundRobinArbiter), RoundRobinArbiter),
), ids=("fixed", "by_name", "sticky", "round_robin"))
def test_merge(connect, arbiter, count):
    """
    Random traffic. Nothing can get lost or change while it's waiting, 'valid' must not depend on 'ready', and new decisions must be right.
    """
    class top(_merge(count, connect)):
        def simulate(self):
            rnd = Random(1)
            def get_output():
                return (1, self.output_port.data.sim_value, self.grant.sim_value) if self.output_port.valid.sim_value else None
            self.clk <<= 0
            self.rst <<= 1
            self.output_port.ready <<= 0
            for stream in self.streams:
                stream.valid <<= 0
                stream.data <<= 0
            yield 5
            self.clk <<= 1
            yield 5
            self.clk <<= 0
            self.rst <<= 0
            next_items = [idx * 1000 for idx in range(count)]
            active = [False] * count
            waiting = None
            last_winner = None
            transfers = [0] * count
            for cycle in range(1200):
                # Everybody wants to send something in the last part
                activity = 0.2 if cycle < 600 else 1
                for idx, stream in enumerate(self.streams):
                    active[idx] = active[idx] or rnd.random() < activity
                    stream.valid <<= int(active[idx])
                    stream.data <<= next_items[idx]
                self.output_port.ready <<= 0
                yield 1
                output = get_output()
                self.output_port.ready <<= 1
                yield 1
                assert get_output() == output, "The output depends on ready"
                ready = int(rnd.random() < 0.6 and (cycle % 100 < 50 or output is not None)) # Sinks can wait for 'valid'
                self.output_port.ready <<= ready
                yield 1
                accepted = [idx for idx, stream in enumerate(self.streams) if active[idx] and stream.ready.sim_value]
                assert (output is not None) == any(active)
                assert waiting in (None, output), f"cycle {cycle}: the output changed from {waiting} to {output}"
                waiting = None
                if output is not None:
                    _, data, winner = output
                    assert active[winner] and data == next_items[winner]
                    if arbiter is FixedPriorityArbiter and last_winner is None:
                        assert winner == active.index(True)
                    if arbiter is StickyFixedPriorityArbiter and last_winner is not None:
                        assert winner == last_winner
                    if ready:
                        assert accepted == [winner]
                        next_items[winner] += 1
                        active[winner] = False
                        if cycle >= 620: # Earlier winners are gone
                            transfers[winner] += 1
                    else:
                        assert accepted == []
                        waiting = output
                    last_winner = winner if waiting is not None else None
                self.clk <<= 1
                yield 5
                self.clk <<= 0
            assert sum(transfers) > 250
            if arbiter is RoundRobinArbiter:
                assert max(transfers) - min(transfers) <= 1
            else:
                # The most important one never stops. The sticky one stays with whoever was first.
                assert max(transfers) == sum(transfers)
                assert arbiter is StickyFixedPriorityArbiter or transfers[0] == sum(transfers)
    Build.simulation(top, False)

def test_merge_nested_members():
    class Pair(Struct):
        first = Signed(4)
        second = Unsigned(3)
    class Nested(ReadyValid):
        pair = Pair
        values = Array(Unsigned(2), 2)
    class Empty(ReadyValid):
        pass
    for stream_type, assignment in (
        (Nested, "assign data_pair_first = grant ? input_1_pair_first : input_0_pair_first;"),
        (Empty, "assign output_port_valid = grant ? input_1_valid : input_0_valid;"),
    ):
        with Netlist().elaborate() as netlist:
            _merge(2, _connect_by_position(), stream_type)()
        rtl = StrStream()
        netlist.generate(SystemVerilog(rtl))
        assert assignment in str(rtl)

@pytest.mark.parametrize("count, stream_type, first_type, message", (
    (0, Request, None, "needs at least one input"),
    (2, Request, Response, "All inputs of RVMerge must have the same type"),
    (2, logic, None, "only works with ReadyValid streams"),
))
def test_merge_errors(count, stream_type, first_type, message):
    with pytest.raises(SyntaxErrorException) as exception:
        with Netlist().elaborate():
            _merge(count, _connect_by_position(), stream_type, first_type)()
    assert message in " ".join(str(exception.value).split())

if __name__ == "__main__":
    test_arbiter("sim", FixedPriorityArbiter)
    test_arbiter("sim", StickyFixedPriorityArbiter)
    test_arbiter("sim", RoundRobinArbiter)
    #test_arbiter("rtl", FixedPriorityArbiter)
