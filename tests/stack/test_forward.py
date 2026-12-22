from __future__ import annotations

import contextlib
import hashlib
import http.client
import json
import socket
import struct
import threading
import time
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


def test_upstream_connection_is_kept_alive_per_client_connection(upstream: Upstream, port: int) -> None:
    connection = http.client.HTTPConnection("127.0.0.1", port, timeout=10)
    for index in range(4):
        connection.request("PUT", f"/bucket/k{index}", body=b"abc")
        connection.getresponse().read()
    connection.close()
    call(port, "GET", "/bucket/other")
    ports = [seen.peer_port for seen in upstream.seen]
    assert len(set(ports[:4])) == 1
    assert ports[4] != ports[0]


def test_upstream_that_closes_is_reopened_for_the_next_request(upstream: Upstream, port: int) -> None:
    connection = http.client.HTTPConnection("127.0.0.1", port, timeout=10)
    bodies = []
    for target in ("/hangup", "/bucket/a", "/hangup", "/bucket/b"):
        connection.request("PUT", target, body=b"abc")
        response = connection.getresponse()
        bodies.append((response.status, response.read()[:3]))
    connection.close()
    assert [status for status, _ in bodies] == [200, 200, 200, 200]
    assert bodies[0][1] == b"bye"
    assert len({seen.peer_port for seen in upstream.seen}) == 3


def test_bodiless_request_is_repeated_when_a_reused_connection_is_dead(hooks: Recorder) -> None:
    """The upstream closes its side without saying so; the next GET still succeeds."""
    listener = socket.socket()
    listener.bind(("127.0.0.1", 0))
    listener.listen(8)
    served: list[bytes] = []

    def upstream_loop() -> None:
        for _ in range(2):
            peer, _ = listener.accept()
            served.append(peer.recv(65536))
            peer.sendall(b"HTTP/1.1 200 OK\r\nContent-Length: 2\r\n\r\nok")
            time.sleep(0.2)
            peer.setsockopt(socket.SOL_SOCKET, socket.SO_LINGER, struct.pack("ii", 1, 0))
            peer.close()

    thread = threading.Thread(target=upstream_loop, daemon=True)
    thread.start()
    server = ForwardingServer(("127.0.0.1", listener.getsockname()[1]), hooks)
    try:
        connection = http.client.HTTPConnection("127.0.0.1", server.add_listener("engine"), timeout=10)
        statuses = []
        for _ in range(2):
            connection.request("GET", "/bucket/key")
            response = connection.getresponse()
            statuses.append((response.status, response.read()))
            time.sleep(0.4)
        connection.close()
    finally:
        server.stop()
        listener.close()
    assert statuses == [(200, b"ok"), (200, b"ok")]
    assert len(served) == 2


def test_rewrite_response_replaces_the_body_and_its_length(hooks: Recorder, port: int) -> None:
    hooks.decision = Decision(rewrite_response=lambda body: body.replace(b"fake-value", b"a-much-longer-replacement"))
    reply = call(port, "GET", "/headers", headers={"X-Probe": "fake-value"})
    assert json.loads(reply.body)["x-probe"] == "a-much-longer-replacement"
    assert int(reply.headers["content-length"]) == len(reply.body)
    assert reply.headers["x-upstream"] == "fake"
    assert hooks.last().bytes_out == len(reply.body)
    assert call(port, "HEAD", "/headers").body == b""


def test_listed_request_headers_are_not_forwarded(upstream: Upstream, hooks: Recorder) -> None:
    server = ForwardingServer(("127.0.0.1", upstream.port), hooks, drop_request_headers=frozenset({"accept-encoding"}))
    try:
        reply = call(
            server.add_listener("engine"), "GET", "/headers", headers={"Accept-Encoding": "gzip", "X-Keep": "1"}
        )
    finally:
        server.stop()
    seen = json.loads(reply.body)
    assert "accept-encoding" not in seen
    assert seen["x-keep"] == "1"


def test_request_body_prefix_can_be_captured(hooks: Recorder, port: int) -> None:
    hooks.decision = Decision(capture_request_bytes=10)
    call(port, "POST", "/bucket?delete", b"0123456789abcdef")
    exchange = hooks.last()
    assert (exchange.request_body, exchange.bytes_in) == (b"0123456789", 16)
    hooks.decision = FORWARD
    call(port, "POST", "/bucket?delete", b"0123456789abcdef")
    assert hooks.last().request_body == b""


def test_a_download_the_client_breaks_off_keeps_the_answer_of_the_upstream(hooks: Recorder, port: int) -> None:
    size = 50_000_000
    with socket.create_connection(("127.0.0.1", port), timeout=10) as client:
        client.sendall(f"GET /big/{size} HTTP/1.1\r\nHost: x\r\n\r\n".encode())
        assert client.recv(1)
    exchange = hooks.last()
    assert (exchange.status, exchange.upstream_status) == (0, 200)
    assert 0 < exchange.bytes_out < size


def test_drop_closes_without_asking_the_upstream(upstream: Upstream, hooks: Recorder, port: int) -> None:
    hooks.decision = Decision(Action.DROP)
    with pytest.raises((http.client.HTTPException, ConnectionError)):
        call(port, "PUT", "/bucket/k", b"payload")
    assert upstream.seen == []
    exchange = hooks.last()
    assert (exchange.status, exchange.upstream_status) == (0, 0)


def test_hanging_up_cuts_one_client_and_keeps_its_port(upstream: Upstream, hooks: Recorder) -> None:
    server = ForwardingServer(("127.0.0.1", upstream.port), hooks)
    try:
        cut = http.client.HTTPConnection("127.0.0.1", server.add_listener("engine0"), timeout=10)
        kept = http.client.HTTPConnection("127.0.0.1", server.add_listener("engine1"), timeout=10)
        for connection in (cut, kept):
            connection.request("GET", "/first")
            connection.getresponse().read()
        ports = server.ports
        server.hang_up("engine0")
        kept.request("GET", "/kept")
        assert kept.getresponse().read()
        cut.request("GET", "/cut")
        with pytest.raises((http.client.HTTPException, ConnectionError)):
            cut.getresponse()
        assert server.ports == ports
        assert call(ports["engine0"], "GET", "/next").status == 200
        assert "GET /cut" not in upstream.targets()
        kept.close()
    finally:
        server.stop()


def test_a_connection_still_waiting_to_be_accepted_is_cut_too(upstream: Upstream, hooks: Recorder) -> None:
    """The last request of a process that was killed can sit in the queue of the port. It must
    not be served to the next process: that is a matter of the port, not of the moment."""
    server = ForwardingServer(("127.0.0.1", upstream.port), hooks)
    try:
        port = server.add_listener("engine0")
        listener = server._listener("engine0")
        listener._server.shutdown()  # nobody accepts, as on a machine that is too busy to
        listener._thread.join(10)  # a second shutdown before its end would stop the next listener
        with socket.create_connection(("127.0.0.1", port), timeout=10) as late:
            late.sendall(b"PUT /bucket/late HTTP/1.1\r\nHost: x\r\nContent-Length: 0\r\n\r\n")
            listener._cut()
            listener._listen()
            with contextlib.suppress(ConnectionError):
                assert late.recv(100) == b""
        assert call(port, "GET", "/next").status == 200
    finally:
        server.stop()
    assert upstream.targets() == ["GET /next"]


def test_a_removed_listener_leaves_no_port_and_no_thread(upstream: Upstream, hooks: Recorder) -> None:
    server = ForwardingServer(("127.0.0.1", upstream.port), hooks)
    port = server.add_listener("engine0")
    idle = http.client.HTTPConnection("127.0.0.1", port, timeout=10)
    idle.request("GET", "/a")
    idle.getresponse().read()
    server.remove_listener("engine0")
    assert not any(thread.name.startswith("proxy-engine0") for thread in threading.enumerate())
    with pytest.raises(ConnectionRefusedError):
        socket.create_connection(("127.0.0.1", port), timeout=10)
    with pytest.raises(UsageError, match="no listener"):
        server.remove_listener("engine0")
    idle.close()


def test_a_listener_that_died_is_reported(upstream: Upstream, hooks: Recorder) -> None:
    server = ForwardingServer(("127.0.0.1", upstream.port), hooks)
    try:
        server.add_listener("engine0")
        listener = server._listener("engine0")
        listener._server.shutdown()
        listener._thread.join(10)
        with pytest.raises(EnvironmentProblemError, match="stopped by itself"):
            server.hang_up("engine0")
    finally:
        server.stop()
