"""A catalog double that follows a script of commit results."""

from __future__ import annotations

from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass, field

from pyiceberg.table.update import TableRequirement, TableUpdate

from tidewater.core.errors import AmbiguousCommitError, CommitConflictError
from tidewater.core.protocols import Catalog, TableState

Script = str | Callable[[], None]


@dataclass
class ScriptedCatalog:
    """Wraps a Catalog and plays one scripted action per commit call.

    A callable runs first (a concurrent writer) and the commit then goes through;
    ``"conflict"`` rejects; ``"ambiguous-landed"`` commits and then reports an unknown
    outcome; ``"ambiguous-lost"`` reports an unknown outcome without committing;
    ``"ambiguous-late"`` does the same but applies the commit just before the load after
    next; ``"ambiguous-held"`` reports an unknown outcome and keeps the request in flight
    until ``deliver`` applies it.

    Loads can be scripted too. ``load_faults`` are raised by the next loads in order (None
    lets one through). With ``fail_loads_after_commit`` every load after the first commit
    call fails, so an unknown outcome cannot be resolved. ``after_commit`` actions run once
    each, one per load that follows a commit call (a concurrent change between attempts).
    """

    inner: Catalog
    script: list[Script] = field(default_factory=list)
    load_faults: list[Exception | None] = field(default_factory=list)
    fail_loads_after_commit: bool = False
    after_commit: list[Callable[[], None]] = field(default_factory=list)
    commit_calls: int = 0
    load_calls: int = 0
    _late: list[tuple[int, Callable[[], object]]] = field(default_factory=list)
    _held: list[Callable[[], object]] = field(default_factory=list)

    def deliver(self) -> None:
        """The catalog now applies the request it was holding."""
        self._held.pop(0)()

    def load(self, identifier: str) -> TableState:
        self.load_calls += 1
        if self.fail_loads_after_commit and self.commit_calls > 0:
            raise ConnectionError("scripted: catalog unreachable")
        if self.load_faults:
            fault = self.load_faults.pop(0)
            if fault is not None:
                raise fault
        for entry in list(self._late):
            if self.load_calls >= entry[0]:
                self._late.remove(entry)
                entry[1]()
        if self.after_commit and self.commit_calls > 0:
            self.after_commit.pop(0)()
        return self.inner.load(identifier)

    def commit(
        self, identifier: str, requirements: Sequence[TableRequirement], updates: Sequence[TableUpdate]
    ) -> TableState:
        self.commit_calls += 1
        action = self.script.pop(0) if self.script else "pass"
        if callable(action):
            action()
        elif action == "conflict":
            raise CommitConflictError("scripted conflict")
        elif action == "ambiguous-landed":
            self.inner.commit(identifier, requirements, updates)
            raise AmbiguousCommitError("scripted timeout after the commit landed")
        elif action == "ambiguous-lost":
            raise AmbiguousCommitError("scripted timeout, commit lost")
        elif action == "ambiguous-late":
            self._late.append((self.load_calls + 2, lambda: self.inner.commit(identifier, requirements, updates)))
            raise AmbiguousCommitError("scripted timeout, commit lands later")
        elif action == "ambiguous-held":
            self._held.append(lambda: self.inner.commit(identifier, requirements, updates))
            raise AmbiguousCommitError("scripted timeout, request still in flight")
        return self.inner.commit(identifier, requirements, updates)

    def table_locations(self) -> Mapping[str, str]:
        return self.inner.table_locations()
