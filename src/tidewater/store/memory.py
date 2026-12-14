"""An object store held in memory, for probes and tests that need no file system."""

from __future__ import annotations

from collections.abc import Iterator

from tidewater.core.deterministic import ManualClock
from tidewater.core.errors import ObjectNotFoundError
from tidewater.core.types import ObjectInfo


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
