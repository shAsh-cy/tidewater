"""Engines that check every delete against the table before they make it, and name what they
wanted to delete.

``ProvingEngine`` does the work of ``FullRewriteEngine`` in another order than the reference
engine: it loads the table before it is stepped, lists data and metadata separately, and
refuses a whole cleanup when one file fails its last check. ``Judgement`` says which files it
believes are unreferenced; all but the first member are mistakes the last check covers up.
"""

from __future__ import annotations

from collections.abc import Collection
from enum import StrEnum

from tests.harness.engines import DEFAULT_GRACE_MS, FullRewriteEngine, Phases, _PhasedRun
from tidewater.core.outcome import GroupOutcome, Outcome, OutcomeKind
from tidewater.core.protocols import MaintenanceEngine, MaintenanceRequest, MaintenanceRun, TableState
from tidewater.core.types import OpKind, Phase
from tidewater.harness.world import EngineFactory, EngineHandles
from tidewater.iceberg.metadata import MetadataReader
from tidewater.iceberg.reachability import reachable, snapshot_reachable


class Judgement(StrEnum):
    CORRECT = "correct"
    LOADED_AT_START = "loaded-at-start"
    """Cleanup judges by the table as it was before the run listed anything."""
    LOADED_BETWEEN_LISTINGS = "loaded-between-listings"
    """Cleanup judges by the table as it was between its first and its second listing."""
    DATA_LISTED_LAST = "data-listed-last"
    """The same, with the listing of the data files after the load that judges them."""
    OWN_MANIFESTS_ONLY = "own-manifests-only"
    """Expiry keeps only what the retained snapshots added themselves: carried manifests are forgotten."""
    HEAD_ONLY = "head-only"
    """Expiry keeps only what the head of main uses: tags and branches are forgotten."""


class Naming(StrEnum):
    PLAIN = "plain"
    NOTHING = "nothing"
    """The outcome does not say which files the run wanted."""
    ONE_SLASH = "one-slash"
    """Files are named ``file:/x`` where the table says ``file:///x``; both are one location (ADR 0071)."""


class ProvingEngine(FullRewriteEngine):
    judgement: Judgement = Judgement.CORRECT
    naming: Naming = Naming.PLAIN

    def start(self, request: MaintenanceRequest) -> MaintenanceRun:
        if request.op is OpKind.ORPHANS:
            return _PhasedRun(self._clean(request, self.handles.catalog.load(request.table)))
        if request.op is OpKind.EXPIRE:
            return _PhasedRun(self._expire_and_name(request))
        return super().start(request)

    def _named(self, paths: Collection[str]) -> tuple[str, ...]:
        if self.naming is Naming.NOTHING:
            return ()
        if self.naming is Naming.ONE_SLASH:
            return tuple(sorted(path.replace("file:///", "file:/") for path in paths))
        return tuple(sorted(paths))

    def _delete(self, op: OpKind, table: str, paths: Collection[str]) -> Outcome:
        """Look at the table once more; delete everything, or nothing when one file is in use."""
        store = self.handles.store
        in_use = reachable(self.handles.catalog.load(table), store).all_paths() & set(paths)
        kind = OutcomeKind.SAFETY_ABORT if in_use else OutcomeKind.COMMITTED
        gone = () if in_use else tuple(sorted(path for path in paths if store.exists(path)))
        for path in gone:
            store.delete(path)
        named = self._named(paths)
        group = GroupOutcome("files", kind, f"{len(in_use)} file(s) in use", files_removed=named)
        return Outcome(op, kind, group.reason, planned_actions=1, groups=(group,), files_deleted=gone)

    # --- orphan cleanup ------------------------------------------------------------------

    def _clean(self, request: MaintenanceRequest, at_start: TableState) -> Phases:
        store, catalog = self.handles.store, self.handles.catalog
        location = at_start.metadata.location.rstrip("/")
        parts = ["data", "metadata"]
        if self.judgement is Judgement.DATA_LISTED_LAST:
            parts.reverse()
        listed = list(store.list(f"{location}/{parts[0]}/"))
        yield Phase.READ
        between = catalog.load(request.table)
        listed += store.list(f"{location}/{parts[1]}/")
        yield Phase.PLAN
        by_judgement = {
            Judgement.LOADED_AT_START: at_start,
            Judgement.LOADED_BETWEEN_LISTINGS: between,
            Judgement.DATA_LISTED_LAST: between,
        }
        judged = by_judgement.get(self.judgement) or catalog.load(request.table)
        live = reachable(judged, store).all_paths()
        cutoff = self.handles.clock.now_ms() - int(request.options.get("grace_ms", DEFAULT_GRACE_MS))
        wanted = [info.path for info in listed if info.path not in live and info.created_ms < cutoff]
        yield Phase.VALIDATE
        if not wanted:
            return Outcome(OpKind.ORPHANS, OutcomeKind.NOTHING_TO_DO, "every old file is in use")
        return self._delete(OpKind.ORPHANS, request.table, wanted)

    # --- expiry --------------------------------------------------------------------------

    def _kept(self, state: TableState) -> frozenset[str]:
        store = self.handles.store
        everything = reachable(state, store)
        if self.judgement is Judgement.HEAD_ONLY:
            head = snapshot_reachable(state, store, [state.metadata.current_snapshot_id or 0])
            return head.all_paths() | everything.metadata_files
        if self.judgement is not Judgement.OWN_MANIFESTS_ONLY:
            return everything.all_paths()
        reader = MetadataReader(state.metadata, store)
        kept = set(everything.metadata_files | everything.manifest_lists)
        for snapshot in state.metadata.snapshots:
            for manifest in reader.manifest_list(snapshot):
                if manifest.added_snapshot_id == snapshot.snapshot_id:
                    kept.add(manifest.manifest_path)
                    kept.update(entry.data_file.file_path for entry in reader.entries(manifest))
        return frozenset(kept)

    def _expire_and_name(self, request: MaintenanceRequest) -> Phases:
        """Drop the snapshots without deleting a file, then judge and delete the files."""
        store, catalog = self.handles.store, self.handles.catalog
        before = catalog.load(request.table)
        yield Phase.PLAN
        outcome = yield from self._drop_snapshots(request)
        if outcome.kind is not OutcomeKind.COMMITTED:
            return outcome
        after = catalog.load(request.table)
        gone = {s.snapshot_id for s in before.metadata.snapshots} - {s.snapshot_id for s in after.metadata.snapshots}
        used = snapshot_reachable(before, store, sorted(gone)).all_paths()
        wanted = used - self._kept(after)
        yield Phase.VALIDATE
        return self._delete(OpKind.EXPIRE, request.table, wanted)

    def _still_reachable(self, state: TableState) -> frozenset[str]:
        """What the inherited expiry must not delete: here everything, files are judged later."""
        store = self.handles.store
        return frozenset(info.path for info in store.list(state.metadata.location.rstrip("/") + "/"))

    def _drop_snapshots(self, request: MaintenanceRequest) -> Phases:
        return (yield from super()._expire(request))


def proving(judgement: Judgement = Judgement.CORRECT, naming: Naming = Naming.PLAIN) -> EngineFactory:
    """A factory for the engine with one way to judge files and one way to name them."""

    def factory(handles: EngineHandles) -> MaintenanceEngine:
        engine = ProvingEngine(handles, name=f"proving-{judgement}-{naming}")
        engine.judgement, engine.naming = judgement, naming
        return engine

    return factory
