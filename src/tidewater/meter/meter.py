"""Request meter: records every storage request with the operation and stage in scope.

Paths are never stored. Each event keeps a short SHA-256 prefix of the path, which is
enough to tell objects apart in an export without leaking partition values or file names.
"""

from __future__ import annotations

import gzip
import hashlib
import io
import json
import threading
import time
from collections.abc import Callable, Iterator, Sequence
from contextlib import contextmanager
from dataclasses import dataclass

from tidewater.core.errors import UsageError
from tidewater.core.protocols import Stage, StoreOp
from tidewater.meter.prices import PriceTable

UNSCOPED_OPERATION = "unscoped"
EXPORT_FORMAT_VERSION = 1
_PATH_TAG_HEX = 12
_WRITE_OPS: frozenset[StoreOp] = frozenset({StoreOp.PUT, StoreOp.COPY, StoreOp.MULTIPART})
_READ_OPS: frozenset[StoreOp] = frozenset({StoreOp.GET, StoreOp.HEAD, StoreOp.LIST})


def path_tag(path: str) -> str:
    """Short stable tag for a path: the first hex digits of its SHA-256."""
    return hashlib.sha256(path.encode()).hexdigest()[:_PATH_TAG_HEX]


@dataclass(frozen=True, slots=True)
class MeterEvent:
    """One recorded request."""

    seq: int
    op: StoreOp
    nbytes: int
    latency_ns: int
    operation: str
    stage: Stage
    path_tag: str

    def to_dict(self) -> dict[str, object]:
        return {
            "seq": self.seq,
            "op": self.op.value,
            "nbytes": self.nbytes,
            "latency_ns": self.latency_ns,
            "operation": self.operation,
            "stage": self.stage.value,
            "path": self.path_tag,
        }


@dataclass(frozen=True, slots=True)
class OpTotals:
    """Request count, bytes and summed latency for one group of events."""

    count: int = 0
    nbytes: int = 0
    latency_ns: int = 0

    def plus(self, event: MeterEvent) -> OpTotals:
        return OpTotals(self.count + 1, self.nbytes + event.nbytes, self.latency_ns + event.latency_ns)


@dataclass(frozen=True, slots=True)
class Requests:
    """Request counts by billing class, shaped like the report schema's ``Requests``.

    ``bytes_written`` sums the bytes of put, copy and multipart requests. ``bytes_read``
    sums the bytes of get, head and list requests.
    """

    class_a: int = 0
    class_b: int = 0
    free_ops: int = 0
    bytes_read: int = 0
    bytes_written: int = 0

    def to_dict(self) -> dict[str, int]:
        return {
            "class_a": self.class_a,
            "class_b": self.class_b,
            "free_ops": self.free_ops,
            "bytes_read": self.bytes_read,
            "bytes_written": self.bytes_written,
        }

    def plus(self, other: Requests) -> Requests:
        return Requests(
            self.class_a + other.class_a,
            self.class_b + other.class_b,
            self.free_ops + other.free_ops,
            self.bytes_read + other.bytes_read,
            self.bytes_written + other.bytes_written,
        )


@dataclass(frozen=True, slots=True)
class ExportResult:
    """What a JSONL export contained. ``truncated`` is true when the size cap dropped events."""

    events_total: int
    events_written: int
    compressed_bytes: int
    truncated: bool


def requests_from_events(events: Sequence[MeterEvent], prices: PriceTable) -> Requests:
    """Convert events to billing-class counts and byte totals under one price table."""
    counts = {"a": 0, "b": 0, "free": 0}
    bytes_read = 0
    bytes_written = 0
    for event in events:
        counts[prices.classify(event.op)] += 1
        if event.op in _WRITE_OPS:
            bytes_written += event.nbytes
        elif event.op in _READ_OPS:
            bytes_read += event.nbytes
    return Requests(counts["a"], counts["b"], counts["free"], bytes_read, bytes_written)


class _ScopeFrame:
    __slots__ = ("child_ns", "operation", "stage", "started_ns")

    def __init__(self, operation: str, stage: Stage, started_ns: int) -> None:
        self.operation = operation
        self.stage = stage
        self.started_ns = started_ns
        self.child_ns = 0


class RequestMeter:
    """Thread-safe implementation of ``core.protocols.Meter``.

    ``scope`` is re-entrant and tracked per thread: the innermost scope of the calling
    thread labels the requests it records. Requests recorded outside any scope carry the
    operation ``"unscoped"`` and stage ``other``. Wall time is attributed to the stage of
    the innermost open scope, so nested scopes are not counted twice.
    """

    def __init__(self, *, monotonic_ns: Callable[[], int] = time.perf_counter_ns) -> None:
        self._monotonic_ns = monotonic_ns
        self._lock = threading.Lock()
        self._events: list[MeterEvent] = []
        self._wall_ns: dict[tuple[str, Stage], int] = {}
        self._local = threading.local()

    def _frames(self) -> list[_ScopeFrame]:
        frames: list[_ScopeFrame] | None = getattr(self._local, "frames", None)
        if frames is None:
            frames = []
            self._local.frames = frames
        return frames

    @contextmanager
    def scope(self, operation: str, stage: Stage) -> Iterator[None]:
        frames = self._frames()
        frame = _ScopeFrame(operation, stage, self._monotonic_ns())
        frames.append(frame)
        try:
            yield
        finally:
            frames.pop()
            elapsed = self._monotonic_ns() - frame.started_ns
            if frames:
                frames[-1].child_ns += elapsed
            own = max(0, elapsed - frame.child_ns)
            key = (operation, stage)
            with self._lock:
                self._wall_ns[key] = self._wall_ns.get(key, 0) + own

    def record(self, op: StoreOp, path: str, nbytes: int, latency_ns: int) -> None:
        frames = self._frames()
        operation, stage = (frames[-1].operation, frames[-1].stage) if frames else (UNSCOPED_OPERATION, Stage.OTHER)
        tag = path_tag(path)
        with self._lock:
            self._events.append(MeterEvent(len(self._events), op, nbytes, latency_ns, operation, stage, tag))

    def events(self, *, operation: str | None = None, stage: Stage | None = None) -> tuple[MeterEvent, ...]:
        """Recorded events in order, optionally filtered by operation and stage."""
        with self._lock:
            snapshot = tuple(self._events)
        return tuple(
            e
            for e in snapshot
            if (operation is None or e.operation == operation) and (stage is None or e.stage is stage)
        )

    def mark(self) -> int:
        """Number of events so far. Pass it to ``events_since`` to read only later events."""
        with self._lock:
            return len(self._events)

    def events_since(self, mark: int) -> tuple[MeterEvent, ...]:
        with self._lock:
            return tuple(self._events[mark:])

    def reset(self) -> None:
        """Forget all events and wall times."""
        with self._lock:
            self._events.clear()
            self._wall_ns.clear()

    def _totals(self, key: Callable[[MeterEvent], str]) -> dict[str, OpTotals]:
        totals: dict[str, OpTotals] = {}
        for event in self.events():
            name = key(event)
            totals[name] = totals.get(name, OpTotals()).plus(event)
        return totals

    def totals_by_operation(self) -> dict[str, OpTotals]:
        return self._totals(lambda e: e.operation)

    def totals_by_stage(self) -> dict[str, OpTotals]:
        return self._totals(lambda e: e.stage.value)

    def totals_by_store_op(self) -> dict[str, OpTotals]:
        return self._totals(lambda e: e.op.value)

    def requests(self, prices: PriceTable, *, operation: str | None = None, stage: Stage | None = None) -> Requests:
        """Billing-class counts and byte totals, optionally for one operation or stage."""
        return requests_from_events(self.events(operation=operation, stage=stage), prices)

    def wall_ms_by_stage(self, *, operation: str | None = None) -> dict[str, float]:
        """Milliseconds spent inside scopes, by stage, optionally for one operation."""
        with self._lock:
            items = list(self._wall_ns.items())
        result: dict[str, float] = {}
        for (op_name, stage), elapsed_ns in items:
            if operation is None or op_name == operation:
                result[stage.value] = result.get(stage.value, 0.0) + elapsed_ns / 1e6
        return result

    def export_jsonl_gz(self, max_bytes: int) -> tuple[bytes, ExportResult]:
        """Gzip-compressed JSON lines: one header line, then one line per event.

        When the compressed output would exceed ``max_bytes`` the newest events are dropped
        until it fits, and the header says so. The output is byte-for-byte reproducible.
        """
        events = self.events()
        lines = [json.dumps(e.to_dict(), sort_keys=True, separators=(",", ":")) for e in events]
        payload = _compress(len(events), lines)
        if len(payload) <= max_bytes:
            return payload, ExportResult(len(events), len(events), len(payload), truncated=False)
        low, high = 0, len(lines) - 1
        while low < high:
            middle = (low + high + 1) // 2
            if len(_compress(len(events), lines[:middle])) <= max_bytes:
                low = middle
            else:
                high = middle - 1
        payload = _compress(len(events), lines[:low])
        if len(payload) > max_bytes:
            raise UsageError(f"size cap of {max_bytes} bytes is too small for the export header")
        return payload, ExportResult(len(events), low, len(payload), truncated=True)


def _compress(events_total: int, lines: Sequence[str]) -> bytes:
    header = {
        "format": EXPORT_FORMAT_VERSION,
        "events_total": events_total,
        "events_written": len(lines),
        "truncated": len(lines) < events_total,
    }
    text = "\n".join([json.dumps(header, sort_keys=True, separators=(",", ":")), *lines]) + "\n"
    buffer = io.BytesIO()
    with gzip.GzipFile(fileobj=buffer, mode="wb", mtime=0) as stream:
        stream.write(text.encode())
    return buffer.getvalue()
