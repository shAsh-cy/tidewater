"""Test doubles shared by the store, Iceberg and engine tests."""

from __future__ import annotations

from collections import Counter
from collections.abc import Iterator
from contextlib import contextmanager
from dataclasses import dataclass, field

from tidewater.core.protocols import Stage, StoreOp


@dataclass
class RecordingMeter:
    """A Meter that keeps every record with the scope it was made in."""

    records: list[tuple[StoreOp, str, int, str, Stage | None]] = field(default_factory=list)
    scopes: list[tuple[str, Stage]] = field(default_factory=list)
    _stack: list[tuple[str, Stage]] = field(default_factory=list)

    @contextmanager
    def scope(self, operation: str, stage: Stage) -> Iterator[None]:
        self._stack.append((operation, stage))
        self.scopes.append((operation, stage))
        try:
            yield
        finally:
            self._stack.pop()

    def record(self, op: StoreOp, path: str, nbytes: int, latency_ns: int) -> None:
        assert latency_ns >= 0
        operation, stage = self._stack[-1] if self._stack else ("", None)
        self.records.append((op, path, nbytes, operation, stage))

    def ops(self) -> list[StoreOp]:
        return [record[0] for record in self.records]

    def count(self, op: StoreOp) -> int:
        return sum(1 for record in self.records if record[0] is op)

    @property
    def counts(self) -> dict[StoreOp, int]:
        """Requests by kind. A kind that was never requested has no key."""
        return dict(Counter(record[0] for record in self.records))

    @property
    def paths(self) -> list[tuple[StoreOp, str]]:
        return [(record[0], record[1]) for record in self.records]

    def reset(self) -> None:
        self.records.clear()


@dataclass
class ScriptedFaults:
    """A FaultPolicy that raises the queued exception for the next matching request."""

    queued: list[tuple[StoreOp, str, Exception]] = field(default_factory=list)
    seen: list[tuple[StoreOp, str]] = field(default_factory=list)

    def fail_next(self, op: StoreOp, path_part: str, error: Exception) -> None:
        self.queued.append((op, path_part, error))

    def before(self, op: StoreOp, path: str) -> None:
        self.seen.append((op, path))
        for index, (wanted_op, path_part, error) in enumerate(self.queued):
            if wanted_op is op and path_part in path:
                del self.queued[index]
                raise error
