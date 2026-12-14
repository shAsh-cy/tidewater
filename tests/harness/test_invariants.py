"""Each invariant holds on a good input and fires on a bad one."""

from __future__ import annotations

import dataclasses
import io
from typing import Any

import pyarrow as pa
import pyarrow.parquet as pq
import pytest

from tests.harness.conftest import WorldMaker, version_id
from tidewater.core.errors import EnvironmentProblemError, ReaderUnsupportedError, ReadFailedError, UsageError
from tidewater.core.invariants import READER_DISAGREEMENT
from tidewater.core.outcome import GroupOutcome, Outcome, OutcomeKind
from tidewater.core.protocols import DeleteMode, TableState
from tidewater.core.types import ObjectInfo, OpKind
from tidewater.harness import invariants as inv
from tidewater.harness import ops, workloads
from tidewater.harness.canonical import RowDiff, canonicalize, diff_rows
from tidewater.harness.journal import Deletion
from tidewater.harness.manifests import Entry, ManifestStore
from tidewater.harness.readers import PanelRead, ReaderPanel
from tidewater.harness.world import World

DAY = workloads.MS_PER_DAY


def rows(keys: list[int], rev: int = 0) -> pa.Table:
    return canonicalize(workloads.build_rows(keys, [rev] * len(keys), [0] * len(keys)))


def deletion(path: str, *, at_ms: int, created_ms: int | None) -> Deletion:
    return Deletion(path=path, by="engine-0", at_ms=at_ms, created_ms=created_ms, size_bytes=10)


class TestRowInvariants:
    def test_i1_and_i2_pass_on_equal_rows(self) -> None:
        assert inv.i1_logical_content(3, "duckdb", 1, RowDiff()) == []
        assert inv.i2_time_travel(3, "duckdb", 1, RowDiff()) == []

    def test_i1_fires_on_a_missing_row(self) -> None:
        diff = diff_rows(rows([1, 2]), rows([1]))
        (violation,) = inv.i1_logical_content(3, "duckdb", 77, diff)
        assert violation.invariant == "I1"
        assert violation.step == 3
        assert violation.reader == "duckdb"
        assert violation.rows[0].key == "2"
        assert violation.rows[0].detail == "missing"
        assert violation.to_document()["rows"][0]["seen_at_step"] == 3

    def test_i2_fires_on_a_changed_old_snapshot(self) -> None:
        diff = diff_rows(rows([1]), rows([1], rev=1))
        (violation,) = inv.i2_time_travel(5, "pyiceberg", 42, diff)
        assert violation.invariant == "I2"
        assert "42" in violation.summary

    def test_i5_fires_only_for_versions_removed_before_the_snapshot(self) -> None:
        diff = diff_rows(rows([1]), rows([1, 2]))
        dead = {version_id(2, 0): 4}
        assert inv.i5_no_resurrection(9, "duckdb", inv.CommittedAt(7, 3), diff, dead) == []
        assert inv.i5_no_resurrection(9, "duckdb", inv.CommittedAt(7, 6), diff, {}) == []
        (violation,) = inv.i5_no_resurrection(9, "duckdb", inv.CommittedAt(7, 6), diff, dead)
        assert violation.invariant == "I5"
        assert violation.rows[0].detail == "resurrected"
        assert violation.rows[0].deleted_at_step == 4
        assert violation.rows[0].seen_at_step == 9

    def test_failed_reads_blame_i1_at_the_head_and_i2_elsewhere(self) -> None:
        read = PanelRead(snapshot_id=5, tables={}, unsupported={}, failed={"duckdb": "boom"})
        assert [v.invariant for v in inv.failed_reads(1, read, is_head=True)] == ["I1"]
        assert [v.invariant for v in inv.failed_reads(1, read, is_head=False)] == ["I2"]
        clean = PanelRead(snapshot_id=5, tables={}, unsupported={}, failed={})
        assert inv.failed_reads(1, clean, is_head=True) == []

    def test_reader_disagreement(self) -> None:
        same = PanelRead(5, {"a": rows([1]), "b": rows([1])}, {}, {})
        assert inv.reader_disagreement(2, same) == []
        assert inv.reader_disagreement(2, PanelRead(5, {"a": rows([1])}, {}, {})) == []
        differ = PanelRead(5, {"a": rows([1]), "b": rows([1, 2]), "c": rows([1])}, {}, {})
        (violation,) = inv.reader_disagreement(2, differ)
        assert violation.invariant == READER_DISAGREEMENT
        assert violation.reader == "a vs b"

    def test_i6_is_not_applicable(self) -> None:
        assert inv.i6_row_lineage(2) == []
        assert "I6" in inv.NOT_APPLICABLE


class TestOrphanSafety:
    def test_old_orphan_may_be_deleted(self) -> None:
        old = deletion("s3://b/old", at_ms=10 * DAY, created_ms=1 * DAY)
        assert inv.i4_orphan_safety(1, [old], orphan_run=True, grace_ms=3 * DAY, in_flight={}) == []

    def test_young_file_deleted_by_cleanup_fires(self) -> None:
        young = deletion("s3://b/young", at_ms=2 * DAY, created_ms=1 * DAY)
        (violation,) = inv.i4_orphan_safety(1, [young], orphan_run=True, grace_ms=3 * DAY, in_flight={})
        assert violation.invariant == "I4"
        assert violation.paths == ("s3://b/young",)
        assert "younger" in violation.summary

    def test_other_operations_may_delete_young_files_they_own(self) -> None:
        young = deletion("s3://b/young", at_ms=2 * DAY, created_ms=1 * DAY)
        assert inv.i4_orphan_safety(1, [young], orphan_run=False, grace_ms=3 * DAY, in_flight={}) == []

    def test_in_flight_file_fires_whatever_its_age(self) -> None:
        staged = deletion("s3://b/staged", at_ms=10 * DAY, created_ms=1 * DAY)
        found = inv.i4_orphan_safety(1, [staged], orphan_run=False, grace_ms=3 * DAY, in_flight={"s3://b/staged": DAY})
        assert [v.invariant for v in found] == ["I4"]
        assert "in-flight" in found[0].summary

    def test_delete_of_a_missing_object_is_ignored(self) -> None:
        gone = deletion("s3://b/gone", at_ms=2 * DAY, created_ms=None)
        assert inv.i4_orphan_safety(1, [gone], orphan_run=True, grace_ms=3 * DAY, in_flight={"s3://b/gone": 0}) == []


class TestReclamation:
    def test_find_leaks(self) -> None:
        listing = [
            ObjectInfo("s3://b/live", 10, 0),
            ObjectInfo("s3://b/old-orphan", 20, 5),
            ObjectInfo("s3://b/young-orphan", 30, 500),
            ObjectInfo("s3://b/staged", 40, 0),
            ObjectInfo("s3://b/data/", 0, 0),
        ]
        leaks = inv.find_leaks(listing, frozenset({"s3://b/live"}), 100, frozenset({"s3://b/staged"}))
        assert [info.path for info in leaks] == ["s3://b/old-orphan"]
        assert inv.i9_reclamation(4, []) == []
        (violation,) = inv.i9_reclamation(4, leaks)
        assert violation.invariant == "I9"
        assert "20 bytes" in violation.summary
        assert violation.paths == ("s3://b/old-orphan",)


class TestHonestOutcome:
    def test_honest_commit_passes(self) -> None:
        outcome = Outcome(OpKind.COMPACT, OutcomeKind.COMMITTED, planned_actions=1, snapshot_ids=(5,))
        observed = inv.ObservedRun(OpKind.COMPACT, created_snapshots=frozenset({5}))
        assert inv.i8_honest_outcome(2, outcome, observed) == []

    def test_silent_no_op_fires(self) -> None:
        outcome = Outcome(OpKind.COMPACT, OutcomeKind.COMMITTED, planned_actions=2)
        (violation,) = inv.i8_honest_outcome(2, outcome, inv.ObservedRun(OpKind.COMPACT))
        assert violation.invariant == "I8"
        assert "nothing was committed" in violation.summary

    def test_phantom_snapshot_fires(self) -> None:
        outcome = Outcome(OpKind.COMPACT, OutcomeKind.COMMITTED, snapshot_ids=(5, 6))
        observed = inv.ObservedRun(OpKind.COMPACT, created_snapshots=frozenset({5}))
        (violation,) = inv.i8_honest_outcome(2, outcome, observed)
        assert "[6]" in violation.summary

    def test_denied_commit_fires_and_failed_is_exempt(self) -> None:
        observed = inv.ObservedRun(OpKind.COMPACT, created_snapshots=frozenset({5}))
        nothing = Outcome(OpKind.COMPACT, OutcomeKind.NOTHING_TO_DO)
        (violation,) = inv.i8_honest_outcome(2, nothing, observed)
        assert "does not report" in violation.summary
        failed = Outcome(OpKind.COMPACT, OutcomeKind.FAILED)
        assert inv.i8_honest_outcome(2, failed, observed) == []
        unknown = GroupOutcome("compact:p", OutcomeKind.FAILED, "commit outcome unknown")
        partial = Outcome(OpKind.COMPACT, OutcomeKind.COMMITTED, snapshot_ids=(6,), groups=(unknown,))
        both = inv.ObservedRun(OpKind.COMPACT, created_snapshots=frozenset({5, 6}), ambiguous_fired=True)
        assert inv.i8_honest_outcome(2, partial, both) == []
        three = inv.ObservedRun(OpKind.COMPACT, created_snapshots=frozenset({5, 6, 7}), ambiguous_fired=True)
        assert inv.i8_honest_outcome(2, partial, three) != []
        no_fault = inv.ObservedRun(OpKind.COMPACT, created_snapshots=frozenset({5, 6}))
        assert inv.i8_honest_outcome(2, partial, no_fault) != []

    def test_black_box_commit_need_not_list_its_snapshots(self) -> None:
        unnamed = inv.ObservedRun(OpKind.COMPACT, created_snapshots=frozenset({5}), lists_snapshots=False)
        committed = Outcome(OpKind.COMPACT, OutcomeKind.COMMITTED, planned_actions=1)
        assert inv.i8_honest_outcome(2, committed, unnamed) == []
        assert inv.i8_honest_outcome(2, committed, inv.ObservedRun(OpKind.COMPACT, frozenset({5}))) != []
        nothing = Outcome(OpKind.COMPACT, OutcomeKind.NOTHING_TO_DO)
        (violation,) = inv.i8_honest_outcome(2, nothing, unnamed)
        assert "does not report" in violation.summary

    def test_group_snapshots_count_as_reported(self) -> None:
        group = GroupOutcome("compact:p", OutcomeKind.COMMITTED, snapshot_id=5)
        outcome = Outcome(OpKind.COMPACT, OutcomeKind.COMMITTED, planned_actions=1, groups=(group,))
        observed = inv.ObservedRun(OpKind.COMPACT, created_snapshots=frozenset({5}))
        assert inv.i8_honest_outcome(2, outcome, observed) == []

    def test_expire_and_orphans_effects(self) -> None:
        expire = Outcome(OpKind.EXPIRE, OutcomeKind.COMMITTED, planned_actions=1)
        assert inv.i8_honest_outcome(2, expire, inv.ObservedRun(OpKind.EXPIRE, removed_snapshots=frozenset({1}))) == []
        assert inv.i8_honest_outcome(2, expire, inv.ObservedRun(OpKind.EXPIRE)) != []
        orphans = Outcome(OpKind.ORPHANS, OutcomeKind.COMMITTED, planned_actions=1)
        cleaned = inv.ObservedRun(OpKind.ORPHANS, deleted_paths=frozenset({"s3://b/x"}))
        assert inv.i8_honest_outcome(2, orphans, cleaned) == []

    def test_file_reported_deleted_but_present_fires(self) -> None:
        outcome = Outcome(OpKind.ORPHANS, OutcomeKind.COMMITTED, planned_actions=1)
        observed = inv.ObservedRun(
            OpKind.ORPHANS, deleted_paths=frozenset({"s3://b/x"}), still_present=frozenset({"s3://b/y"})
        )
        (violation,) = inv.i8_honest_outcome(2, outcome, observed)
        assert violation.paths == ("s3://b/y",)


def _small_table(world: World) -> TableState:
    world.apply(ops.append(world.next_key, 6, days=[0, 1], files=1))
    world.apply(ops.delete(world.model.live_keys()[:1]))
    world.apply(ops.upsert(world.model.live_keys()[:1], mode=DeleteMode.EQUALITY))
    assert not world.violations
    return world.state()


class TestStorageAndMetadata:
    def test_i3_passes_then_fires_when_a_data_file_goes(self, make_world: WorldMaker) -> None:
        world = make_world()
        state = _small_table(world)
        manifests = ManifestStore(world.store)
        files = [manifests.snapshot(snapshot) for snapshot in state.metadata.snapshots]
        objects = inv.reachable_objects(state, files)
        assert inv.i3_live_files_present(4, objects, world.store) == []
        victim = files[-1].data_files[0].path
        world.store.delete(victim)
        (violation,) = inv.i3_live_files_present(4, objects, world.store)
        assert violation.invariant == "I3"
        assert violation.paths == (victim,)

    def test_i3_fires_on_a_wrong_size(self, make_world: WorldMaker) -> None:
        world = make_world()
        state = _small_table(world)
        files = [ManifestStore(world.store).snapshot(snapshot) for snapshot in state.metadata.snapshots]
        victim = files[-1].data_files[0].path
        world.store.put(victim, b"truncated")
        (violation,) = inv.i3_live_files_present(4, inv.reachable_objects(state, files), world.store)
        assert "1 with a wrong size" in violation.summary

    def test_world_reports_i3_after_tampering(self, make_world: WorldMaker) -> None:
        world = make_world()
        state = _small_table(world)
        files = ManifestStore(world.store).snapshot(state.metadata.snapshots[-1])
        world.store.delete(files.data_files[0].path)
        world.journal.mutations += 1
        result = world.apply(ops.read())
        assert {"I1", "I3"} <= {violation.invariant for violation in result.violations}

    def test_i7_passes_on_a_written_table(self, make_world: WorldMaker) -> None:
        world = make_world()
        state = _small_table(world)
        files = [ManifestStore(world.store).snapshot(snapshot) for snapshot in state.metadata.snapshots]
        assert inv.i7_metadata_validity(4, state, files, inv.FileInspector(world.store)) == []

    def test_i7_fires_on_a_wrong_summary_count(self, make_world: WorldMaker) -> None:
        world = make_world()
        state = _small_table(world)
        files = ManifestStore(world.store).snapshot(state.metadata.snapshots[0])
        short = dataclasses.replace(files, entries=files.entries[:-1])
        problems = inv.summary_problems(state.metadata.snapshots[0], short)
        assert any("summary total-data-files=" in problem for problem in problems)
        assert any("summary added-data-files=" in problem for problem in problems)
        (violation,) = inv.i7_metadata_validity(4, state, [short], inv.FileInspector(world.store))
        assert violation.invariant == "I7"
        assert "metadata problem(s); first: " in violation.summary

    def test_i7_fires_on_duplicate_paths_and_bad_sequence(self, make_world: WorldMaker) -> None:
        world = make_world()
        state = _small_table(world)
        files = ManifestStore(world.store).snapshot(state.metadata.snapshots[0])
        entry = files.entries[0]
        doubled = dataclasses.replace(files, entries=(*files.entries, entry))
        assert f"{entry.path} is live twice in snapshot {files.snapshot_id}" in inv.entry_problems(doubled)

        def problems_with(changed: Entry) -> list[str]:
            return inv.entry_problems(dataclasses.replace(files, entries=(changed, *files.entries[1:])))

        ahead = files.sequence_number + 5
        assert problems_with(dataclasses.replace(entry, sequence_number=ahead)) == [
            f"{entry.path}: data sequence number {ahead} is above the snapshot's {files.sequence_number}"
        ]
        assert f"{entry.path}: entry has no snapshot id" in problems_with(dataclasses.replace(entry, snapshot_id=None))
        assert problems_with(dataclasses.replace(entry, sequence_number=None)) == [
            f"{entry.path}: live entry has no data sequence number"
        ]
        assert f"{entry.path}: unknown entry status 7" in problems_with(dataclasses.replace(entry, status=7))

    def test_i7_fires_on_wrong_record_count_and_partition(self, make_world: WorldMaker) -> None:
        world = make_world()
        state = _small_table(world)
        files = ManifestStore(world.store).snapshot(state.metadata.snapshots[0])
        entry = files.data_files[0]
        inspector = inv.FileInspector(world.store)
        assert inspector.problems(entry) == []
        wrong_count = dataclasses.replace(entry, record_count=entry.record_count + 1)
        (problem,) = inv.FileInspector(world.store).problems(wrong_count)
        assert f"entry says {entry.record_count + 1} rows, the file holds {entry.record_count}" in problem
        other_day = tuple((name, value + 1) for name, value in entry.partition)
        misfiled = dataclasses.replace(entry, partition=other_day)
        (problem,) = inv.FileInspector(world.store).problems(misfiled)
        assert f"partition value {other_day[0][1]}, rows span days" in problem

    def test_i7_compares_the_columns_of_a_data_file_with_the_table_schema(self, make_world: WorldMaker) -> None:
        world = make_world()
        state = _small_table(world)
        schema = state.metadata.schema()
        entry = ManifestStore(world.store).snapshot(state.metadata.snapshots[0]).data_files[0]
        assert inv.FileInspector(world.store).problems(entry, schema) == []
        physical = pq.ParquetFile(io.BytesIO(world.store.get(entry.path))).schema_arrow
        assert inv.physical_schema_problems(physical, schema) == []
        assert inv.physical_schema_problems(physical, None) == []

        def with_field(index: int, field: pa.Field) -> pa.Schema:
            return physical.set(index, field.with_metadata(physical.field(index).metadata))

        wider = with_field(physical.get_field_index("rev"), pa.field("rev", pa.int64(), nullable=False))
        (problem,) = inv.physical_schema_problems(wider, schema)
        assert problem == "column 'rev' is long, the table schema says int"
        renamed = with_field(physical.get_field_index("name"), pa.field("label", pa.string()))
        (problem,) = inv.physical_schema_problems(renamed, schema)
        assert problem == "field id 3 is named 'label', the table schema says 'name'"
        unknown = physical.append(pa.field("extra", pa.int32(), metadata={"PARQUET:field_id": "99"}))
        (problem,) = inv.physical_schema_problems(unknown, schema)
        assert "field id 99, which the table schema does not have" in problem
        shorter = physical.remove(physical.get_field_index("k"))
        assert inv.physical_schema_problems(shorter, schema) == ["required column(s) missing: k"]
        no_ids = pa.schema([pa.field("k", pa.int64())])
        (problem,) = inv.physical_schema_problems(no_ids, schema)
        assert "cannot be read as an Iceberg schema" in problem

    def test_sequence_problems_on_a_real_table(self, make_world: WorldMaker) -> None:
        world = make_world()
        state = _small_table(world)
        assert inv.sequence_problems(state) == []
        metadata = state.metadata
        head = metadata.snapshot_by_name("main")
        assert head is not None
        assert head.parent_snapshot_id is not None

        def problems_after(**changed: Any) -> list[str]:
            return inv.sequence_problems(dataclasses.replace(state, metadata=metadata.model_copy(update=changed)))

        lost = {"main": metadata.refs["main"].model_copy(update={"snapshot_id": 404})}
        assert problems_after(refs=lost) == ["branch main points at missing snapshot 404"]
        flat = [
            snapshot.model_copy(update={"sequence_number": 1}) if snapshot.snapshot_id == head.snapshot_id else snapshot
            for snapshot in metadata.snapshots
        ]
        (problem,) = problems_after(snapshots=flat)
        assert problem.startswith(f"snapshot {head.snapshot_id} has sequence number 1, not above its parent's ")


class _Fixed:
    """A reader that answers with a fixed table or raises a fixed error."""

    def __init__(self, name: str, answer: pa.Table | Exception) -> None:
        self.name = name
        self._answer = answer

    def read(self, state: TableState, snapshot_id: int | None = None) -> pa.Table:
        del state, snapshot_id
        if isinstance(self._answer, Exception):
            raise self._answer
        return self._answer


class TestReaderPanel:
    def test_panel_needs_two_readers(self) -> None:
        with pytest.raises(UsageError):
            ReaderPanel([_Fixed("only", rows([1]))])

    def test_unsupported_and_failed_are_kept_apart(self, make_world: WorldMaker) -> None:
        world = make_world()
        state = _small_table(world)
        panel = ReaderPanel(
            [
                _Fixed("a", rows([1])),
                _Fixed("b", rows([1])),
                _Fixed("c", ReaderUnsupportedError("no equality deletes")),
                _Fixed("d", ReadFailedError("broken file")),
            ]
        )
        assert panel.names == ("a", "b", "c", "d")
        read = panel.read(state, state.metadata.snapshots[-1].snapshot_id)
        assert sorted(read.tables) == ["a", "b"]
        assert list(read.unsupported) == ["c"]
        assert list(read.failed) == ["d"]

    def test_fewer_than_two_answers_is_an_environment_problem(self, make_world: WorldMaker) -> None:
        world = make_world()
        state = _small_table(world)
        panel = ReaderPanel([_Fixed("a", rows([1])), _Fixed("b", ReaderUnsupportedError("cannot"))])
        with pytest.raises(EnvironmentProblemError):
            panel.read(state, state.metadata.snapshots[-1].snapshot_id)

    def test_a_lying_reader_is_a_disagreement(self, make_world: WorldMaker) -> None:
        world = make_world(extra_readers=(_Fixed("liar", rows([999])),))
        result = world.apply(ops.append(world.next_key, 3))
        fired = {violation.invariant for violation in result.violations}
        assert READER_DISAGREEMENT in fired
