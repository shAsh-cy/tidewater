"""Fault injection through wrappers around the catalog, the object store and the clock.

Production code carries no fault flags. A ``FaultInjector`` is the ``FaultPolicy`` of a
``FaultyStore`` and is also asked by ``FaultyCatalog`` before and after every commit. Faults
are armed on the maintainer's handles only; the harness's own writers and readers use clean
handles on the same warehouse.
"""

from __future__ import annotations

from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass
from enum import StrEnum

from pyiceberg.table.update import TableRequirement, TableUpdate

from tidewater.core.errors import AmbiguousCommitError, PermanentStoreError, TransientStoreError, UsageError
from tidewater.core.protocols import Catalog, Clock, StoreOp, TableState

METADATA_MARKER = "/metadata/"


class SimulatedCrash(BaseException):
    """The process dies here. Derives from BaseException so that no handler in the code under
    test can swallow it; the harness catches it and abandons the run."""


class FaultKind(StrEnum):
    CRASH_AFTER_DATA = "crash-after-data"
    CRASH_AFTER_MANIFESTS = "crash-after-manifests"
    CRASH_AFTER_COMMIT = "crash-after-commit"
    AMBIGUOUS_COMMIT = "ambiguous-commit"
    AMBIGUOUS_THEN_OUTAGE = "ambiguous-commit-outage"
    CONFLICT = "conflict"
    STORE_TRANSIENT = "store-transient"
    STORE_PERMANENT = "store-permanent"
    CLOCK_SKEW = "clock-skew"


_STORE_ERRORS: Mapping[FaultKind, type[Exception]] = {
    FaultKind.STORE_TRANSIENT: TransientStoreError,
    FaultKind.STORE_PERMANENT: PermanentStoreError,
}


@dataclass(slots=True)
class ArmedFault:
    """One fault waiting to fire ``remaining`` times.

    Store faults fire on requests of kind ``op`` (any kind when None) whose path contains
    ``path_part``.
    """

    kind: FaultKind
    remaining: int = 1
    op: StoreOp | None = None
    path_part: str = ""


class FaultInjector:
    """Holds the armed faults of one maintainer and fires them at the matching point.

    Crash points are recognized from the traffic itself: "after data files are written" is
    the first metadata write or commit call that follows a data file write; "after manifests
    are written" is the entry of the commit call; "after the commit" is its return.
    """

    def __init__(self, interloper: Callable[[], None] | None = None) -> None:
        self._interloper = interloper
        self._armed: list[ArmedFault] = []
        self._data_puts = 0
        self._outage = False
        self.fired: list[FaultKind] = []

    def arm(self, fault: ArmedFault) -> None:
        if fault.remaining < 1:
            raise UsageError("a fault must be armed to fire at least once")
        if fault.kind is FaultKind.CLOCK_SKEW:
            raise UsageError("clock skew is set on the SkewedClock, not armed")
        self._armed.append(fault)

    def disarm(self) -> None:
        self._armed.clear()
        self._data_puts = 0
        self._outage = False

    def armed(self) -> Sequence[ArmedFault]:
        return tuple(self._armed)

    def before(self, op: StoreOp, path: str) -> None:
        """FaultPolicy: called by FaultyStore before every request."""
        if op is StoreOp.PUT:
            self._before_put(path)
        for fault in self._armed:
            if fault.kind in _STORE_ERRORS and fault.op in (None, op) and fault.path_part in path:
                self._consume(fault)
                raise _STORE_ERRORS[fault.kind](f"injected {fault.kind.value} on {op.value} {path}")

    def before_commit(self) -> None:
        if self._data_puts and self._take(FaultKind.CRASH_AFTER_DATA):
            raise SimulatedCrash("crash after data files were written, before the commit")
        if self._take(FaultKind.CRASH_AFTER_MANIFESTS):
            raise SimulatedCrash("crash after manifests were written, before the commit")
        if self._take(FaultKind.CONFLICT) and self._interloper is not None:
            self._interloper()

    def after_commit(self) -> None:
        self._data_puts = 0
        if self._take(FaultKind.CRASH_AFTER_COMMIT):
            raise SimulatedCrash("crash after the commit, before cleanup")
        if self._take(FaultKind.AMBIGUOUS_COMMIT):
            raise AmbiguousCommitError("injected: the commit was applied but the response was lost")
        if self._take(FaultKind.AMBIGUOUS_THEN_OUTAGE):
            self._outage = True
            raise AmbiguousCommitError("injected: the commit was applied, then the catalog became unreachable")

    def before_load(self) -> None:
        """While an outage lasts, the maintainer cannot reload the table."""
        if self._outage:
            raise TransientStoreError("injected: the catalog is unreachable")

    def end_outage(self) -> None:
        """The harness ends the outage when the phase in which it began is over."""
        self._outage = False

    def _before_put(self, path: str) -> None:
        if METADATA_MARKER not in path:
            self._data_puts += 1
        elif self._data_puts and self._take(FaultKind.CRASH_AFTER_DATA):
            raise SimulatedCrash("crash after data files were written, before the commit")

    def _take(self, kind: FaultKind) -> bool:
        for fault in self._armed:
            if fault.kind is kind:
                self._consume(fault)
                return True
        return False

    def _consume(self, fault: ArmedFault) -> None:
        fault.remaining -= 1
        self.fired.append(fault.kind)
        if fault.remaining <= 0:
            self._armed.remove(fault)


class FaultyCatalog:
    """A Catalog that asks the injector before and after each commit.

    An ambiguous commit is a real one: the inner catalog applies it, then the caller sees
    AmbiguousCommitError. A definite conflict is also real: the injector lets another writer
    commit first, and the inner catalog then rejects the stale requirement.
    """

    def __init__(self, inner: Catalog, injector: FaultInjector) -> None:
        self._inner = inner
        self._injector = injector

    def load(self, identifier: str) -> TableState:
        self._injector.before_load()
        return self._inner.load(identifier)

    def commit(
        self,
        identifier: str,
        requirements: Sequence[TableRequirement],
        updates: Sequence[TableUpdate],
    ) -> TableState:
        self._injector.before_commit()
        state = self._inner.commit(identifier, requirements, updates)
        self._injector.after_commit()
        return state

    def table_locations(self) -> Mapping[str, str]:
        return self._inner.table_locations()


class SkewedClock:
    """The maintainer's view of "now": the shared clock plus a bounded offset."""

    def __init__(self, inner: Clock, max_skew_ms: int) -> None:
        self._inner = inner
        self._max_skew_ms = max_skew_ms
        self._skew_ms = 0

    @property
    def skew_ms(self) -> int:
        return self._skew_ms

    @property
    def max_skew_ms(self) -> int:
        return self._max_skew_ms

    def set_skew(self, skew_ms: int) -> None:
        if abs(skew_ms) > self._max_skew_ms:
            raise UsageError(f"clock skew {skew_ms} ms is outside the configured bound of {self._max_skew_ms} ms")
        self._skew_ms = skew_ms

    def now_ms(self) -> int:
        return self._inner.now_ms() + self._skew_ms

    def sleep_ms(self, duration_ms: int) -> None:
        self._inner.sleep_ms(duration_ms)
