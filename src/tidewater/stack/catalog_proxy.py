"""REST reverse proxy in front of the Iceberg catalog, with a commit fault hook.

Faults are armed by the harness and consumed by table commit requests (section 5.4):

- ambiguous commit: the commit is forwarded and applied by the catalog, then the client
  either loses its connection or receives an error status instead of the answer;
- definite failure: the client receives 409 and the catalog never sees the request.

A fault has fired only when that is what happened. A commit that did not arrive whole, or that
the catalog refused, leaves the fault armed for the next one, and the client gets the catalog's
own answer.

Each listener carries a client label, so the harness can aim a fault at one client and
tell the clients' requests apart afterwards.
"""

from __future__ import annotations

import json
import re
import threading
from collections.abc import Mapping
from dataclasses import dataclass
from enum import StrEnum

from tidewater.core.errors import UsageError
from tidewater.stack.forward import (
    FORWARD,
    Action,
    Decision,
    Exchange,
    ForwardingServer,
    ProxiedRequest,
    succeeded,
)

_TABLE_COMMIT = re.compile(r"/v1/(?:.+/)?namespaces/(?P<namespace>[^/]+)/tables/(?P<table>[^/]+)$")
_TRANSACTION_COMMIT = re.compile(r"/v1/(?:.+/)?transactions/commit$")
_NAMESPACE_SEPARATOR = "\x1f"
_DROPPED_HEADERS: frozenset[str] = frozenset({"accept-encoding"})


class FaultKind(StrEnum):
    AMBIGUOUS_DROP = "ambiguous-drop"
    AMBIGUOUS_STATUS = "ambiguous-status"
    DEFINITE_CONFLICT = "definite-conflict"


def commit_target(request: ProxiedRequest) -> str | None:
    """The table a commit request addresses, as ``namespace.table``.

    Returns ``""`` for a multi-table transaction commit (the tables are in the body, which
    the proxy does not parse) and ``None`` when the request is not a commit.
    """
    if request.method != "POST":
        return None
    match = _TABLE_COMMIT.search(request.path)
    if match is not None:
        namespace = match["namespace"].replace(_NAMESPACE_SEPARATOR, ".")
        return f"{namespace}.{match['table']}"
    return "" if _TRANSACTION_COMMIT.search(request.path) else None


CONFLICT_STATUS = 409
_STATUS_ERROR_TYPES: Mapping[int, str] = {
    500: "InternalServerError",
    502: "BadGatewayException",
    503: "ServiceUnavailableException",
    504: "GatewayTimeoutException",
}
"""The error type the body names for each injected status, so body and status agree."""


def _error_body(status: int, kind: str, message: str) -> bytes:
    return json.dumps({"error": {"message": message, "type": kind, "code": status}}).encode()


class Fault:
    """An armed fault. ``fired`` counts the commits it has been applied to."""

    def __init__(self, client: str, kind: FaultKind, table: str | None, count: int, status: int) -> None:
        self.client = client
        self.kind = kind
        self.table = table
        self.status = status
        self._remaining = count
        self._fired = 0
        self._cancelled = False
        self._changed = threading.Condition()

    def take(self, client: str, target: str) -> bool:
        """Consume one application if this fault applies to the commit. ``conclude`` tells what became
        of it. Thread-safe."""
        with self._changed:
            armed = self._remaining > 0 and not self._cancelled
            applies = armed and client == self.client and self.table in (None, target)
            if applies:
                self._remaining -= 1
            return applies

    def conclude(self, exchange: Exchange) -> bool:
        """Whether the fault happened to the commit it was taken for. If not, it is armed again."""
        if self.kind is FaultKind.DEFINITE_CONFLICT:
            happened = exchange.status == CONFLICT_STATUS
        else:
            happened = succeeded(exchange.upstream_status)
        with self._changed:
            if happened:
                self._fired += 1
                self._changed.notify_all()
            else:
                self._remaining += 1
        return happened

    def cancel(self) -> None:
        with self._changed:
            self._cancelled = True

    @property
    def fired(self) -> int:
        with self._changed:
            return self._fired

    def wait_fired(self, timeout: float, *, times: int = 1) -> bool:
        """True once the fault has been fully applied to ``times`` commits."""
        with self._changed:
            return self._changed.wait_for(lambda: self._fired >= times, timeout)

    def decision(self) -> Decision:
        if self.kind is FaultKind.AMBIGUOUS_DROP:
            return Decision(Action.FORWARD_THEN_DROP)
        if self.kind is FaultKind.AMBIGUOUS_STATUS:
            kind = _STATUS_ERROR_TYPES.get(self.status, "InternalServerError")
            body = _error_body(self.status, kind, "injected: response withheld after commit")
            return Decision(Action.FORWARD_THEN_RESPOND, self.status, body)
        body = _error_body(
            CONFLICT_STATUS, "CommitFailedException", "injected: commit rejected before reaching the catalog"
        )
        return Decision(Action.RESPOND, CONFLICT_STATUS, body)


@dataclass(frozen=True, slots=True)
class CatalogRecord:
    """One catalog request as the proxy saw it.

    ``status`` is what the client received (0 when the connection was dropped) and
    ``upstream_status`` what the catalog answered (0 when it was not asked).
    ``commit_target`` is ``None`` for requests that are not commits. ``fault`` is the fault that
    happened to the commit.
    """

    seq: int
    client: str
    method: str
    path: str
    status: int
    upstream_status: int
    latency_ns: int
    commit_target: str | None
    fault: FaultKind | None


class CatalogProxy:
    """Labelled listeners in front of the catalog, request records and commit faults."""

    def __init__(self, upstream: tuple[str, int], *, upstream_timeout_s: float = 120.0) -> None:
        self._server = ForwardingServer(
            upstream, self, upstream_timeout_s=upstream_timeout_s, drop_request_headers=_DROPPED_HEADERS
        )
        self._lock = threading.Lock()
        self._rewrites: dict[str, Decision] = {}
        self._faults: list[Fault] = []
        self._records: list[CatalogRecord] = []
        self._in_flight: dict[int, Fault] = {}

    def add_listener(self, client: str, port: int = 0) -> int:
        return self._server.add_listener(client, port)

    def hang_up(self, client: str) -> None:
        """Cut the connections of ``client``. See ``ForwardingServer.hang_up``."""
        self._server.hang_up(client)

    def remove_listener(self, client: str) -> None:
        """Close the port of ``client`` and forget its rewrite and its faults."""
        with self._lock:
            self._rewrites.pop(client, None)
            self._faults = [fault for fault in self._faults if fault.client != client]
        self._server.remove_listener(client)

    @property
    def ports(self) -> dict[str, int]:
        return self._server.ports

    def settle(self, timeout: float = 5.0) -> bool:
        """Wait until every answered request has been recorded. See ``ForwardingServer.settle``."""
        return self._server.settle(timeout)

    def stop(self) -> None:
        self._server.stop()

    def set_endpoint_rewrite(self, client: str, advertised: str, replacement: str) -> None:
        """Replace ``advertised`` with ``replacement`` in every answer sent to ``client``.

        The catalog tells clients which storage endpoint a table lives on. That is the
        endpoint the warehouse was created with, so without this every client that follows
        the catalog's advice would send its object-store requests through the catalog's own
        proxy listener and be counted as the catalog. The rewrite points each client at its
        own listener instead. Answers are unsigned JSON; ``Accept-Encoding`` is not passed
        on, so they arrive uncompressed.
        """
        old, new = advertised.encode(), replacement.encode()
        with self._lock:
            self._rewrites[client] = Decision(rewrite_response=lambda body: body.replace(old, new))

    def arm(
        self,
        client: str,
        kind: FaultKind,
        *,
        table: str | None = None,
        count: int = 1,
        status: int = 503,
    ) -> Fault:
        """Apply ``kind`` to the next ``count`` commits of ``client`` (to ``table`` if given).

        ``status`` is the error status an ``AMBIGUOUS_STATUS`` fault answers with.
        """
        if count < 1:
            raise UsageError("fault count must be at least 1")
        if not 500 <= status <= 599:
            raise UsageError("an ambiguous commit must answer with a 5xx status")
        fault = Fault(client, kind, table, count, status)
        with self._lock:
            self._faults.append(fault)
        return fault

    def decide(self, request: ProxiedRequest) -> Decision:
        target = commit_target(request)
        with self._lock:
            plain = self._rewrites.get(request.client, FORWARD)
            if target is None:
                return plain
            fault = next((f for f in self._faults if f.take(request.client, target)), None)
            if fault is None:
                return plain
            self._in_flight[id(request)] = fault
        return fault.decision()

    def completed(self, exchange: Exchange) -> None:
        request = exchange.request
        with self._lock:
            fault = self._in_flight.pop(id(request), None)
            if fault is not None and not fault.conclude(exchange):
                fault = None
            self._records.append(
                CatalogRecord(
                    seq=len(self._records),
                    client=request.client,
                    method=request.method,
                    path=request.path,
                    status=exchange.status,
                    upstream_status=exchange.upstream_status,
                    latency_ns=exchange.latency_ns,
                    commit_target=commit_target(request),
                    fault=fault.kind if fault is not None else None,
                )
            )

    def records(self, *, client: str | None = None) -> tuple[CatalogRecord, ...]:
        with self._lock:
            snapshot = tuple(self._records)
        return snapshot if client is None else tuple(r for r in snapshot if r.client == client)

    def clear_records(self) -> None:
        with self._lock:
            self._records.clear()
