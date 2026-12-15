from dataclasses import replace

import pytest

from tests.support.env import Env
from tests.support.tables import DAY1, rows_on
from tidewater.core.errors import ValidationConflictError
from tidewater.core.types import FileContent, FileRef, RewriteValidation, SnapshotChange
from tidewater.iceberg.datafile import write_position_delete_file
from tidewater.iceberg.days import day_target
from tidewater.iceberg.metadata import MetadataReader, SnapshotDelta
from tidewater.iceberg.validation import (
    bounds_may_include,
    check_assumed_gone,
    check_no_new_position_deletes,
    check_no_removed_files,
    check_rewrite,
    targeted_group_paths,
)
from tidewater.store.memory import InMemoryStore

A = "mem://t/data/a.parquet"
B = "mem://t/data/b.parquet"
C = "mem://t/data/c.parquet"


def delta(*, added: tuple[FileRef, ...] = (), removed: tuple[str, ...] = ()) -> SnapshotDelta:
    return SnapshotDelta(snapshot_id=9, sequence_number=4, operation="overwrite", added=added, removed=removed)


def position_delete(store: InMemoryStore, name: str, targets: dict[str, list[int]]) -> FileRef:
    return write_position_delete_file(store, f"mem://t/data/{name}.parquet", targets)


def test_removed_group_file_is_a_conflict() -> None:
    validation = RewriteValidation(1, frozenset({A, B}))
    check_no_removed_files(delta(removed=(C,)), validation)
    with pytest.raises(ValidationConflictError) as raised:
        check_no_removed_files(delta(removed=(B, C, A)), validation)
    assert raised.value.conflicting_snapshot_id == 9
    assert raised.value.paths == (A, B)


def test_removed_delete_file_the_change_drops_is_a_conflict() -> None:
    validation = RewriteValidation(1, frozenset({A}), frozenset({"mem://t/data/pd.parquet"}))
    with pytest.raises(ValidationConflictError) as raised:
        check_no_removed_files(delta(removed=("mem://t/data/pd.parquet",)), validation)
    assert raised.value.paths == ("mem://t/data/pd.parquet",)


def test_bounds_prefilter_only_excludes_when_both_bounds_rule_the_group_out() -> None:
    store = InMemoryStore()
    ref = position_delete(store, "pd", {B: [1]})
    assert ref.metrics is not None
    assert bounds_may_include(ref, frozenset({B}))
    assert not bounds_may_include(ref, frozenset({A}))
    assert not bounds_may_include(ref, frozenset({C}))
    assert bounds_may_include(ref, frozenset({A, B}))
    assert bounds_may_include(replace(ref, metrics=None), frozenset({A}))
    assert bounds_may_include(replace(ref, metrics=replace(ref.metrics, lower_bounds={})), frozenset({A}))
    assert bounds_may_include(replace(ref, metrics=replace(ref.metrics, upper_bounds={})), frozenset({A}))
    wide = position_delete(store, "wide", {A: [0], C: [0]})
    assert bounds_may_include(wide, frozenset({B}))


def test_targets_come_from_the_reference_or_from_the_file_itself() -> None:
    store = InMemoryStore()
    group = frozenset({A, B})
    referenced = write_position_delete_file(store, "mem://t/data/r.parquet", {A: [0]}, referenced_data_file=A)
    assert targeted_group_paths(referenced, group, store) == {A}
    assert targeted_group_paths(replace(referenced, referenced_data_file=C), group, store) == frozenset()
    wide = position_delete(store, "wide", {A: [0], C: [3]})
    assert targeted_group_paths(wide, group, store) == {A}
    assert targeted_group_paths(wide, frozenset({B}), store) == frozenset()
    without_bounds = replace(wide, metrics=None)
    assert targeted_group_paths(without_bounds, group, store) == {A}
    vector = replace(referenced, content=FileContent.DELETION_VECTOR)
    assert targeted_group_paths(vector, group, store) == {A}
    assert targeted_group_paths(replace(vector, referenced_data_file=None), group, store) == group


def test_file_outside_the_bounds_is_never_fetched() -> None:
    store = InMemoryStore()
    ref = position_delete(store, "pd", {C: [1]})
    store.delete(ref.path)
    assert targeted_group_paths(ref, frozenset({A}), store) == frozenset()


def test_new_position_deletes_and_vectors_conflict_but_other_files_do_not() -> None:
    store = InMemoryStore()
    validation = RewriteValidation(1, frozenset({A}))
    on_group = write_position_delete_file(store, "mem://t/data/r.parquet", {A: [0]}, referenced_data_file=A)
    elsewhere = replace(on_group, referenced_data_file=B)
    equality = replace(on_group, content=FileContent.EQUALITY_DELETES, equality_ids=(1,))
    data = replace(on_group, content=FileContent.DATA, path=A)
    check_no_new_position_deletes(delta(added=(elsewhere, equality, data)), validation, store)
    for conflicting in (on_group, replace(on_group, content=FileContent.DELETION_VECTOR)):
        with pytest.raises(ValidationConflictError) as raised:
            check_no_new_position_deletes(delta(added=(elsewhere, conflicting)), validation, store)
        assert raised.value.conflicting_snapshot_id == 9
        assert raised.value.paths == (A,)


def test_check_rewrite_passes_for_appends_and_equality_deletes(env: Env) -> None:
    identifier = env.create_table()
    first = env.append(identifier, rows_on(DAY1, range(5)), day_target(DAY1))
    start = env.state(identifier).metadata.current_snapshot_id
    assert start is not None
    env.append(identifier, rows_on(DAY1, range(5, 8)), day_target(DAY1))
    env.delete_keys(identifier, [1], day_target(DAY1))
    state = env.state(identifier)
    validation = RewriteValidation(start, frozenset({first.path}))
    check_rewrite(MetadataReader(state.metadata, env.store), validation, state.metadata.current_snapshot_id)
    check_rewrite(MetadataReader(state.metadata, env.store), validation, start)
    with pytest.raises(ValidationConflictError, match="no snapshot"):
        check_rewrite(MetadataReader(state.metadata, env.store), validation, None)


def test_check_rewrite_reports_the_first_conflicting_snapshot(env: Env) -> None:
    identifier = env.create_table()
    first = env.append(identifier, rows_on(DAY1, range(5)), day_target(DAY1))
    start = env.state(identifier).metadata.current_snapshot_id
    assert start is not None
    env.delete_positions(identifier, first, [0], referenced=False)
    delete_snapshot = env.state(identifier).metadata.current_snapshot_id
    removal = env.commit(identifier, SnapshotChange(operation="delete", remove=(first.path,)))
    state = env.state(identifier)
    validation = RewriteValidation(start, frozenset({first.path}))
    with pytest.raises(ValidationConflictError) as raised:
        check_rewrite(MetadataReader(state.metadata, env.store), validation, removal.snapshot_id)
    assert raised.value.conflicting_snapshot_id == delete_snapshot
    with pytest.raises(ValidationConflictError) as raised:
        check_rewrite(
            MetadataReader(state.metadata, env.store), replace(validation, check_new_deletes=False), removal.snapshot_id
        )
    assert raised.value.conflicting_snapshot_id == removal.snapshot_id


def data_file(path: str) -> FileRef:
    return FileRef(path, FileContent.DATA, 0, (), "", 1, 1, 1)


def test_an_assumed_gone_file_must_have_been_removed_and_not_added_again() -> None:
    """Spec review H3: a delete was dropped because an earlier commit removed the files it
    applied to, without checking that this commit is still in the branch."""
    validation = RewriteValidation(1, frozenset({C}), assumed_gone_paths=frozenset({A, B}))
    check_assumed_gone([delta(removed=(A,)), delta(removed=(B,))], validation, 9)
    check_assumed_gone([], RewriteValidation(1, frozenset({C})), 9)
    with pytest.raises(ValidationConflictError) as rolled_back:
        check_assumed_gone([], validation, 1)
    assert rolled_back.value.paths == (A, B)
    assert rolled_back.value.conflicting_snapshot_id == 1
    with pytest.raises(ValidationConflictError) as partly:
        check_assumed_gone([delta(removed=(A,))], validation, 9)
    assert partly.value.paths == (B,)
    with pytest.raises(ValidationConflictError) as added_again:
        check_assumed_gone([delta(removed=(A, B)), delta(added=(data_file(A),))], validation, 9)
    assert added_again.value.paths == (A,)
    # Removed again after it came back: gone.
    check_assumed_gone([delta(removed=(A, B)), delta(added=(data_file(A),)), delta(removed=(A,))], validation, 9)
