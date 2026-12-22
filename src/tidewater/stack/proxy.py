"""Counting S3 reverse proxy for the engine tier.

Each listener carries a client label (for example ``engine``, ``writer``, ``catalog``).
Every forwarded request is classified into a ``StoreOp`` and recorded into a
``core.protocols.Meter`` under ``scope(<client label>, <stage>)``, so requests are attributed
by who made them. Only path-style addressing (``/bucket/key``) is understood, which is what
every client of the local stack is configured to use.

The proxy also has a gate for race scenarios: ``hold(client, predicate)`` parks the first
matching request of that client before it is forwarded, until the returned ``Hold`` is
released. See docs/adr/0040 and 0129.

Run standalone with ``python -m tidewater.stack.proxy --upstream HOST:PORT --listen engine=0``.
"""

from __future__ import annotations

import argparse
import html
import json
import os
import re
import select
import signal
import socket
import sys
import threading
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass
from enum import StrEnum
from pathlib import Path

from tidewater.core.errors import EnvironmentProblemError, UsageError
from tidewater.core.protocols import Clock, Meter, Stage, StoreOp
from tidewater.core.units import MIB
from tidewater.meter.meter import RequestMeter
from tidewater.stack.forward import FORWARD, Action, Decision, Exchange, ForwardingServer, ProxiedRequest
from tidewater.store.clock import SystemClock

Query = Mapping[str, tuple[str, ...]]
Classified = tuple[StoreOp, str]

_BUCKET_SUBRESOURCES: frozenset[str] = frozenset(
    {
        "accelerate",
        "acl",
        "cors",
        "encryption",
        "lifecycle",
        "location",
        "logging",
        "notification",
        "object-lock",
        "ownershipControls",
        "policy",
        "policyStatus",
        "publicAccessBlock",
        "replication",
        "requestPayment",
        "tagging",
        "versioning",
        "website",
    }
)
_STAGES: Mapping[StoreOp, Stage] = {
    StoreOp.PUT: Stage.WRITE,
    StoreOp.COPY: Stage.WRITE,
    StoreOp.MULTIPART: Stage.WRITE,
    StoreOp.GET: Stage.READ,
    StoreOp.HEAD: Stage.READ,
    StoreOp.LIST: Stage.LIST,
    StoreOp.DELETE: Stage.DELETE,
}
SETTLE_LIMIT_S = 30.0
"""How long the store may take to answer the requests under way when they are to be counted."""
REPEAT_WAIT_S = 5.0
"""How long a client that closed its parked request may take to send it again."""
_WRITE_OPS: frozenset[StoreOp] = frozenset({StoreOp.PUT, StoreOp.COPY, StoreOp.MULTIPART})
_DELETE_KEY = re.compile(r"<Key>([^<]*)</Key>")
_DROP = Decision(Action.DROP)
_FORWARD_AND_CAPTURE = Decision(capture_request_bytes=4 * MIB)


def split_path(path: str) -> tuple[str, str]:
    """Split a path-style request path into (bucket, key). Either may be empty."""
    bucket, _, key = path.lstrip("/").partition("/")
    return bucket, key


def _classify_get(bucket: str, key: str, query: Query, headers: Mapping[str, str]) -> Classified:
    del headers
    if not bucket:
        return StoreOp.LIST, "ListBuckets"
    if key:
        return (StoreOp.LIST, "ListParts") if "uploadId" in query else (StoreOp.GET, "GetObject")
    if "uploads" in query:
        return StoreOp.LIST, "ListMultipartUploads"
    if "versions" in query:
        return StoreOp.LIST, "ListObjectVersions"
    if _BUCKET_SUBRESOURCES & query.keys():
        return StoreOp.GET, "GetBucketSubresource"
    return StoreOp.LIST, "ListObjectsV2" if query.get("list-type") == ("2",) else "ListObjects"


def _classify_head(bucket: str, key: str, query: Query, headers: Mapping[str, str]) -> Classified:
    del bucket, query, headers
    return StoreOp.HEAD, "HeadObject" if key else "HeadBucket"


def _classify_put(bucket: str, key: str, query: Query, headers: Mapping[str, str]) -> Classified:
    del bucket
    if not key:
        return StoreOp.PUT, "PutBucketSubresource" if query else "CreateBucket"
    copy = "x-amz-copy-source" in headers
    if "partNumber" in query or "uploadId" in query:
        return StoreOp.MULTIPART, "UploadPartCopy" if copy else "UploadPart"
    return (StoreOp.COPY, "CopyObject") if copy else (StoreOp.PUT, "PutObject")


def _classify_post(bucket: str, key: str, query: Query, headers: Mapping[str, str]) -> Classified:
    del bucket, key, headers
    if "delete" in query:
        return StoreOp.DELETE, "DeleteObjects"
    if "uploads" in query:
        return StoreOp.MULTIPART, "CreateMultipartUpload"
    if "uploadId" in query:
        return StoreOp.MULTIPART, "CompleteMultipartUpload"
    return StoreOp.PUT, "PostObject"


def _classify_delete(bucket: str, key: str, query: Query, headers: Mapping[str, str]) -> Classified:
    del bucket, headers
    if not key:
        return StoreOp.DELETE, "DeleteBucket"
    return StoreOp.DELETE, "AbortMultipartUpload" if "uploadId" in query else "DeleteObject"


_CLASSIFIERS: Mapping[str, Callable[[str, str, Query, Mapping[str, str]], Classified]] = {
    "GET": _classify_get,
    "HEAD": _classify_head,
    "PUT": _classify_put,
    "POST": _classify_post,
    "DELETE": _classify_delete,
}


def classify(request: ProxiedRequest) -> Classified:
    """Classify an S3 request into a ``StoreOp`` and the S3 API operation name.

    Bucket-level calls map to the closest object-level class of the R2 price page:
    listings (ListBuckets, ListObjects, ListObjectsV2, ListMultipartUploads, ListParts) are
    ``list``; CreateBucket and bucket configuration writes are ``put``; HeadBucket is
    ``head``; bucket configuration reads are ``get``; DeleteBucket, multi-object delete and
    AbortMultipartUpload are ``delete``. A multi-object delete is one request.
    """
    classifier = _CLASSIFIERS.get(request.method)
    if classifier is None:
        return StoreOp.GET, "Other"
    bucket, key = split_path(request.path)
    return classifier(bucket, key, request.query, request.headers)


@dataclass(frozen=True, slots=True)
class S3Record:
    """One S3 request the store answered, as the proxy saw it. Kept in memory for the harness.

    ``status`` is the store's own answer: what took effect there is on record even when the
    client was gone before the answer. ``client_status`` is what the client was sent, 0 when
    it did not get the whole answer.
    ``bytes_in`` and ``bytes_out`` are body bytes on the wire. ``payload_bytes`` is the object
    data a write carried: the ``x-amz-decoded-content-length`` header when the client used the
    ``aws-chunked`` framing, otherwise ``bytes_in``. ``upload_id`` ties the requests of one
    multipart upload together. ``deleted_keys`` lists the keys a multi-object delete asked to remove (the request is
    still one request). Whether each key was removed is in the response, which is not parsed.
    """

    seq: int
    client: str
    api: str
    op: StoreOp
    bucket: str
    key: str
    status: int
    client_status: int
    bytes_in: int
    bytes_out: int
    latency_ns: int
    payload_bytes: int = 0
    upload_id: str = ""
    deleted_keys: tuple[str, ...] = ()


def multi_delete_keys(body: bytes) -> tuple[str, ...]:
    """Object keys named in the XML body of a multi-object delete request."""
    return tuple(html.unescape(key) for key in _DELETE_KEY.findall(body.decode(errors="replace")))


class HoldEnd(StrEnum):
    """How a hold ended: opened by the test, given up with its process, given up by the client
    whose request was parked, or run out of time."""

    RELEASED = "released"
    DISCARDED = "discarded"
    ABANDONED = "abandoned"
    EXPIRED = "expired"


class Hold:
    """Parks the first matching request of one listener, and every repeat of that request.

    A client that gets no answer closes its connection and sends the request again (seen
    after 3 s for a delete and 10 s for an upload). The repeats wait like the first one: a
    repeat that went through would let the client go on while the test takes it for parked.
    A request whose client has left is dropped. When the last one has left and no repeat
    comes within ``REPEAT_WAIT_S``, the client has given up and may be doing something else:
    the hold ends as abandoned.

    ``release`` forwards what is parked, ``discard`` drops it unforwarded. The first end
    counts, and after it the hold parks nothing. ``timeout_s`` runs once, from the first
    request: a repeat does not start it again.
    """

    def __init__(
        self, client: str, predicate: Callable[[ProxiedRequest], bool], timeout_s: float, clock: Clock
    ) -> None:
        self.client = client
        self._timeout_s = timeout_s
        self._predicate = predicate
        self._clock = clock
        self._ends_at_ms = 0
        self._changed = threading.Condition()
        self._request: ProxiedRequest | None = None
        self._parked: dict[int, ProxiedRequest] = {}
        self._bells: set[int] = set()
        """One event descriptor per waiting thread, rung when the hold ends."""
        self._ended: HoldEnd | None = None

    def takes(self, request: ProxiedRequest) -> bool:
        """Whether ``request`` is to be parked here. The first one that is defines the repeats."""
        with self._changed:
            if self._ended is not None or request.client != self.client:
                return False
            if self._request is None and self._predicate(request):
                self._request = request
                self._ends_at_ms = self._clock.now_ms() + round(self._timeout_s * 1000)
            first = self._request
            if first is None or (request.method, request.target) != (first.method, first.target):
                return False
            self._parked[id(request)] = request
            self._changed.notify_all()
            return True

    def park(self, request: ProxiedRequest) -> bool:
        """Called on the thread of a request taken here: wait for the end of the hold or for
        the client to leave. True when the request is to be forwarded."""
        bell = os.eventfd(0)
        try:
            with self._changed:
                self._bells.add(bell)
                if self._ended is not None:
                    os.eventfd_write(bell, 1)
            left_ms = max(0, self._ends_at_ms - self._clock.now_ms())
            events = _events(request.connection, left_ms, bell)
        finally:
            with self._changed:
                self._bells.discard(bell)
            os.close(bell)
        with self._changed:
            if not events:
                self._end(HoldEnd.EXPIRED)
            if request.connection is not None and request.connection.fileno() in events:
                self._client_left(request)
                return False
            return self._ended in (HoldEnd.RELEASED, HoldEnd.EXPIRED)

    def _client_left(self, request: ProxiedRequest) -> None:
        """Stay until the client has sent its request again, and end the hold when it does not."""
        del self._parked[id(request)]
        self._changed.notify_all()
        if not self._changed.wait_for(lambda: self._parked or self._ended is not None, REPEAT_WAIT_S):
            self._end(HoldEnd.ABANDONED)

    def _decided(self) -> bool:
        """False between a client's leaving and its repeat, when it may as well have given up."""
        if self._ended is not None or self._request is None:
            return True
        return any(not _events(request.connection, 0) for request in self._parked.values())

    def wait_reached(self, timeout: float) -> bool:
        """True once a request is (or was) parked here. Returns early when the hold has ended."""
        with self._changed:
            self._changed.wait_for(lambda: self._request is not None or self._ended is not None, timeout)
            return self._request is not None

    def stands(self) -> bool:
        """Whether the hold has not ended. A client that has just left is given the time to repeat."""
        with self._changed:
            self._changed.wait_for(self._decided)
            return self._ended is None

    def _end(self, how: HoldEnd) -> None:
        with self._changed:
            if self._ended is None:
                self._ended = how
                for bell in self._bells:
                    os.eventfd_write(bell, 1)
                self._changed.notify_all()

    def release(self) -> None:
        """Forward what is parked. A client that has given up is not released: see ``stands``."""
        if self.stands():
            self._end(HoldEnd.RELEASED)

    def discard(self) -> None:
        self._end(HoldEnd.DISCARDED)

    @property
    def request(self) -> ProxiedRequest | None:
        """The parked request, once one has arrived."""
        return self._request

    @property
    def ended(self) -> HoldEnd | None:
        """How the hold ended, or None while it stands."""
        return self._ended

    @property
    def expired(self) -> bool:
        """True when the request went on because the hold timed out, not because of ``release``."""
        return self._ended is HoldEnd.EXPIRED


def _events(connection: socket.socket | None, timeout_ms: int, bell: int | None = None) -> frozenset[int]:
    """The descriptors on which something happened: ``bell`` was rung, or the client closed
    ``connection``. A request body that waits to be read there is not an event."""
    poller = select.poll()
    if bell is not None:
        poller.register(bell, select.POLLIN)
    if connection is not None:
        poller.register(connection, select.POLLRDHUP)
    return frozenset(descriptor for descriptor, _event in poller.poll(timeout_ms))


class S3Proxy:
    """Counting S3 proxy: classification, metering, per-client records and the hold gate."""

    def __init__(
        self,
        upstream: tuple[str, int],
        meter: Meter,
        *,
        clock: Clock | None = None,
        upstream_timeout_s: float = 120.0,
    ) -> None:
        self._meter = meter
        self._clock = clock or SystemClock()
        self._server = ForwardingServer(upstream, self, upstream_timeout_s=upstream_timeout_s)
        self._lock = threading.Lock()
        self._records: list[S3Record] = []
        self._holds: list[Hold] = []
        self._operations: dict[str, str] = {}
        self._labels: dict[int, str] = {}

    def add_listener(self, client: str, port: int = 0) -> int:
        """Start a listener whose requests are attributed to ``client``. Returns its port."""
        return self._server.add_listener(client, port)

    def hang_up(self, client: str) -> None:
        """End every hold of ``client`` and cut its connections. See ``ForwardingServer.hang_up``."""
        self._discard_holds(client)
        self._server.hang_up(client)

    def remove_listener(self, client: str) -> None:
        """End every hold of ``client`` and close its port."""
        self._discard_holds(client)
        self._server.remove_listener(client)

    def _discard_holds(self, client: str) -> None:
        with self._lock:
            holds = [hold for hold in self._holds if hold.client == client]
        for hold in holds:
            hold.discard()

    @property
    def ports(self) -> dict[str, int]:
        return self._server.ports

    def settle(self, timeout: float = 5.0) -> bool:
        """Wait until every answered request has been recorded. See ``ForwardingServer.settle``."""
        return self._server.settle(timeout)

    def stop(self) -> None:
        """Drop every parked request and stop every listener."""
        for client in self.ports:
            self._discard_holds(client)
        self._server.stop()

    def set_operation(self, client: str, operation: str | None) -> None:
        """Attribute the client's following requests to ``<client>:<operation>`` in the meter.

        ``None`` returns to the bare client label.
        """
        with self._lock:
            if operation is None:
                self._operations.pop(client, None)
            else:
                self._operations[client] = f"{client}:{operation}"

    def hold(self, client: str, predicate: Callable[[ProxiedRequest], bool], *, timeout_s: float = 60.0) -> Hold:
        """Park the first request on ``client``'s listener for which ``predicate`` is true.

        The request and its repeats wait before anything is sent upstream. They continue when
        the returned hold is released or after ``timeout_s`` (then ``Hold.expired`` is true),
        so a forgotten hold cannot hang an engine forever. They are dropped when the hold is
        discarded, which hanging up on the client and stopping the proxy do as well.
        """
        if timeout_s <= 0:
            raise UsageError("hold timeout must be positive")
        if client not in self.ports:
            raise UsageError(f"cannot hold requests of {client!r}: it has no listener")
        hold = Hold(client, predicate, timeout_s, self._clock)
        with self._lock:
            self._holds = [standing for standing in self._holds if standing.ended is None]
            self._holds.append(hold)
        return hold

    def decide(self, request: ProxiedRequest) -> Decision:
        with self._lock:
            self._labels[id(request)] = self._operations.get(request.client, request.client)
            hold = next((h for h in self._holds if h.takes(request)), None)
        if hold is not None and not hold.park(request):
            return _DROP
        if request.method == "POST" and "delete" in request.query:
            return _FORWARD_AND_CAPTURE
        return FORWARD

    def completed(self, exchange: Exchange) -> None:
        request = exchange.request
        with self._lock:
            operation = self._labels.pop(id(request), request.client)
        if exchange.upstream_status == 0:
            return
        op, api = classify(request)
        bucket, key = split_path(request.path)
        decoded = request.headers.get("x-amz-decoded-content-length", "")
        payload = int(decoded) if decoded.isdigit() else exchange.bytes_in
        with self._lock:
            self._records.append(
                S3Record(
                    seq=len(self._records),
                    client=request.client,
                    api=api,
                    op=op,
                    bucket=bucket,
                    key=key,
                    status=exchange.upstream_status,
                    client_status=exchange.status,
                    bytes_in=exchange.bytes_in,
                    bytes_out=exchange.bytes_out,
                    latency_ns=exchange.latency_ns,
                    payload_bytes=payload,
                    upload_id=next(iter(request.query.get("uploadId", ())), ""),
                    deleted_keys=multi_delete_keys(exchange.request_body) if api == "DeleteObjects" else (),
                )
            )
        nbytes = payload if op in _WRITE_OPS else exchange.bytes_out
        with self._meter.scope(operation, _STAGES[op]):
            self._meter.record(op, f"{bucket}/{key}", nbytes, exchange.latency_ns)

    def records(self, *, client: str | None = None) -> tuple[S3Record, ...]:
        """Requests forwarded so far, in completion order, optionally for one client."""
        with self._lock:
            snapshot = tuple(self._records)
        return snapshot if client is None else tuple(r for r in snapshot if r.client == client)

    def settled_records(self, *, client: str | None = None) -> tuple[S3Record, ...]:
        """``records`` once every request under way now is on record, for whoever judges or counts by them."""
        if not self.settle(SETTLE_LIMIT_S):
            raise EnvironmentProblemError(
                f"the object store left a request unanswered for {SETTLE_LIMIT_S:g} s, so what was done is not known"
            )
        return self.records(client=client)

    def clear_records(self) -> None:
        with self._lock:
            self._records.clear()


def under(prefix: str, *, method: str | None = None) -> Callable[[ProxiedRequest], bool]:
    """Predicate for ``hold``: the object key contains ``prefix`` (and the method matches)."""

    def predicate(request: ProxiedRequest) -> bool:
        return prefix in split_path(request.path)[1] and (method is None or request.method == method)

    return predicate


def _parse_listen(values: Sequence[str]) -> dict[str, int]:
    listeners: dict[str, int] = {}
    for value in values:
        label, separator, port = value.partition("=")
        if not separator or not label or not port.isdigit():
            raise UsageError(f"--listen expects LABEL=PORT, got {value!r}")
        listeners[label] = int(port)
    return listeners


def main(argv: Sequence[str] | None = None, *, stop: threading.Event | None = None) -> int:
    """Run the proxy until SIGTERM or SIGINT, then optionally export the recorded events."""
    parser = argparse.ArgumentParser(prog="python -m tidewater.stack.proxy", description=__doc__)
    parser.add_argument("--upstream", required=True, help="S3 endpoint to forward to, HOST:PORT")
    parser.add_argument("--listen", action="append", required=True, help="LABEL=PORT; port 0 picks a free one")
    parser.add_argument("--export", type=Path, help="write the events here as gzip JSON lines on exit")
    parser.add_argument("--max-export-bytes", type=int, default=5_000_000)
    args = parser.parse_args(argv)
    host, _, port = args.upstream.rpartition(":")
    if not host or not port.isdigit():
        raise UsageError(f"--upstream expects HOST:PORT, got {args.upstream!r}")
    stop = stop or threading.Event()
    if threading.current_thread() is threading.main_thread():
        for signum in (signal.SIGTERM, signal.SIGINT):
            signal.signal(signum, lambda *_: stop.set())
    meter = RequestMeter()
    proxy = S3Proxy((host, int(port)), meter)
    try:
        for label, listen_port in _parse_listen(args.listen).items():
            proxy.add_listener(label, listen_port)
        sys.stdout.write(json.dumps({"listening": proxy.ports}) + "\n")
        sys.stdout.flush()
        stop.wait()
    finally:
        proxy.stop()
    if args.export is not None:
        payload, _ = meter.export_jsonl_gz(args.max_export_bytes)
        args.export.write_bytes(payload)
    return 0


if __name__ == "__main__":
    sys.exit(main())
