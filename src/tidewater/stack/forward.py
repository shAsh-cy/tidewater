"""Streaming HTTP reverse proxy core shared by the S3 proxy and the catalog proxy.

Standard library only: a threaded HTTP server per listener and one ``http.client``
connection per forwarded request. Request and response bodies are streamed in chunks and
never held in memory whole. Every header is forwarded as received, including ``Host``, so
SigV4 signatures computed by the client against the proxy address stay valid upstream.

A ``ForwardingHooks`` object decides what happens to each request (forward it, answer it
locally, or forward it and then withhold the answer) and is told how each one ended.
"""

from __future__ import annotations

import contextlib
import http.client
import io
import socket
import threading
import time
from collections.abc import Iterator, Mapping
from dataclasses import dataclass, field
from enum import StrEnum
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from typing import Protocol
from urllib.parse import parse_qs, unquote, urlsplit

from tidewater.core.errors import EnvironmentProblemError, UsageError

CHUNK_BYTES = 256 * 1024
LOCALHOST = "127.0.0.1"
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


class Action(StrEnum):
    FORWARD = "forward"
    RESPOND = "respond"
    FORWARD_THEN_RESPOND = "forward-then-respond"
    FORWARD_THEN_DROP = "forward-then-drop"


@dataclass(frozen=True, slots=True)
class Decision:
    """What to do with a request.

    ``RESPOND`` answers with ``status`` and ``body`` without contacting the upstream.
    ``FORWARD_THEN_RESPOND`` lets the upstream handle the request, discards its answer and
    sends ``status`` and ``body`` instead. ``FORWARD_THEN_DROP`` lets the upstream handle
    the request and then closes the client connection without any answer.
    """

    action: Action = Action.FORWARD
    status: int = 0
    body: bytes = b""
    content_type: str = "application/json"


FORWARD = Decision()


@dataclass(frozen=True, slots=True)
class Exchange:
    """How one request ended. ``status`` is what the client was sent, 0 when nothing was.

    ``upstream_status`` is 0 when the upstream was not contacted or did not answer.
    ``latency_ns`` runs from the decision to the last byte written and excludes the time
    the hooks spent deciding (which is where a hold gate parks the request).
    """

    request: ProxiedRequest
    status: int
    upstream_status: int
    bytes_in: int
    bytes_out: int
    latency_ns: int


class ForwardingHooks(Protocol):
    def decide(self, request: ProxiedRequest) -> Decision:
        """Choose what happens to the request. May block."""
        ...

    def completed(self, exchange: Exchange) -> None:
        """Called once per request after the client connection has been served."""
        ...


class _InFlight:
    """Counts requests between the hooks' decision and their ``completed`` call."""

    def __init__(self) -> None:
        self._changed = threading.Condition()
        self._count = 0

    def enter(self) -> None:
        with self._changed:
            self._count += 1

    def leave(self) -> None:
        with self._changed:
            self._count -= 1
            self._changed.notify_all()

    def wait_idle(self, timeout: float) -> bool:
        with self._changed:
            return self._changed.wait_for(lambda: self._count == 0, timeout)


@dataclass(slots=True)
class _Context:
    client: str
    upstream: tuple[str, int]
    hooks: ForwardingHooks
    upstream_timeout_s: float
    in_flight: _InFlight
    lock: threading.Lock = field(default_factory=threading.Lock)
    connections: set[socket.socket] = field(default_factory=set)


class _Server(ThreadingHTTPServer):
    daemon_threads = True
    allow_reuse_address = True
    request_queue_size = 128

    def __init__(self, address: tuple[str, int], context: _Context) -> None:
        self.context = context
        super().__init__(address, _Handler)

    def handle_error(self, request: object, client_address: object) -> None:
        """Connection-level errors are part of normal operation (clients hang up)."""
        del request, client_address


def parse_request(client: str, method: str, target: str, headers: Mapping[str, str]) -> ProxiedRequest:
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
    )


def _read_chunked(stream: io.BufferedIOBase) -> Iterator[bytes]:
    """Yield the data of a chunked request body, consuming trailers."""
    while True:
        size_line = stream.readline(65537)
        size = int(size_line.split(b";", 1)[0].strip() or b"0", 16)
        if size == 0:
            while stream.readline(65537) not in (b"\r\n", b"\n", b""):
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

    def setup(self) -> None:
        super().setup()
        self.connection.setsockopt(socket.IPPROTO_TCP, socket.TCP_NODELAY, 1)
        with self.server.context.lock:
            self.server.context.connections.add(self.connection)

    def finish(self) -> None:
        with self.server.context.lock:
            self.server.context.connections.discard(self.connection)
        with contextlib.suppress(OSError):
            super().finish()

    def log_message(self, format: str, *args: object) -> None:
        del format, args

    def _request_body(self) -> Iterator[bytes]:
        if "chunked" in self.headers.get("Transfer-Encoding", "").lower():
            return _read_chunked(self.rfile)
        return _read_sized(self.rfile, int(self.headers.get("Content-Length") or 0))

    def _serve(self) -> None:
        context = self.server.context
        request = parse_request(context.client, self.command, self.path, dict(self.headers.items()))
        decision = context.hooks.decide(request)
        context.in_flight.enter()
        started = time.perf_counter_ns()
        status = upstream_status = bytes_in = bytes_out = 0
        try:
            if decision.action is Action.RESPOND:
                bytes_in = sum(len(chunk) for chunk in self._request_body())
                status, bytes_out = self._send_local(decision)
            else:
                status, upstream_status, bytes_in, bytes_out = self._forward(decision)
        except (OSError, http.client.HTTPException, ValueError):
            self.close_connection = True
        finally:
            latency = time.perf_counter_ns() - started
            try:
                context.hooks.completed(Exchange(request, status, upstream_status, bytes_in, bytes_out, latency))
            finally:
                context.in_flight.leave()

    do_GET = do_PUT = do_POST = do_DELETE = do_HEAD = do_OPTIONS = do_PATCH = _serve  # noqa: N815 (names fixed by the base class)

    def _send_local(self, decision: Decision) -> tuple[int, int]:
        self.send_response_only(decision.status)
        self.send_header("Content-Type", decision.content_type)
        self.send_header("Content-Length", str(len(decision.body)))
        self.end_headers()
        if self.command != "HEAD":
            self.wfile.write(decision.body)
        self.wfile.flush()
        return decision.status, len(decision.body)

    def _open_upstream(self) -> tuple[http.client.HTTPConnection, int]:
        context = self.server.context
        upstream = http.client.HTTPConnection(*context.upstream, timeout=context.upstream_timeout_s)
        upstream.connect()
        upstream.sock.setsockopt(socket.IPPROTO_TCP, socket.TCP_NODELAY, 1)
        upstream.putrequest(self.command, self.path, skip_host=True, skip_accept_encoding=True)
        chunked = "chunked" in self.headers.get("Transfer-Encoding", "").lower()
        for name, value in self.headers.items():
            if name.lower() not in _HOP_BY_HOP:
                upstream.putheader(name, value)
        if chunked:
            upstream.putheader("Transfer-Encoding", "chunked")
        upstream.endheaders()
        sent = 0
        for chunk in self._request_body():
            upstream.send(b"%x\r\n%b\r\n" % (len(chunk), chunk) if chunked else chunk)
            sent += len(chunk)
        if chunked:
            upstream.send(b"0\r\n\r\n")
        return upstream, sent

    def _forward(self, decision: Decision) -> tuple[int, int, int, int]:
        try:
            upstream, bytes_in = self._open_upstream()
        except ConnectionRefusedError:
            status, bytes_out = self._send_local(Decision(Action.RESPOND, 502, b'{"error":"upstream unreachable"}'))
            return status, 0, 0, bytes_out
        with contextlib.closing(upstream):
            response = upstream.getresponse()
            if decision.action is Action.FORWARD:
                bytes_out = self._relay(response)
                return response.status, response.status, bytes_in, bytes_out
            while response.read(CHUNK_BYTES):
                pass
            if decision.action is Action.FORWARD_THEN_RESPOND:
                status, bytes_out = self._send_local(decision)
                return status, response.status, bytes_in, bytes_out
        self.close_connection = True
        with contextlib.suppress(OSError):
            self.connection.shutdown(socket.SHUT_RDWR)
        return 0, response.status, bytes_in, 0

    def _relay(self, response: http.client.HTTPResponse) -> int:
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
        sent = 0
        while has_body and (chunk := response.read(CHUNK_BYTES)):
            self.wfile.write(b"%x\r\n%b\r\n" % (len(chunk), chunk) if rechunk else chunk)
            sent += len(chunk)
        if rechunk:
            self.wfile.write(b"0\r\n\r\n")
        self.wfile.flush()
        return sent


@dataclass(slots=True)
class _Listener:
    server: _Server
    thread: threading.Thread


class ForwardingServer:
    """A set of labelled listeners on localhost that all forward to one upstream."""

    def __init__(
        self,
        upstream: tuple[str, int],
        hooks: ForwardingHooks,
        *,
        upstream_timeout_s: float = 120.0,
    ) -> None:
        self._upstream = upstream
        self._hooks = hooks
        self._upstream_timeout_s = upstream_timeout_s
        self._listeners: dict[str, _Listener] = {}
        self._lock = threading.Lock()
        self._in_flight = _InFlight()

    def add_listener(self, client: str, port: int = 0) -> int:
        """Start a listener for ``client``. Port 0 lets the system choose. Returns the port."""
        with self._lock:
            if client in self._listeners:
                raise UsageError(f"listener {client!r} already exists")
            context = _Context(client, self._upstream, self._hooks, self._upstream_timeout_s, self._in_flight)
            try:
                server = _Server((LOCALHOST, port), context)
            except OSError as exc:
                raise EnvironmentProblemError(f"cannot listen on {LOCALHOST}:{port} for {client!r}: {exc}") from exc
            thread = threading.Thread(
                target=server.serve_forever, kwargs={"poll_interval": 0.05}, name=f"proxy-{client}", daemon=True
            )
            thread.start()
            self._listeners[client] = _Listener(server, thread)
            return int(server.server_address[1])

    @property
    def ports(self) -> dict[str, int]:
        with self._lock:
            return {client: int(listener.server.server_address[1]) for client, listener in self._listeners.items()}

    def settle(self, timeout: float = 5.0) -> bool:
        """Wait until no request is between its decision and its ``completed`` call.

        A client can read the last byte of a response slightly before the hooks are told the
        request completed. Call this before reading counts that must include every answered
        request. Requests parked by the hooks while deciding are not waited for.
        """
        return self._in_flight.wait_idle(timeout)

    def stop(self) -> None:
        """Stop every listener and close every open client connection."""
        with self._lock:
            listeners = list(self._listeners.values())
            self._listeners.clear()
        for listener in listeners:
            listener.server.shutdown()
            listener.server.server_close()
            with listener.server.context.lock:
                open_connections = list(listener.server.context.connections)
            for connection in open_connections:
                with contextlib.suppress(OSError):
                    connection.shutdown(socket.SHUT_RDWR)
            listener.thread.join(timeout=5)
