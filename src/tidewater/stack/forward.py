"""Streaming HTTP reverse proxy core shared by the S3 proxy and the catalog proxy.

Standard library only: a threaded HTTP server per listener, and one ``http.client``
connection to the upstream per client connection, kept alive between requests. Request and
response bodies are streamed in chunks and never held in memory whole. Every header is
forwarded as received, including ``Host``, so SigV4 signatures computed by the client
against the proxy address stay valid upstream. (A listener can be told to drop named
request headers; only the unsigned catalog proxy uses that.)

A ``ForwardingHooks`` object decides what happens to each request (forward it, answer it
locally, or forward it and then withhold the answer) and is told how each one ended.
"""

from __future__ import annotations

import contextlib
import http.client
import io
import itertools
import select
import socket
import threading
import time
from collections.abc import Callable, Iterator, Mapping
from dataclasses import dataclass, field
from enum import StrEnum
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from typing import Any, Protocol
from urllib.parse import parse_qs, unquote, urlsplit

from tidewater.core.errors import EnvironmentProblemError, UsageError

CHUNK_BYTES = 256 * 1024
LOCALHOST = "127.0.0.1"
HANG_UP_LIMIT_S = 30.0
"""How long a request that was being served may take to end after its connection was cut."""
_HOP_BY_HOP: frozenset[str] = frozenset(
    {"connection", "keep-alive", "proxy-connection", "transfer-encoding", "upgrade"}
)
_BODILESS_STATUS: frozenset[int] = frozenset({204, 304})


@dataclass(frozen=True, slots=True)
class ProxiedRequest:
    """One request as the proxy received it. Header names are lower case."""

    client: str
    method: str
    target: str
    path: str
    query: Mapping[str, tuple[str, ...]]
    headers: Mapping[str, str]
    connection: socket.socket | None = field(default=None, compare=False, repr=False)
    """The client's connection, for a hook that parks the request and has to know that the client left."""


class Action(StrEnum):
    FORWARD = "forward"
    RESPOND = "respond"
    FORWARD_THEN_RESPOND = "forward-then-respond"
    FORWARD_THEN_DROP = "forward-then-drop"
    DROP = "drop"


@dataclass(frozen=True, slots=True)
class Decision:
    """What to do with a request.

    ``RESPOND`` answers with ``status`` and ``body`` without contacting the upstream.
    ``FORWARD_THEN_RESPOND`` lets the upstream handle the request, discards its answer and
    sends ``status`` and ``body`` instead. ``FORWARD_THEN_DROP`` lets the upstream handle
    the request and then closes the client connection without any answer. Both withhold only
    the answer to a request that was carried out: a refusal is passed on as it is. ``DROP``
    closes the client connection without contacting the upstream.
    ``capture_request_bytes`` asks for a copy of the first bytes of the request body in the
    ``Exchange`` (the body is still streamed; only this prefix is kept).
    ``rewrite_response`` (with ``FORWARD``) reads the whole upstream response body, passes it
    through the function and sends the result; meant for small JSON answers only.
    """

    action: Action = Action.FORWARD
    status: int = 0
    body: bytes = b""
    content_type: str = "application/json"
    capture_request_bytes: int = 0
    rewrite_response: Callable[[bytes], bytes] | None = None


FORWARD = Decision()


def succeeded(status: int) -> bool:
    """Whether the upstream answered that it carried the request out."""
    return 200 <= status < 300


@dataclass(frozen=True, slots=True)
class Exchange:
    """How one request ended, at the upstream and at the client.

    ``upstream_status`` is what the upstream answered, 0 when it was not contacted or did not
    answer. It stands whether or not the client took the answer: what the upstream carried
    out is a fact of its own. ``status`` is what the client was sent, 0 when it did not get a
    whole answer. ``bytes_in`` counts the body bytes sent upstream, ``bytes_out`` those passed
    on to the client, with the last piece of an answer that was cut off.
    ``latency_ns`` runs from the decision to the last byte written and excludes the time
    the hooks spent deciding (which is where a hold gate parks the request).
    """

    request: ProxiedRequest
    status: int
    upstream_status: int
    bytes_in: int
    bytes_out: int
    latency_ns: int
    request_body: bytes = b""


class ForwardingHooks(Protocol):
    def decide(self, request: ProxiedRequest) -> Decision:
        """Choose what happens to the request. May block."""
        ...

    def completed(self, exchange: Exchange) -> None:
        """Called once per request after the client connection has been served."""
        ...


@dataclass(slots=True)
class _Progress:
    """What has happened to a request so far. The fields are those of ``Exchange``."""

    status: int = 0
    upstream_status: int = 0
    bytes_in: int = 0
    bytes_out: int = 0


class _InFlight:
    """The requests between the hooks' decision and their ``completed`` call."""

    def __init__(self) -> None:
        self._changed = threading.Condition()
        self._numbers = itertools.count()
        self._requests: set[int] = set()

    def enter(self) -> int:
        """The number to ``leave`` with."""
        with self._changed:
            number = next(self._numbers)
            self._requests.add(number)
            return number

    def leave(self, number: int) -> None:
        with self._changed:
            self._requests.remove(number)
            self._changed.notify_all()

    def wait_settled(self, timeout: float) -> bool:
        """Wait for the requests in flight now. Those that arrive meanwhile are not waited for."""
        with self._changed:
            waited_for = frozenset(self._requests)
            return self._changed.wait_for(lambda: not waited_for & self._requests, timeout)


@dataclass(slots=True)
class _Context:
    client: str
    upstream: tuple[str, int]
    hooks: ForwardingHooks
    upstream_timeout_s: float
    in_flight: _InFlight
    drop_request_headers: frozenset[str]
    lock: threading.Lock = field(default_factory=threading.Lock)
    connections: dict[socket.socket, threading.Thread] = field(default_factory=dict)
    """The open client connections and the thread that serves each."""


class _Server(ThreadingHTTPServer):
    daemon_threads = True
    allow_reuse_address = True
    request_queue_size = 128

    def __init__(self, address: tuple[str, int], context: _Context) -> None:
        self.context = context
        super().__init__(address, _Handler)

    def process_request(self, request: Any, client_address: Any) -> None:
        """Serve a connection on its own thread, on record from before it starts."""
        thread = threading.Thread(
            target=self.process_request_thread,
            args=(request, client_address),
            name=f"proxy-{self.context.client}-connection",
            daemon=True,
        )
        with self.context.lock:
            self.context.connections[request] = thread
        thread.start()

    def shutdown_request(self, request: Any) -> None:
        with self.context.lock:
            self.context.connections.pop(request, None)
        super().shutdown_request(request)

    def serves(self, connection: socket.socket) -> bool:
        """False once ``hang_up`` has cut the connection: what it still holds is not served."""
        with self.context.lock:
            return connection in self.context.connections

    def refuse_waiting(self) -> None:
        """Close every connection the system has accepted and this server has not."""
        self.socket.settimeout(0)
        with contextlib.suppress(BlockingIOError):
            while True:
                self.socket.accept()[0].close()
        self.socket.settimeout(None)

    def hang_up(self) -> list[threading.Thread]:
        """Cut every open connection. Returns the threads that were serving them."""
        with self.context.lock:
            cut = dict(self.context.connections)
            self.context.connections.clear()
        for connection in cut:
            with contextlib.suppress(OSError):
                connection.shutdown(socket.SHUT_RDWR)
        return list(cut.values())

    def handle_error(self, request: object, client_address: object) -> None:
        """Connection-level errors are part of normal operation (clients hang up)."""
        del request, client_address


def parse_request(
    client: str, method: str, target: str, headers: Mapping[str, str], connection: socket.socket | None = None
) -> ProxiedRequest:
    """Split a raw request target into a decoded path and query parameters."""
    parts = urlsplit(target)
    query = {key: tuple(values) for key, values in parse_qs(parts.query, keep_blank_values=True).items()}
    return ProxiedRequest(
        client=client,
        method=method,
        target=target,
        path=unquote(parts.path),
        query=query,
        headers={key.lower(): value for key, value in headers.items()},
        connection=connection,
    )


class _RequestStream(io.BufferedReader):
    """What a client sends. A line that the end of the connection cut short is not a line: the
    head of a request and a chunked body end with an empty one, never with the connection."""

    def readline(self, size: int | None = -1, /) -> bytes:
        line = super().readline(size)
        if not line.endswith(b"\n") and len(line) != size:
            raise ConnectionError("client closed the connection inside a line")
        return line


def _read_chunked(stream: io.BufferedIOBase) -> Iterator[bytes]:
    """Yield the data of a chunked request body, consuming trailers."""
    while True:
        size = int(stream.readline(65537).split(b";", 1)[0], 16)
        if size == 0:
            while stream.readline(65537) not in (b"\r\n", b"\n"):
                pass
            return
        remaining = size
        while remaining > 0:
            data = stream.read(min(remaining, CHUNK_BYTES))
            if not data:
                raise ConnectionError("client closed the connection inside a chunk")
            remaining -= len(data)
            yield data
        stream.readline(3)


def _read_sized(stream: io.BufferedIOBase, length: int) -> Iterator[bytes]:
    remaining = length
    while remaining > 0:
        data = stream.read(min(remaining, CHUNK_BYTES))
        if not data:
            raise ConnectionError("client closed the connection inside the request body")
        remaining -= len(data)
        yield data


class _Handler(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"
    server: _Server
    _capture_limit = 0
    _captured: bytearray
    _progress: _Progress
    _upstream: http.client.HTTPConnection | None = None

    def setup(self) -> None:
        super().setup()
        self.connection.setsockopt(socket.IPPROTO_TCP, socket.TCP_NODELAY, 1)
        self.rfile = _RequestStream(self.rfile.detach())

    def finish(self) -> None:
        self._drop_upstream()
        with contextlib.suppress(OSError):
            super().finish()

    def log_message(self, format: str, *args: object) -> None:
        del format, args

    def _request_body(self) -> Iterator[bytes]:
        if "chunked" in self.headers.get("Transfer-Encoding", "").lower():
            chunks = _read_chunked(self.rfile)
        else:
            chunks = _read_sized(self.rfile, int(self.headers.get("Content-Length") or 0))
        for chunk in chunks:
            wanted = self._capture_limit - len(self._captured)
            if wanted > 0:
                self._captured += chunk[:wanted]
            yield chunk

    def _serve(self) -> None:
        context = self.server.context
        if not self.server.serves(self.connection):
            self.close_connection = True
            return
        request = parse_request(context.client, self.command, self.path, dict(self.headers.items()), self.connection)
        decision = context.hooks.decide(request)
        self._capture_limit = decision.capture_request_bytes
        self._captured = bytearray()
        progress = self._progress = _Progress()
        number = context.in_flight.enter()
        started = time.perf_counter_ns()
        try:
            if decision.action is Action.RESPOND:
                progress.bytes_in = sum(len(chunk) for chunk in self._request_body())
                self._send_local(decision)
            elif decision.action is Action.DROP:
                self._hang_up()
            else:
                self._forward(decision)
        except (OSError, http.client.HTTPException, ValueError):
            self.close_connection = True
        finally:
            latency = time.perf_counter_ns() - started
            try:
                context.hooks.completed(
                    Exchange(
                        request,
                        progress.status,
                        progress.upstream_status,
                        progress.bytes_in,
                        progress.bytes_out,
                        latency,
                        bytes(self._captured),
                    )
                )
            finally:
                context.in_flight.leave(number)

    do_GET = do_PUT = do_POST = do_DELETE = do_HEAD = do_OPTIONS = do_PATCH = _serve  # noqa: N815 (names fixed by the base class)

    def _send_local(self, decision: Decision) -> None:
        self.send_response_only(decision.status)
        self.send_header("Content-Type", decision.content_type)
        self.send_header("Content-Length", str(len(decision.body)))
        self.end_headers()
        if self.command != "HEAD":
            self.wfile.write(decision.body)
        self.wfile.flush()
        self._progress.status, self._progress.bytes_out = decision.status, len(decision.body)

    def _hang_up(self) -> None:
        """Close the client connection without an answer."""
        self.close_connection = True
        with contextlib.suppress(OSError):
            self.connection.shutdown(socket.SHUT_RDWR)

    def _upstream_connection(self) -> http.client.HTTPConnection:
        """The upstream connection of this client connection, reopened when it went stale."""
        context = self.server.context
        if self._upstream is not None and _closed_by_peer(self._upstream.sock):
            self._drop_upstream()
        if self._upstream is None:
            upstream = http.client.HTTPConnection(*context.upstream, timeout=context.upstream_timeout_s)
            upstream.connect()
            upstream.sock.setsockopt(socket.IPPROTO_TCP, socket.TCP_NODELAY, 1)
            self._upstream = upstream
        return self._upstream

    def _drop_upstream(self) -> None:
        if self._upstream is not None:
            self._upstream.close()
            self._upstream = None

    def _send_upstream(self) -> http.client.HTTPResponse:
        """Send the request upstream, streaming its body."""
        dropped = self.server.context.drop_request_headers
        upstream = self._upstream_connection()
        upstream.putrequest(self.command, self.path, skip_host=True, skip_accept_encoding=True)
        chunked = "chunked" in self.headers.get("Transfer-Encoding", "").lower()
        for name, value in self.headers.items():
            if name.lower() not in _HOP_BY_HOP and name.lower() not in dropped:
                upstream.putheader(name, value)
        if chunked:
            upstream.putheader("Transfer-Encoding", "chunked")
        upstream.endheaders()
        for chunk in self._request_body():
            upstream.send(b"%x\r\n%b\r\n" % (len(chunk), chunk) if chunked else chunk)
            self._progress.bytes_in += len(chunk)
        if chunked:
            upstream.send(b"0\r\n\r\n")
        return upstream.getresponse()

    def _send_with_retry(self) -> http.client.HTTPResponse:
        """Send upstream; repeat once on a fresh connection when a reused one turned out dead.

        Only a request without a body is repeated, because a streamed body cannot be replayed.
        """
        reused = self._upstream is not None
        bodiless = "Transfer-Encoding" not in self.headers and int(self.headers.get("Content-Length") or 0) == 0
        try:
            return self._send_upstream()
        except (BrokenPipeError, ConnectionResetError, http.client.RemoteDisconnected):
            if not (reused and bodiless):
                raise
            self._drop_upstream()
            return self._send_upstream()

    def _forward(self, decision: Decision) -> None:
        try:
            response = self._send_with_retry()
        except ConnectionRefusedError:
            self._send_local(Decision(Action.RESPOND, 502, b'{"error":"upstream unreachable"}'))
            return
        except BaseException:
            self._drop_upstream()
            raise
        self._progress.upstream_status = response.status  # on record before the client is told
        try:
            if decision.action is Action.FORWARD and decision.rewrite_response is None:
                self._relay(response)
            else:
                self._answer_after_forward(decision, response, response.read())
        except BaseException:
            self._drop_upstream()
            raise
        if response.will_close:
            self._drop_upstream()

    def _answer_after_forward(self, decision: Decision, response: http.client.HTTPResponse, body: bytes) -> None:
        """Answer a request whose upstream response was read whole."""
        carried_out = succeeded(response.status)
        if carried_out and decision.action is Action.FORWARD_THEN_RESPOND:
            self._send_local(decision)
            return
        if carried_out and decision.action is Action.FORWARD_THEN_DROP:
            self._hang_up()
            return
        if decision.rewrite_response is not None:
            body = decision.rewrite_response(body)
        self.send_response_only(response.status, response.reason)
        for name, value in response.getheaders():
            if name.lower() not in _HOP_BY_HOP and name.lower() != "content-length":
                self.send_header(name, value)
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        if self.command != "HEAD":
            self.wfile.write(body)
        self.wfile.flush()
        self._progress.status, self._progress.bytes_out = response.status, len(body)

    def _relay(self, response: http.client.HTTPResponse) -> None:
        """Send the upstream response to the client, streaming the body."""
        has_body = self.command != "HEAD" and response.status >= 200 and response.status not in _BODILESS_STATUS
        sized = response.getheader("Content-Length") is not None
        rechunk = has_body and not sized and self.request_version != "HTTP/1.0"
        self.send_response_only(response.status, response.reason)
        for name, value in response.getheaders():
            if name.lower() not in _HOP_BY_HOP:
                self.send_header(name, value)
        if rechunk:
            self.send_header("Transfer-Encoding", "chunked")
        elif has_body and not sized:
            self.send_header("Connection", "close")
            self.close_connection = True
        self.end_headers()
        while chunk := response.read(CHUNK_BYTES):
            if has_body:
                self._progress.bytes_out += len(chunk)
                self.wfile.write(b"%x\r\n%b\r\n" % (len(chunk), chunk) if rechunk else chunk)
        if rechunk:
            self.wfile.write(b"0\r\n\r\n")
        self.wfile.flush()
        self._progress.status = response.status


def _closed_by_peer(sock: socket.socket | None) -> bool:
    """True when an idle kept-alive connection can no longer be used.

    An idle connection has nothing to read. If it is readable, the peer either closed it
    or sent unexpected bytes; both make it unusable for the next request.
    """
    if sock is None:
        return True
    readable, _, _ = select.select([sock], [], [], 0)
    return bool(readable)


class _Listener:
    """One port and the thread that accepts its connections."""

    def __init__(self, server: _Server) -> None:
        self._server = server
        self._client = server.context.client
        self.port = int(server.server_address[1])
        self._listen()

    def _listen(self) -> None:
        self._thread = threading.Thread(
            target=self._server.serve_forever,
            kwargs={"poll_interval": 0.05},
            name=f"proxy-{self._client}",
            daemon=True,
        )
        self._thread.start()

    def hang_up(self) -> None:
        """Cut every connection made so far, wait for what was being served, and go on listening.

        The port stays bound throughout, so no other process can take it.
        """
        if not self._thread.is_alive():
            raise EnvironmentProblemError(f"the proxy listener of {self._client!r} has stopped by itself")
        self._cut()
        self._listen()

    def close(self) -> None:
        try:
            self._cut()
        finally:
            self._server.server_close()

    def _cut(self) -> None:
        if self._thread.is_alive():
            self._server.shutdown()
            self._thread.join()
        self._server.refuse_waiting()
        deadline = time.monotonic() + HANG_UP_LIMIT_S
        serving = self._server.hang_up()
        for thread in serving:
            thread.join(max(0.0, deadline - time.monotonic()))
        if any(thread.is_alive() for thread in serving):
            raise EnvironmentProblemError(
                f"a request of {self._client!r} was still being served {HANG_UP_LIMIT_S:g} s after it was cut off"
            )


class ForwardingServer:
    """A set of labelled listeners on localhost that all forward to one upstream."""

    def __init__(
        self,
        upstream: tuple[str, int],
        hooks: ForwardingHooks,
        *,
        upstream_timeout_s: float = 120.0,
        drop_request_headers: frozenset[str] = frozenset(),
    ) -> None:
        self._upstream = upstream
        self._hooks = hooks
        self._upstream_timeout_s = upstream_timeout_s
        self._drop_request_headers = drop_request_headers
        self._listeners: dict[str, _Listener] = {}
        self._lock = threading.Lock()
        self._in_flight = _InFlight()

    def add_listener(self, client: str, port: int = 0) -> int:
        """Start a listener for ``client``. Port 0 lets the system choose. Returns the port."""
        with self._lock:
            if client in self._listeners:
                raise UsageError(f"listener {client!r} already exists")
            context = _Context(
                client,
                self._upstream,
                self._hooks,
                self._upstream_timeout_s,
                self._in_flight,
                self._drop_request_headers,
            )
            try:
                server = _Server((LOCALHOST, port), context)
            except OSError as exc:
                raise EnvironmentProblemError(f"cannot listen on {LOCALHOST}:{port} for {client!r}: {exc}") from exc
            listener = _Listener(server)
            self._listeners[client] = listener
            return listener.port

    def hang_up(self, client: str) -> None:
        """Cut every connection made to ``client``'s listener so far. The listener stays.

        Call it when the process behind ``client`` has ended: nothing that process sent can
        then arrive during the run of the next one.
        """
        self._listener(client).hang_up()

    def remove_listener(self, client: str) -> None:
        """Close the port of ``client`` and every connection made to it."""
        listener = self._listener(client)
        with self._lock:
            del self._listeners[client]
        listener.close()

    def _listener(self, client: str) -> _Listener:
        with self._lock:
            if client not in self._listeners:
                raise UsageError(f"there is no listener {client!r}")
            return self._listeners[client]

    @property
    def ports(self) -> dict[str, int]:
        with self._lock:
            return {client: listener.port for client, listener in self._listeners.items()}

    def settle(self, timeout: float = 5.0) -> bool:
        """Wait until every request in flight now has had its ``completed`` call.

        A client can read the last byte of a response slightly before the hooks are told the
        request completed. Call this before reading counts that must include every answered
        request. Requests parked by the hooks while deciding are not waited for.
        """
        return self._in_flight.wait_settled(timeout)

    def stop(self) -> None:
        """Stop every listener and close every open client connection."""
        with self._lock:
            listeners = list(self._listeners.values())
            self._listeners.clear()
        for listener in listeners:
            with contextlib.suppress(EnvironmentProblemError):  # the others are still to be closed
                listener.close()
