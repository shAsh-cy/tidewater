"""In-memory implementations of the core protocols, for tests and deterministic runs."""

from __future__ import annotations

import hashlib
from collections.abc import Iterator
from contextlib import contextmanager

from tidewater.core.errors import ObjectNotFoundError
from tidewater.core.protocols import Stage, StoreOp
from tidewater.core.types import ObjectInfo


class ManualClock:
    """A clock that moves only when told to."""

    def __init__(self, start_ms: int = 1_796_342_400_000) -> None:
        self._now_ms = start_ms

    def now_ms(self) -> int:
        return self._now_ms

    def sleep_ms(self, duration_ms: int) -> None:
        self.advance(duration_ms)

    def advance(self, duration_ms: int) -> None:
        if duration_ms < 0:
            raise ValueError("clock cannot move backwards")
        self._now_ms += duration_ms


class SeededIds:
    """Deterministic identifiers derived from a seed and a counter."""

    def __init__(self, seed: int = 0) -> None:
        self._seed = seed
        self._counter = 0

    def _digest(self, label: str) -> bytes:
        self._counter += 1
        return hashlib.sha256(f"{self._seed}:{label}:{self._counter}".encode()).digest()

    def uuid(self) -> str:
        h = self._digest("uuid").hex()
        return f"{h[0:8]}-{h[8:12]}-4{h[13:16]}-8{h[17:20]}-{h[20:32]}"

    def snapshot_id(self) -> int:
        return int.from_bytes(self._digest("snapshot")[:8], "big") >> 1 or 1

    def attempt_id(self) -> str:
        return self._digest("attempt").hex()[:16]

    def random(self) -> float:
        return int.from_bytes(self._digest("random")[:7], "big") / float(1 << 56)


class InMemoryStore:
    """ObjectStore held in a dict. Creation times come from the injected clock."""

    def __init__(self, clock: ManualClock | None = None) -> None:
        self._clock = clock or ManualClock()
        self._objects: dict[str, tuple[bytes, int]] = {}

    def put(self, path: str, data: bytes) -> None:
        self._objects[path] = (bytes(data), self._clock.now_ms())

    def get(self, path: str) -> bytes:
        return self._entry(path)[0]

    def get_range(self, path: str, offset: int, length: int) -> bytes:
        return self._entry(path)[0][offset : offset + length]

    def head(self, path: str) -> ObjectInfo:
        data, created = self._entry(path)
        return ObjectInfo(path=path, size_bytes=len(data), created_ms=created)

    def exists(self, path: str) -> bool:
        return path in self._objects

    def list(self, prefix: str) -> Iterator[ObjectInfo]:
        for path in sorted(self._objects):
            if path.startswith(prefix):
                data, created = self._objects[path]
                yield ObjectInfo(path=path, size_bytes=len(data), created_ms=created)

    def delete(self, path: str) -> None:
        self._objects.pop(path, None)

    def _entry(self, path: str) -> tuple[bytes, int]:
        try:
            return self._objects[path]
        except KeyError:
            raise ObjectNotFoundError(path) from None


class NullMeter:
    """A meter that records nothing."""

    @contextmanager
    def scope(self, operation: str, stage: Stage) -> Iterator[None]:
        del operation, stage
        yield

    def record(self, op: StoreOp, path: str, nbytes: int, latency_ns: int) -> None:
        del op, path, nbytes, latency_ns
