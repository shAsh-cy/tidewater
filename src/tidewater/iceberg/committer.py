"""The commit protocol (plan section 3.4): validate, build, compare-and-swap, retry.

Three outcomes of the catalog call are kept apart:

- success: the snapshot is committed;
- definite conflict: nothing was committed, the attempt's manifests are deleted, the loop
  reloads, validates again and rebuilds;
- ambiguous: the commit may have landed, so nothing written for the attempt is ever deleted.
  The table is reloaded and searched for the attempt id.

Once one attempt of a call ended ambiguously and has not been found, the call can only end
in success or in AmbiguousCommitError: whatever stops a later attempt (a store error, a
refusal, a validation conflict, an exhausted budget) is raised as AmbiguousCommitError with
the real error as its cause, because the earlier request may still be applied
(docs/adr/0070).
"""

from __future__ import annotations

import logging
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass, field
from types import MappingProxyType

from pyiceberg.table.refs import SnapshotRef, SnapshotRefType
from pyiceberg.table.snapshots import Snapshot
from pyiceberg.table.update import (
    AddSnapshotUpdate,
    AssertRefSnapshotId,
    AssertTableUUID,
    SetSnapshotRefUpdate,
    TableRequirement,
    TableUpdate,
)

import tidewater
from tidewater.core.errors import (
    AmbiguousCommitError,
    CommitConflictError,
    RefusedError,
    RetriesExhaustedError,
    StoreError,
    TidewaterError,
    UsageError,
)
from tidewater.core.protocols import Catalog, Clock, IdSource, Meter, ObjectStore, Stage, TableState
from tidewater.core.types import CommitResult, SnapshotChange
from tidewater.iceberg import compat
from tidewater.iceberg.metadata import DEFAULT_LIMITS, MetadataLimits, MetadataReader, SnapshotMemo
from tidewater.iceberg.snapshot_build import BuiltSnapshot, SnapshotBuilder, snapshot_timestamp_ms
from tidewater.iceberg.validation import check_rewrite

logger = logging.getLogger(__name__)

ATTEMPT_ID_PROPERTY = "tidewater.attempt-id"
RUN_ID_PROPERTY = "tidewater.run-id"
PLAN_SHA256_PROPERTY = "tidewater.plan-sha256"
VERSION_PROPERTY = "tidewater.version"
OPERATION_PROPERTY = "tidewater.operation"
SUPPORTED_WRITE_FORMAT = 2

MetadataChange = tuple[Sequence[TableRequirement], Sequence[TableUpdate]]
MetadataChangeBuilder = Callable[[TableState], MetadataChange | None]
"""Given freshly loaded state, the requirements and updates to commit, or None when the
state already is as wanted. It is called again after every conflict and ambiguous outcome,
so it must derive everything from the state it is given."""


@dataclass(frozen=True, slots=True)
class RetryPolicy:
    max_retries: int = 4
    min_wait_ms: int = 100
    max_wait_ms: int = 10_000
    total_timeout_ms: int = 60_000


@dataclass(frozen=True, slots=True)
class CommitSettings:
    """How a committer retries, what it stamps on snapshots and how much metadata it reads."""

    retry: RetryPolicy = field(default_factory=RetryPolicy)
    version: str = tidewater.__version__
    limits: MetadataLimits = DEFAULT_LIMITS


NOT_LOCATED: Mapping[str, str] = MappingProxyType({})


@dataclass(frozen=True, slots=True)
class _Request:
    """One ``commit`` call: the change and what is stamped on or known about it."""

    change: SnapshotChange
    run_id: str
    plan_sha256: str
    located: Mapping[str, str]


@dataclass(frozen=True, slots=True)
class MetadataCommitResult:
    """Result of ``Committer.commit_metadata``.

    ``committed`` is False when the builder found nothing to do on the first load.
    ``resolved_ambiguity`` is True when an attempt ended ambiguously and the reloaded state
    then needed no further change.
    """

    state: TableState
    attempts: int
    committed: bool
    resolved_ambiguity: bool = False


def backoff_ms(policy: RetryPolicy, retry_number: int, draw: float) -> int:
    """Wait before retry ``retry_number`` (1-based): exponential, capped, with jitter.

    The ceiling doubles from ``min_wait_ms`` up to ``max_wait_ms``; the wait is drawn
    between ``min_wait_ms`` and the ceiling.
    """
    ceiling = min(policy.max_wait_ms, policy.min_wait_ms * (1 << max(0, retry_number - 1)))
    return int(policy.min_wait_ms + draw * max(0, ceiling - policy.min_wait_ms))


class _RetryBudget:
    """Counts attempts and decides whether another one fits the policy."""

    def __init__(self, policy: RetryPolicy, clock: Clock, ids: IdSource) -> None:
        self._policy = policy
        self._clock = clock
        self._ids = ids
        self._started_ms = clock.now_ms()
        self.attempts = 0

    def start_attempt(self) -> int:
        self.attempts += 1
        return self.attempts

    def wait_or_raise(self, identifier: str, cause: Exception, *, unresolved: bool = False) -> None:
        """Sleep before the next attempt, or raise when the budget is spent.

        With ``unresolved`` ambiguous attempts outstanding the error is AmbiguousCommitError,
        because one of them may still land; otherwise RetriesExhaustedError.
        """
        wait = backoff_ms(self._policy, self.attempts, self._ids.random())
        elapsed = self._clock.now_ms() - self._started_ms
        if self.attempts > self._policy.max_retries:
            reason = f"{self.attempts} attempts failed"
        elif elapsed + wait > self._policy.total_timeout_ms:
            reason = f"total timeout of {self._policy.total_timeout_ms} ms reached after {self.attempts} attempts"
        else:
            self._clock.sleep_ms(wait)
            return
        if unresolved:
            raise AmbiguousCommitError(f"{identifier}: {reason}; an ambiguous attempt may still land") from cause
        raise RetriesExhaustedError(f"{identifier}: {reason}; last error: {cause}") from cause


@dataclass(slots=True)
class _AmbiguitySeen:
    """Whether an attempt of a metadata-only commit ended with an unknown outcome."""

    ambiguous: bool = False


def still_ambiguous(identifier: str, cause: Exception) -> AmbiguousCommitError:
    """The error for a call that stops while an ambiguous attempt of it may still land."""
    return AmbiguousCommitError(
        f"{identifier}: {type(cause).__name__}: {cause}; an earlier attempt ended ambiguously and may still land"
    )


@dataclass(frozen=True, slots=True)
class _Attempt:
    attempt_id: str
    built: BuiltSnapshot
    requirements: tuple[TableRequirement, ...]
    updates: tuple[TableUpdate, ...]
    tracked: bool = False
    """True when the caller located removed paths, so later calls may name the same manifests."""


def branch_head(state: TableState, branch: str) -> Snapshot | None:
    """The snapshot ``branch`` points at, or None when the branch does not exist yet."""
    reference = state.metadata.refs.get(branch)
    if reference is None:
        return None
    if reference.snapshot_ref_type != SnapshotRefType.BRANCH:
        raise UsageError(f"{branch!r} is a tag; snapshots are committed to branches")
    snapshot = state.metadata.snapshot_by_id(reference.snapshot_id)
    if snapshot is None:
        raise UsageError(f"branch {branch!r} points at missing snapshot {reference.snapshot_id}")
    return snapshot


def refuse_unsupported_format(state: TableState) -> None:
    """Tidewater writes manifests for format v2 only (docs/adr/0005, docs/adr/0012)."""
    version = state.metadata.format_version
    if version != SUPPORTED_WRITE_FORMAT:
        raise RefusedError(
            f"{state.identifier} is format v{version}; Tidewater commits file changes to format v2 tables only"
        )


def find_attempt(state: TableState, attempt_ids: Sequence[str]) -> Snapshot | None:
    """The snapshot, on any ref, whose summary carries one of ``attempt_ids``."""
    wanted = set(attempt_ids)
    for snapshot in state.metadata.snapshots:
        if compat.summary_properties(snapshot).get(ATTEMPT_ID_PROPERTY) in wanted:
            return snapshot
    return None


def _ref_update(branch: str, snapshot_id: int, existing: SnapshotRef | None) -> SetSnapshotRefUpdate:
    """Move the branch, keeping the retention settings it already has."""
    return SetSnapshotRefUpdate.model_validate(
        {
            "ref-name": branch,
            "type": "branch",
            "snapshot-id": snapshot_id,
            "max-ref-age-ms": existing.max_ref_age_ms if existing is not None else None,
            "max-snapshot-age-ms": existing.max_snapshot_age_ms if existing is not None else None,
            "min-snapshots-to-keep": existing.min_snapshots_to_keep if existing is not None else None,
        }
    )


@dataclass(slots=True)
class Committer:
    """Commits SnapshotChanges and metadata-only changes with validation and bounded retry.

    ``memo`` holds what earlier calls read about committed snapshots, so a run that
    validates and commits many changes against the same starting snapshot reads each
    snapshot's delta once (docs/adr/0100). Use one committer, or one memo, per run.
    """

    catalog: Catalog
    store: ObjectStore
    clock: Clock
    ids: IdSource
    meter: Meter
    settings: CommitSettings = field(default_factory=CommitSettings)
    memo: SnapshotMemo = field(default_factory=SnapshotMemo)

    def validate(self, identifier: str, change: SnapshotChange) -> None:
        """Run section 3.3 validation against the current head. Writes nothing.

        Raises ValidationConflictError naming the conflicting snapshot and paths.
        """
        state = self.catalog.load(identifier)
        self._validate(self._reader(state), state, change)

    def commit(
        self,
        identifier: str,
        change: SnapshotChange,
        *,
        run_id: str,
        plan_sha256: str = "",
        located: Mapping[str, str] = NOT_LOCATED,
    ) -> CommitResult:
        """Commit ``change`` as one snapshot on ``change.branch``.

        ``located`` maps removed paths to the manifest the caller read their entries from.
        It is a hint: only those manifests are opened to find the paths, and a path it does
        not cover, or covers wrongly, is searched for in every manifest.

        Raises ValidationConflictError (never retried), RetriesExhaustedError,
        AmbiguousCommitError (outcome unknown), RefusedError (format other than v2),
        PathSafetyError (a path outside the table) or UsageError. After an attempt of this
        call ended ambiguously, every error is raised as AmbiguousCommitError.
        """
        unresolved: dict[str, _Attempt] = {}
        request = _Request(change, run_id, plan_sha256, located)
        try:
            return self._commit_loop(identifier, request, unresolved)
        except AmbiguousCommitError:
            raise
        except Exception as err:
            if not unresolved:
                raise
            raise still_ambiguous(identifier, err) from err

    def _commit_loop(self, identifier: str, request: _Request, unresolved: dict[str, _Attempt]) -> CommitResult:
        """The retry loop. ``unresolved`` collects the attempts whose outcome is unknown."""
        change = request.change
        operation = change.summary.get(OPERATION_PROPERTY, change.operation)
        budget = _RetryBudget(self.settings.retry, self.clock, self.ids)
        while True:
            attempt_number = budget.start_attempt()
            with self.meter.scope(operation, Stage.MANIFEST):
                state = self._load(identifier, after_ambiguity=bool(unresolved))
                landed = self._landed(state, unresolved, attempt_number)
                if landed is not None:
                    return landed
                attempt = self._prepare(state, request, attempt_number)
            try:
                with self.meter.scope(operation, Stage.COMMIT):
                    self.catalog.commit(identifier, attempt.requirements, attempt.updates)
            except AmbiguousCommitError as err:
                unresolved[attempt.attempt_id] = attempt
                landed = self._landed(self._load(identifier, after_ambiguity=True), unresolved, attempt_number)
                if landed is not None:
                    return landed
                budget.wait_or_raise(identifier, err, unresolved=True)
            except CommitConflictError as err:
                self._discard_failed_attempt(attempt)
                budget.wait_or_raise(identifier, err, unresolved=bool(unresolved))
            else:
                return self._result(attempt, attempt.built.snapshot, attempt_number, resolved_ambiguity=False)

    def commit_metadata(
        self, identifier: str, build: MetadataChangeBuilder, *, operation: str = "metadata"
    ) -> MetadataCommitResult:
        """Commit a metadata-only change (for example snapshot expiry) with the same retry loop.

        ``build`` receives freshly loaded state and returns ``(requirements, updates)``, or
        None when there is nothing left to do. After a definite conflict the state is
        reloaded and ``build`` is called again. After an ambiguous outcome nothing can be
        searched for, so the state is reloaded and ``build`` decides: None means the change
        is in place. If the reload fails, or anything else goes wrong after an ambiguous
        attempt, AmbiguousCommitError is raised.
        """
        seen = _AmbiguitySeen()
        try:
            return self._metadata_loop(identifier, build, operation, seen)
        except AmbiguousCommitError:
            raise
        except Exception as err:
            if not seen.ambiguous:
                raise
            raise still_ambiguous(identifier, err) from err

    def _metadata_loop(
        self, identifier: str, build: MetadataChangeBuilder, operation: str, seen: _AmbiguitySeen
    ) -> MetadataCommitResult:
        budget = _RetryBudget(self.settings.retry, self.clock, self.ids)
        while True:
            attempts = budget.start_attempt()
            with self.meter.scope(operation, Stage.MANIFEST):
                state = self._load(identifier, after_ambiguity=seen.ambiguous)
                planned = build(state)
            if planned is None:
                return MetadataCommitResult(
                    state, attempts, committed=seen.ambiguous, resolved_ambiguity=seen.ambiguous
                )
            try:
                with self.meter.scope(operation, Stage.COMMIT):
                    committed = self.catalog.commit(identifier, planned[0], planned[1])
            except AmbiguousCommitError as err:
                seen.ambiguous = True
                reloaded = self._load(identifier, after_ambiguity=True)
                if build(reloaded) is None:
                    return MetadataCommitResult(reloaded, attempts, committed=True, resolved_ambiguity=True)
                budget.wait_or_raise(identifier, err, unresolved=True)
            except CommitConflictError as err:
                budget.wait_or_raise(identifier, err, unresolved=seen.ambiguous)
            else:
                return MetadataCommitResult(committed, attempts, committed=True)

    def _load(self, identifier: str, *, after_ambiguity: bool) -> TableState:
        """Load the table. After an ambiguous attempt a failed load leaves the outcome unknown."""
        if not after_ambiguity:
            return self.catalog.load(identifier)
        try:
            return self.catalog.load(identifier)
        except Exception as err:
            raise AmbiguousCommitError(
                f"{identifier}: cannot reload after an ambiguous commit: {type(err).__name__}: {err}"
            ) from err

    def _reader(self, state: TableState) -> MetadataReader:
        return MetadataReader(state.metadata, self.store, self.settings.limits, self.memo)

    def _validate(self, reader: MetadataReader, state: TableState, change: SnapshotChange) -> None:
        if change.validation is None:
            return
        head = branch_head(state, change.branch)
        check_rewrite(reader, change.validation, head.snapshot_id if head is not None else None)

    def _prepare(self, state: TableState, request: _Request, attempt_number: int) -> _Attempt:
        """Validate against ``state`` and write the attempt's manifests. Runs on every attempt."""
        change = request.change
        refuse_unsupported_format(state)
        parent = branch_head(state, change.branch)
        reader = self._reader(state)
        self._validate(reader, state, change)
        attempt_id = self.ids.attempt_id()
        located = {path: self.memo.current_manifest(manifest) for path, manifest in request.located.items()}
        builder = SnapshotBuilder(reader, self.ids, self._new_snapshot_id(state), located)
        properties = {
            **change.summary,
            RUN_ID_PROPERTY: request.run_id,
            PLAN_SHA256_PROPERTY: request.plan_sha256,
            ATTEMPT_ID_PROPERTY: attempt_id,
            VERSION_PROPERTY: self.settings.version,
        }
        try:
            built = builder.build(
                change,
                parent,
                timestamp_ms=snapshot_timestamp_ms(self.clock.now_ms(), parent),
                attempt_number=attempt_number,
                properties=properties,
            )
        except TidewaterError:
            # Nothing was sent to the catalog, so what was written is unreferenced.
            self._delete_unreferenced(builder.written)
            raise
        requirements: tuple[TableRequirement, ...] = (
            AssertTableUUID(uuid=state.metadata.table_uuid),
            AssertRefSnapshotId.model_validate({"ref": change.branch, "snapshot-id": built.parent_snapshot_id}),
        )
        updates: tuple[TableUpdate, ...] = (
            AddSnapshotUpdate(snapshot=built.snapshot),
            _ref_update(change.branch, built.snapshot.snapshot_id, state.metadata.refs.get(change.branch)),
        )
        return _Attempt(attempt_id, built, requirements, updates, tracked=bool(request.located))

    def _new_snapshot_id(self, state: TableState) -> int:
        while True:
            candidate = self.ids.snapshot_id()
            if state.metadata.snapshot_by_id(candidate) is None:
                return candidate

    def _landed(self, state: TableState, unresolved: dict[str, _Attempt], attempts: int) -> CommitResult | None:
        """Success if a snapshot carries the id of an attempt whose outcome was ambiguous."""
        if not unresolved:
            return None
        snapshot = find_attempt(state, list(unresolved))
        if snapshot is None:
            return None
        attempt = unresolved[compat.summary_properties(snapshot)[ATTEMPT_ID_PROPERTY]]
        return self._result(attempt, snapshot, attempts, resolved_ambiguity=True)

    def _result(
        self, attempt: _Attempt, snapshot: Snapshot, attempts: int, *, resolved_ambiguity: bool
    ) -> CommitResult:
        if attempt.tracked:
            self.memo.moved.update(attempt.built.rewritten)
        return CommitResult(
            snapshot_id=snapshot.snapshot_id,
            sequence_number=snapshot.sequence_number or 0,
            attempts=attempts,
            attempt_id=attempt.attempt_id,
            resolved_ambiguity=resolved_ambiguity,
            written_metadata_paths=attempt.built.written_paths,
        )

    def _discard_failed_attempt(self, attempt: _Attempt) -> None:
        """Delete the manifests of an attempt the catalog definitely rejected.

        Only ever called for a definite conflict. After an ambiguous outcome the attempt's
        files must stay, because the commit may have landed.
        """
        self._delete_unreferenced(attempt.built.written_paths)

    def _delete_unreferenced(self, paths: Sequence[str]) -> None:
        for path in paths:
            try:
                self.store.delete(path)
            except StoreError as err:
                # The file stays behind as an orphan; orphan cleanup removes it later.
                logger.warning("could not delete unreferenced metadata file %s: %s", path, type(err).__name__)
