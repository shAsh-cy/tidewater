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
    the request and then closes the client connection without any answer. ``DROP`` closes the
    client connection without contacting the upstream.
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
    request_body: bytes = b""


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
    _capture_limit = 0
    _captured: bytearray
    _upstream: http.client.HTTPConnection | None = None

    def setup(self) -> None:
        super().setup()
        self.connection.setsockopt(socket.IPPROTO_TCP, socket.TCP_NODELAY, 1)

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
        request = parse_request(context.client, self.command, self.path, dict(self.headers.items()))
        decision = context.hooks.decide(request)
        self._capture_limit = decision.capture_request_bytes
        self._captured = bytearray()
        context.in_flight.enter()
        started = time.perf_counter_ns()
        status = upstream_status = bytes_in = bytes_out = 0
        try:
            if decision.action is Action.RESPOND:
                bytes_in = sum(len(chunk) for chunk in self._request_body())
                status, bytes_out = self._send_local(decision)
            elif decision.action is Action.DROP:
                self._hang_up()
            else:
                status, upstream_status, bytes_in, bytes_out = self._forward(decision)
        except (OSError, http.client.HTTPException, ValueError):
            self.close_connection = True
        finally:
            latency = time.perf_counter_ns() - started
            try:
                context.hooks.completed(
                    Exchange(request, status, upstream_status, bytes_in, bytes_out, latency, bytes(self._captured))
                )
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

    def _send_upstream(self) -> tuple[http.client.HTTPResponse, int]:
        """Send the request upstream, streaming its body. Returns the response and body bytes sent."""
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
        sent = 0
        for chunk in self._request_body():
            upstream.send(b"%x\r\n%b\r\n" % (len(chunk), chunk) if chunked else chunk)
            sent += len(chunk)
        if chunked:
            upstream.send(b"0\r\n\r\n")
        return upstream.getresponse(), sent

    def _send_with_retry(self) -> tuple[http.client.HTTPResponse, int]:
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

    def _forward(self, decision: Decision) -> tuple[int, int, int, int]:
        try:
            response, bytes_in = self._send_with_retry()
        except ConnectionRefusedError:
            status, bytes_out = self._send_local(Decision(Action.RESPOND, 502, b'{"error":"upstream unreachable"}'))
            return status, 0, 0, bytes_out
        except BaseException:
            self._drop_upstream()
            raise
        try:
            if decision.action is Action.FORWARD and decision.rewrite_response is None:
                status, bytes_out = response.status, self._relay(response)
            else:
                body = response.read()
                status, bytes_out = self._answer_after_forward(decision, response, body)
        except BaseException:
            self._drop_upstream()
            raise
        if response.will_close:
            self._drop_upstream()
        return status, response.status, bytes_in, bytes_out

    def _answer_after_forward(
        self, decision: Decision, response: http.client.HTTPResponse, body: bytes
    ) -> tuple[int, int]:
        """Answer a request whose upstream response was read whole. Returns (status, bytes sent)."""
        if decision.action is Action.FORWARD_THEN_RESPOND:
            return self._send_local(decision)
        if decision.action is Action.FORWARD_THEN_DROP:
            self._hang_up()
            return 0, 0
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
        return response.status, len(body)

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
        while chunk := response.read(CHUNK_BYTES):
            if has_body:
                self.wfile.write(b"%x\r\n%b\r\n" % (len(chunk), chunk) if rechunk else chunk)
                sent += len(chunk)
        if rechunk:
            self.wfile.write(b"0\r\n\r\n")
        self.wfile.flush()
        return sent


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
            with contextlib.suppress(EnvironmentProblemError):  # the others are still to be closed
                listener.close()
