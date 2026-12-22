"""A record of what happened to stored objects, and a request tally for the maintainer.

The journal is how the harness knows which objects were deleted, by whom, and how old they
were (invariants I4 and I8), and whether anything already stored changed since the last
check, which decides how much has to be read again.
"""

from __future__ import annotations

from collections.abc import Callable, Iterator, Mapping, Sequence
from contextlib import contextmanager
from dataclasses import dataclass, field

from pyiceberg.table.update import TableRequirement, TableUpdate

from tidewater.core.errors import ObjectNotFoundError
from tidewater.core.plan import Requests
from tidewater.core.protocols import Catalog, Clock, ObjectStore, Stage, StoreOp, TableState
from tidewater.core.types import ObjectInfo
from tidewater.meter.meter import count_requests
from tidewater.meter.prices import DEFAULT_CLASSES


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


@dataclass(frozen=True, slots=True)
class Listing:
    """A complete listing of a maintainer: what it returned, and the metadata file that was
    current when it ended."""

    paths: tuple[str, ...]
    metadata_location: str


@dataclass(frozen=True, slots=True)
class OwnCommit:
    """A commit of a maintainer that the catalog applied: the table it left, and the table as
    the maintainer had last loaded it when it sent the commit, at step ``sent_at``."""

    after: TableState
    loaded: TableState | None
    sent_at: int


class _Recorder:
    """The inner catalog for one commit attempt: reports the commit when it is applied, which
    for a commit that lands late is after ``commit`` has raised."""

    def __init__(self, inner: Catalog, record: Callable[[TableState], None]) -> None:
        self._inner = inner
        self._record = record

    def load(self, identifier: str) -> TableState:
        return self._inner.load(identifier)

    def commit(
        self, identifier: str, requirements: Sequence[TableRequirement], updates: Sequence[TableUpdate]
    ) -> TableState:
        after = self._inner.commit(identifier, requirements, updates)
        self._record(after)
        return after

    def table_locations(self) -> Mapping[str, str]:
        return self._inner.table_locations()


class JournalCatalog:
    """The catalog of one maintainer. ``through`` puts what injects faults around the real one,
    ``step`` tells the current step."""

    def __init__(
        self, inner: Catalog, through: Callable[[Catalog], Catalog], commits: list[OwnCommit], step: Callable[[], int]
    ) -> None:
        self._inner = inner
        self._through = through
        self._commits = commits
        self._step = step
        self._loaded: TableState | None = None

    def load(self, identifier: str) -> TableState:
        self._loaded = self._through(self._inner).load(identifier)
        return self._loaded

    def commit(
        self, identifier: str, requirements: Sequence[TableRequirement], updates: Sequence[TableUpdate]
    ) -> TableState:
        loaded, sent_at = self._loaded, self._step()
        recorder = _Recorder(self._inner, lambda after: self._commits.append(OwnCommit(after, loaded, sent_at)))
        return self._through(recorder).commit(identifier, requirements, updates)

    def table_locations(self) -> Mapping[str, str]:
        return self._through(self._inner).table_locations()


class JournalStore:
    """Passes every request through and reports deletes and overwrites to the journal.

    ``listed`` is called with the paths of a listing when a listing has returned its last object and before the caller
    learns that it is complete: what happens in it happens while the listing runs.
    """

    def __init__(
        self,
        inner: ObjectStore,
        journal: StorageJournal,
        by: str,
        clock: Clock,
        listed: Callable[[tuple[str, ...]], None] | None = None,
    ) -> None:
        self._inner = inner
        self._journal = journal
        self._by = by
        self._clock = clock
        self._listed = listed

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
        paths: list[str] = []
        for info in self._inner.list(prefix):
            paths.append(info.path)
            yield info
        if self._listed is not None:
            self._listed(tuple(paths))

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
    """A Meter that keeps running totals by request class.

    The classes are the object-store convention the meter counts by when no price table is
    given (``meter.prices.DEFAULT_CLASSES``); the meter package owns the price tables.
    """

    requests: Requests = field(default_factory=Requests)

    @contextmanager
    def scope(self, operation: str, stage: Stage) -> Iterator[None]:
        del operation, stage
        yield

    def record(self, op: StoreOp, path: str, nbytes: int, latency_ns: int) -> None:
        del path, latency_ns
        self.requests = self.requests.plus(count_requests([(op, nbytes)], DEFAULT_CLASSES))
