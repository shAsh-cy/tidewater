"""Protocols every layer builds against. Implementations live in the layer that owns the I/O.

core performs no I/O. It imports PyIceberg's public metadata models and pyarrow's
Table only as data types for these signatures (docs/adr/0002).
"""

from __future__ import annotations

from collections.abc import Iterator, Mapping, Sequence
from contextlib import AbstractContextManager
from dataclasses import dataclass, field
from enum import StrEnum
from typing import Any, Protocol, runtime_checkable

import pyarrow as pa
from pyiceberg.table.metadata import TableMetadata
from pyiceberg.table.update import TableRequirement, TableUpdate

from tidewater.core.outcome import Outcome
from tidewater.core.types import ObjectInfo, OpKind, Phase


class Clock(Protocol):
    def now_ms(self) -> int:
        """Milliseconds since the Unix epoch."""
        ...

    def sleep_ms(self, duration_ms: int) -> None:
        """Wait. Virtual clocks advance instead of blocking."""
        ...


class IdSource(Protocol):
    """Source of every identifier and random draw, so runs can be deterministic."""

    def uuid(self) -> str: ...

    def snapshot_id(self) -> int: ...

    def attempt_id(self) -> str: ...

    def random(self) -> float:
        """Uniform draw in [0, 1), used for retry jitter."""
        ...


@runtime_checkable
class ObjectStore(Protocol):
    """Byte storage addressed by full location strings as they appear in table metadata.

    Raises ObjectNotFoundError, TransientStoreError or PermanentStoreError.
    ``list`` yields every object whose path starts with ``prefix``; an exception
    part way through means the listing is incomplete.
    """

    def put(self, path: str, data: bytes) -> None: ...

    def get(self, path: str) -> bytes: ...

    def get_range(self, path: str, offset: int, length: int) -> bytes: ...

    def head(self, path: str) -> ObjectInfo: ...

    def exists(self, path: str) -> bool: ...

    def list(self, prefix: str) -> Iterator[ObjectInfo]: ...

    def delete(self, path: str) -> None: ...


class StoreOp(StrEnum):
    PUT = "put"
    GET = "get"
    HEAD = "head"
    LIST = "list"
    DELETE = "delete"
    COPY = "copy"
    MULTIPART = "multipart"


class Stage(StrEnum):
    PLAN = "plan"
    READ = "read"
    WRITE = "write"
    MANIFEST = "manifest"
    COMMIT = "commit"
    LIST = "list"
    DELETE = "delete"
    OTHER = "other"


class Meter(Protocol):
    """Records storage requests, attributed to the operation and stage in scope."""

    def scope(self, operation: str, stage: Stage) -> AbstractContextManager[None]: ...

    def record(self, op: StoreOp, path: str, nbytes: int, latency_ns: int) -> None: ...


@dataclass(frozen=True, slots=True)
class TableState:
    """A table as loaded from the catalog at one moment."""

    identifier: str
    metadata: TableMetadata
    metadata_location: str


class Catalog(Protocol):
    """Catalog facade: load, compare-and-swap commit, and the table locations it knows.

    ``commit`` raises CommitConflictError when the catalog definitely rejected the
    requirements, and AmbiguousCommitError when the outcome is unknown.
    """

    def load(self, identifier: str) -> TableState: ...

    def commit(
        self,
        identifier: str,
        requirements: Sequence[TableRequirement],
        updates: Sequence[TableUpdate],
    ) -> TableState: ...

    def table_locations(self) -> Mapping[str, str]:
        """Identifier to location for every table in the catalog (section 3.7 nesting check)."""
        ...


OPTION_OLDER_THAN_AGE_MS = "older_than_age_ms"
OPTION_OLDER_THAN_TIMESTAMP_MS = "older_than_timestamp_ms"
OPTION_OLDER_THAN_MS = "older_than_ms"


@dataclass(frozen=True, slots=True)
class MaintenanceRequest:
    """One maintenance call.

    Common ``options`` keys: ``target_file_size_bytes``, ``min_input_files``,
    ``retain_last``, ``grace_ms``, ``max_delete_fraction``, ``allow_delete`` and the expiry
    cutoff. Every engine documents the keys it honours on its class.

    The expiry cutoff has two keys with one meaning each (docs/adr/0077):

    - ``older_than_age_ms``: an age. Snapshots committed more than this many milliseconds
      before the engine's clock reads now are candidates.
    - ``older_than_timestamp_ms``: an absolute time in milliseconds since the Unix epoch.
      Snapshots committed before it are candidates.

    A request gives at most one of them. An engine that cannot honour the one it is given
    refuses the request and says why; it never reads one as the other.

    ``older_than_ms`` is deprecated. It keeps the meaning it had per engine: an age for the
    reference engine, an absolute time for the Zamboni, iceberg-go and PyIceberg adapters.

    ``partitions`` restricts the call to the named partitions. An engine that cannot
    restrict the operation refuses the request instead of acting on the whole table.
    """

    table: str
    op: OpKind
    partitions: tuple[str, ...] | None = None
    options: Mapping[str, Any] = field(default_factory=dict)


class MaintenanceRun(Protocol):
    """A maintenance call split into phases so other commits can land between them."""

    def step(self) -> Phase | None:
        """Run the next phase and return it, or None when the run has finished."""
        ...

    def outcome(self) -> Outcome:
        """The classified result. Valid once ``step`` has returned None."""
        ...


def drive(run: MaintenanceRun) -> Outcome:
    """Run every phase back to back and return the outcome."""
    while run.step() is not None:
        pass
    return run.outcome()


class MaintenanceEngine(Protocol):
    name: str
    version: str

    def capabilities(self) -> frozenset[OpKind]: ...

    def start(self, request: MaintenanceRequest) -> MaintenanceRun: ...


@dataclass(frozen=True, slots=True)
class WriteResult:
    committed: bool
    snapshot_id: int | None = None
    reason: str = ""
    written_paths: tuple[str, ...] = ()


class DeleteMode(StrEnum):
    POSITION = "position"
    EQUALITY = "equality"
    DELETION_VECTOR = "deletion-vector"


class Writer(Protocol):
    """A table writer under test. Rows carry a unique int64 key column named ``k``."""

    name: str

    def append(self, table: str, rows: pa.Table) -> WriteResult: ...

    def delete(self, table: str, keys: Sequence[int], mode: DeleteMode) -> WriteResult: ...

    def upsert(self, table: str, rows: pa.Table, mode: DeleteMode) -> WriteResult: ...


class Reader(Protocol):
    """An independent reader.

    ``read`` raises exactly two errors, both from ``core.errors``:

    - ``ReaderUnsupportedError``: the reader has no support for something this state uses
      (for example equality deletes). A limit of the reader; a check may tolerate it.
    - ``ReadFailedError``: the reader supports the state and the read failed (a missing
      data file, a corrupt manifest, a storage error). A result about the table.

    An implementation wraps whatever its library raises in one of the two and never lets
    a library error through. When in doubt it raises ``ReadFailedError``: reporting a real
    failure as a tolerated limit hides it.
    """

    name: str

    def read(self, state: TableState, snapshot_id: int | None = None) -> pa.Table: ...
