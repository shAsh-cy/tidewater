"""A small HTTP server on localhost that stands in for versitygw or Lakekeeper in tests."""

from __future__ import annotations

import contextlib
import hashlib
import http.client
import json
import threading
from collections.abc import Iterator
from contextlib import contextmanager
from dataclasses import dataclass, field
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer


@dataclass(frozen=True)
class Seen:
    method: str
    target: str
    headers: dict[str, str]
    body_length: int
    body_sha256: str
    peer_port: int = 0


@dataclass
class Upstream:
    port: int
    seen: list[Seen] = field(default_factory=list)
    lock: threading.Lock = field(default_factory=threading.Lock)
    arrived: threading.Semaphore = field(default_factory=lambda: threading.Semaphore(0))
    """Released once per request that was received whole."""
    may_answer: threading.Event = field(default_factory=threading.Event)
    """Cleared by a test that needs a request to be applied and not answered yet."""

    def __post_init__(self) -> None:
        self.may_answer.set()

    def targets(self) -> list[str]:
        with self.lock:
            return [f"{s.method} {s.target}" for s in self.seen]


class _Handler(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"
    upstream: Upstream

    def log_message(self, format: str, *args: object) -> None:
        del format, args

    def _body(self) -> bytes:
        if "chunked" in self.headers.get("Transfer-Encoding", ""):
            data = b""
            while True:
                size = int(self.rfile.readline().strip(), 16)
                if size == 0:
                    self.rfile.readline()
                    return data
                data += self.rfile.read(size)
                self.rfile.readline()
        return self.rfile.read(int(self.headers.get("Content-Length") or 0))

    def _serve(self) -> None:
        body = self._body()
        seen = Seen(
            self.command,
            self.path,
            dict(self.headers.items()),
            len(body),
            hashlib.sha256(body).hexdigest(),
            self.client_address[1],
        )
        with self.upstream.lock:
            self.upstream.seen.append(seen)
        self.upstream.arrived.release()
        self.upstream.may_answer.wait(20)
        path = self.path.split("?", 1)[0]
        if path.startswith("/status/"):
            self._reply(int(path.rsplit("/", 1)[1]), b"")
        elif path.startswith("/big/"):
            self._reply(200, b"x" * int(path.rsplit("/", 1)[1]))
        elif path.startswith("/headers"):
            self._reply(200, json.dumps({k.lower(): v for k, v in seen.headers.items()}).encode())
        elif path.startswith("/hangup"):
            self._reply(200, b"bye", close=True)
        elif path.startswith("/chunked"):
            self._reply_chunked([b"alpha-", b"beta-", b"gamma"])
        elif path.startswith("/unsized"):
            self._reply_unsized(b"until-close")
        else:
            payload = {"method": seen.method, "host": seen.headers.get("Host"), "length": seen.body_length}
            self._reply(200, json.dumps(payload).encode())

    do_GET = do_PUT = do_POST = do_DELETE = do_HEAD = do_OPTIONS = _serve  # noqa: N815 (names fixed by the base class)

    def _reply(self, status: int, body: bytes, *, close: bool = False) -> None:
        self.send_response(status)
        self.send_header("X-Upstream", "fake")
        if close:
            self.send_header("Connection", "close")
            self.close_connection = True
        if status not in (204, 304):
            self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        if self.command != "HEAD" and status not in (204, 304):
            self.wfile.write(body)

    def _reply_chunked(self, chunks: list[bytes]) -> None:
        self.send_response(200)
        self.send_header("Transfer-Encoding", "chunked")
        self.end_headers()
        for chunk in chunks:
            self.wfile.write(b"%x\r\n%b\r\n" % (len(chunk), chunk))
        self.wfile.write(b"0\r\n\r\n")

    def _reply_unsized(self, body: bytes) -> None:
        self.send_response(200)
        self.send_header("Connection", "close")
        self.end_headers()
        self.wfile.write(body)
        self.close_connection = True


class _QuietServer(ThreadingHTTPServer):
    daemon_threads = True

    def handle_error(self, request: object, client_address: object) -> None:
        del request, client_address


@contextmanager
def fake_upstream() -> Iterator[Upstream]:
    class Handler(_Handler):
        pass

    server = _QuietServer(("127.0.0.1", 0), Handler)
    upstream = Upstream(port=server.server_address[1])
    Handler.upstream = upstream
    thread = threading.Thread(target=server.serve_forever, kwargs={"poll_interval": 0.02}, daemon=True)
    thread.start()
    try:
        yield upstream
    finally:
        server.shutdown()
        server.server_close()
        thread.join(timeout=5)


@dataclass(frozen=True)
class Reply:
    status: int
    headers: dict[str, str]
    body: bytes


def call(
    port: int,
    method: str,
    target: str,
    body: bytes | Iterator[bytes] | None = None,
    headers: dict[str, str] | None = None,
) -> Reply:
    """One request on a fresh connection. An iterator body is sent chunked."""
    connection = http.client.HTTPConnection("127.0.0.1", port, timeout=20)
    try:
        connection.request(method, target, body=body, headers=headers or {}, encode_chunked=not isinstance(body, bytes))
        response = connection.getresponse()
        return Reply(response.status, {k.lower(): v for k, v in response.getheaders()}, response.read())
    finally:
        connection.close()


class Sending:
    """One request on its own thread, as a process that waits for its answer."""

    def __init__(self, port: int, method: str, target: str, start: threading.Barrier | None = None) -> None:
        self._answer: int | None = None
        self._thread = threading.Thread(target=self._send, args=(port, method, target, start), daemon=True)
        self._thread.start()

    def _send(self, port: int, method: str, target: str, start: threading.Barrier | None) -> None:
        if start is not None:
            start.wait(10)
        with contextlib.suppress(OSError, http.client.HTTPException):
            self._answer = call(port, method, target, b"rows").status

    @property
    def waiting(self) -> bool:
        return self._thread.is_alive()

    def status(self) -> int | None:
        """The status received, or None when the connection was closed without an answer."""
        self._thread.join(10)
        assert not self._thread.is_alive()
        return self._answer
