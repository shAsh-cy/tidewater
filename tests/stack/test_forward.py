from __future__ import annotations

import hashlib
import http.client
import json
import socket
import threading
from collections.abc import Iterator

import pytest

from tests.stack.fake_upstream import Upstream, call, fake_upstream
from tidewater.core.errors import EnvironmentProblemError, UsageError
from tidewater.stack.forward import (
    FORWARD,
    Action,
    Decision,
    Exchange,
    ForwardingServer,
    ProxiedRequest,
    parse_request,
)


class Recorder:
    """Hooks that follow a scripted decision and keep every exchange."""

    def __init__(self) -> None:
        self.decision = FORWARD
        self.exchanges: list[Exchange] = []
        self.done = threading.Semaphore(0)

    def decide(self, request: ProxiedRequest) -> Decision:
        del request
        return self.decision

    def completed(self, exchange: Exchange) -> None:
        self.exchanges.append(exchange)
        self.done.release()

    def last(self) -> Exchange:
        assert self.done.acquire(timeout=10)
        return self.exchanges[-1]


@pytest.fixture
def upstream() -> Iterator[Upstream]:
    with fake_upstream() as up:
        yield up


@pytest.fixture
def hooks() -> Recorder:
    return Recorder()


@pytest.fixture
def port(upstream: Upstream, hooks: Recorder) -> Iterator[int]:
    server = ForwardingServer(("127.0.0.1", upstream.port), hooks)
    try:
        yield server.add_listener("engine")
    finally:
        server.stop()


def test_parse_request_decodes_path_and_query() -> None:
    request = parse_request("c", "GET", "/b/a%20b?list-type=2&prefix=x%2Fy&uploads", {"Host": "h", "X-A": "1"})
    assert request.path == "/b/a b"
    assert request.query == {"list-type": ("2",), "prefix": ("x/y",), "uploads": ("",)}
    assert request.headers == {"host": "h", "x-a": "1"}
    assert request.target.startswith("/b/a%20b?")


def test_get_is_forwarded_with_the_original_host_header(upstream: Upstream, hooks: Recorder, port: int) -> None:
    reply = call(port, "GET", "/bucket/key?x=1", headers={"Authorization": "AWS4-HMAC-SHA256 abc"})
    assert reply.status == 200
    assert reply.headers["x-upstream"] == "fake"
    assert json.loads(reply.body)["host"] == f"127.0.0.1:{port}"
    seen = upstream.seen[0]
    assert (seen.method, seen.target) == ("GET", "/bucket/key?x=1")
    assert seen.headers["Authorization"] == "AWS4-HMAC-SHA256 abc"
    exchange = hooks.last()
    assert (exchange.status, exchange.upstream_status, exchange.bytes_in) == (200, 200, 0)
    assert exchange.bytes_out == len(reply.body)
    assert exchange.latency_ns > 0
    assert exchange.request.client == "engine"


def test_large_sized_body_is_streamed_intact(upstream: Upstream, hooks: Recorder, port: int) -> None:
    body = bytes(range(256)) * 12_000
    reply = call(port, "PUT", "/bucket/data/file.parquet", body)
    assert json.loads(reply.body)["length"] == len(body)
    assert upstream.seen[0].body_sha256 == hashlib.sha256(body).hexdigest()
    assert hooks.last().bytes_in == len(body)


def test_chunked_request_body_is_forwarded(upstream: Upstream, hooks: Recorder, port: int) -> None:
    parts = [b"a" * 70_000, b"b" * 5, b"c" * 300_000]
    reply = call(port, "PUT", "/bucket/key", iter(parts))
    assert reply.status == 200
    assert upstream.seen[0].body_sha256 == hashlib.sha256(b"".join(parts)).hexdigest()
    assert upstream.seen[0].headers["Transfer-Encoding"] == "chunked"
    assert hooks.last().bytes_in == 370_005


def test_large_response_is_streamed(hooks: Recorder, port: int) -> None:
    reply = call(port, "GET", "/big/3000000")
    assert len(reply.body) == 3_000_000
    assert hooks.last().bytes_out == 3_000_000


def test_head_has_headers_and_no_body(hooks: Recorder, port: int) -> None:
    reply = call(port, "HEAD", "/big/1234")
    assert (reply.status, reply.body, reply.headers["content-length"]) == (200, b"", "1234")
    assert hooks.last().bytes_out == 0


@pytest.mark.parametrize("status", [204, 304, 404, 500])
def test_statuses_pass_through(hooks: Recorder, port: int, status: int) -> None:
    assert call(port, "DELETE", f"/status/{status}").status == status
    assert hooks.last().status == status


def test_chunked_response_is_rechunked(hooks: Recorder, port: int) -> None:
    reply = call(port, "GET", "/chunked")
    assert reply.body == b"alpha-beta-gamma"
    assert reply.headers["transfer-encoding"] == "chunked"
    assert hooks.last().bytes_out == 16


def test_unsized_response_to_http10_client_ends_with_close(port: int) -> None:
    with socket.create_connection(("127.0.0.1", port), timeout=10) as sock:
        sock.sendall(b"GET /unsized HTTP/1.0\r\nHost: x\r\n\r\n")
        data = b""
        while chunk := sock.recv(65536):
            data += chunk
    head, _, body = data.partition(b"\r\n\r\n")
    assert body == b"until-close"
    assert b"Connection: close" in head


def test_keep_alive_serves_several_requests_on_one_connection(upstream: Upstream, port: int) -> None:
    connection = http.client.HTTPConnection("127.0.0.1", port, timeout=10)
    for index in range(3):
        connection.request("PUT", f"/bucket/k{index}", body=b"abc")
        response = connection.getresponse()
        assert response.status == 200
        response.read()
    connection.close()
    assert upstream.targets() == ["PUT /bucket/k0", "PUT /bucket/k1", "PUT /bucket/k2"]


def test_expect_100_continue_is_answered(upstream: Upstream, port: int) -> None:
    with socket.create_connection(("127.0.0.1", port), timeout=10) as sock:
        sock.sendall(b"PUT /bucket/k HTTP/1.1\r\nHost: x\r\nContent-Length: 4\r\nExpect: 100-continue\r\n\r\n")
        assert sock.recv(65536).startswith(b"HTTP/1.1 100")
        sock.sendall(b"data")
        assert b"200" in sock.recv(65536).split(b"\r\n", 1)[0]
    assert upstream.seen[0].body_length == 4


def test_respond_answers_locally_and_drains_the_body(upstream: Upstream, hooks: Recorder, port: int) -> None:
    hooks.decision = Decision(Action.RESPOND, 409, b'{"e":1}')
    reply = call(port, "POST", "/v1/x", b"payload")
    assert (reply.status, reply.body, reply.headers["content-type"]) == (409, b'{"e":1}', "application/json")
    assert upstream.seen == []
    exchange = hooks.last()
    assert (exchange.status, exchange.upstream_status, exchange.bytes_in) == (409, 0, 7)


def test_forward_then_respond_hides_the_upstream_answer(upstream: Upstream, hooks: Recorder, port: int) -> None:
    hooks.decision = Decision(Action.FORWARD_THEN_RESPOND, 503, b"{}")
    reply = call(port, "POST", "/v1/x", b"payload")
    assert (reply.status, reply.body) == (503, b"{}")
    assert upstream.seen[0].body_length == 7
    exchange = hooks.last()
    assert (exchange.status, exchange.upstream_status) == (503, 200)


def test_forward_then_drop_closes_without_an_answer(upstream: Upstream, hooks: Recorder, port: int) -> None:
    hooks.decision = Decision(Action.FORWARD_THEN_DROP)
    with pytest.raises((http.client.HTTPException, ConnectionError)):
        call(port, "POST", "/v1/x", b"payload")
    assert upstream.seen[0].body_length == 7
    exchange = hooks.last()
    assert (exchange.status, exchange.upstream_status) == (0, 200)


def test_unreachable_upstream_gives_502(hooks: Recorder) -> None:
    with socket.socket() as placeholder:
        placeholder.bind(("127.0.0.1", 0))
        dead_port = placeholder.getsockname()[1]
    server = ForwardingServer(("127.0.0.1", dead_port), hooks)
    try:
        reply = call(server.add_listener("engine"), "GET", "/bucket/key")
    finally:
        server.stop()
    assert reply.status == 502
    assert hooks.last().upstream_status == 0


def test_client_that_hangs_up_mid_body_is_recorded_without_status(hooks: Recorder, port: int) -> None:
    with socket.create_connection(("127.0.0.1", port), timeout=10) as sock:
        sock.sendall(b"PUT /bucket/k HTTP/1.1\r\nHost: x\r\nContent-Length: 1000\r\n\r\nshort")
    assert hooks.last().status == 0


def test_listeners_are_labelled_and_unique(upstream: Upstream, hooks: Recorder) -> None:
    server = ForwardingServer(("127.0.0.1", upstream.port), hooks)
    try:
        first = server.add_listener("engine")
        second = server.add_listener("writer")
        assert server.ports == {"engine": first, "writer": second}
        with pytest.raises(UsageError):
            server.add_listener("engine")
        with pytest.raises(EnvironmentProblemError):
            server.add_listener("other", first)
        call(second, "GET", "/a")
        assert hooks.last().request.client == "writer"
    finally:
        server.stop()
    assert server.ports == {}


def test_stop_closes_idle_keep_alive_connections(upstream: Upstream, hooks: Recorder) -> None:
    server = ForwardingServer(("127.0.0.1", upstream.port), hooks)
    port = server.add_listener("engine")
    connection = http.client.HTTPConnection("127.0.0.1", port, timeout=10)
    connection.request("GET", "/a")
    connection.getresponse().read()
    server.stop()
    connection.request("GET", "/b")
    with pytest.raises((http.client.HTTPException, ConnectionError)):
        connection.getresponse()
    connection.close()
    assert upstream.targets() == ["GET /a"]
