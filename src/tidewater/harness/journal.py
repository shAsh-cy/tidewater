"""A record of what happened to stored objects, and a request tally for the maintainer.

The journal is how the harness knows which objects were deleted, by whom, and how old they
were (invariants I4 and I8), and whether anything already stored changed since the last
check, which decides how much has to be read again.
"""

from __future__ import annotations

from collections.abc import Iterator
from contextlib import contextmanager
from dataclasses import dataclass, field

from tidewater.core.errors import ObjectNotFoundError
from tidewater.core.protocols import Clock, ObjectStore, Stage, StoreOp
from tidewater.core.types import ObjectInfo


@dataclass(frozen=True, slots=True)
class Deletion:
    """One delete request. ``created_ms`` is None when the object did not exist."""

    path: str
    by: str
    at_ms: int
    created_ms: int | None
    size_bytes: int


@dataclass(slots=True)
class StorageJournal:
    """Deletions and overwrites seen on the journaled handles."""

    deletions: list[Deletion] = field(default_factory=list)
    puts: list[tuple[str, str]] = field(default_factory=list)
    """Every object written through a journaled handle: path and who wrote it."""
    mutations: int = 0
    """Counts deletes and overwrites of existing objects; plain new objects do not count."""

    def record_delete(self, deletion: Deletion) -> None:
        self.deletions.append(deletion)
        if deletion.created_ms is not None:
            self.mutations += 1

    def record_overwrite(self) -> None:
        self.mutations += 1


class JournalStore:
    """Passes every request through and reports deletes and overwrites to the journal."""

    def __init__(self, inner: ObjectStore, journal: StorageJournal, by: str, clock: Clock) -> None:
        self._inner = inner
        self._journal = journal
        self._by = by
        self._clock = clock

    def put(self, path: str, data: bytes) -> None:
        existed = self._inner.exists(path)
        self._inner.put(path, data)
        self._journal.puts.append((path, self._by))
        if existed:
            self._journal.record_overwrite()

    def get(self, path: str) -> bytes:
        return self._inner.get(path)

    def get_range(self, path: str, offset: int, length: int) -> bytes:
        return self._inner.get_range(path, offset, length)

    def head(self, path: str) -> ObjectInfo:
        return self._inner.head(path)

    def exists(self, path: str) -> bool:
        return self._inner.exists(path)

    def list(self, prefix: str) -> Iterator[ObjectInfo]:
        return self._inner.list(prefix)

    def delete(self, path: str) -> None:
        try:
            info: ObjectInfo | None = self._inner.head(path)
        except ObjectNotFoundError:
            info = None
        self._inner.delete(path)
        self._journal.record_delete(
            Deletion(
                path=path,
                by=self._by,
                at_ms=self._clock.now_ms(),
                created_ms=info.created_ms if info is not None else None,
                size_bytes=info.size_bytes if info is not None else 0,
            )
        )


@dataclass(slots=True)
class RequestTally:
    """A Meter that keeps running totals by R2 request class.

    PUT, LIST, COPY and multipart calls are Class A; GET and HEAD are Class B; DELETE is
    free. The meter package owns the price tables; this tally only counts.
    """

    class_a: int = 0
    class_b: int = 0
    free_ops: int = 0
    bytes_read: int = 0
    bytes_written: int = 0

    @contextmanager
    def scope(self, operation: str, stage: Stage) -> Iterator[None]:
        del operation, stage
        yield

    def record(self, op: StoreOp, path: str, nbytes: int, latency_ns: int) -> None:
        del path, latency_ns
        if op in (StoreOp.GET, StoreOp.HEAD):
            self.class_b += 1
            self.bytes_read += nbytes
        elif op is StoreOp.DELETE:
            self.free_ops += 1
        else:
            self.class_a += 1
            self.bytes_written += nbytes
