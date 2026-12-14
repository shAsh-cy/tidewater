from typing import Any

import pytest

from tidewater.core.types import FileContent, FileRef, TableView
from tidewater.iceberg.datafile import write_position_delete_file
from tidewater.iceberg.delete_index import (
    DeleteIndex,
    equality_sequence_applies,
    is_global_delete,
    position_delete_targets,
    position_sequence_applies,
    same_partition,
)
from tidewater.store.memory import InMemoryStore

P1: tuple[Any, ...] = (20788,)
P2: tuple[Any, ...] = (20789,)


def data(name: str, seq: int, partition: tuple[Any, ...] = P1, spec_id: int = 0) -> FileRef:
    return FileRef(f"s3://b/t/data/{name}", FileContent.DATA, spec_id, partition, "p", 10, 100, seq)


def position(
    name: str, seq: int, partition: tuple[Any, ...] = P1, referenced: FileRef | None = None, spec_id: int = 0
) -> FileRef:
    return FileRef(
        f"s3://b/t/data/{name}",
        FileContent.POSITION_DELETES,
        spec_id,
        partition,
        "p",
        2,
        50,
        seq,
        referenced_data_file=referenced.path if referenced is not None else None,
    )


def equality(name: str, seq: int, partition: tuple[Any, ...] = P1, spec_id: int = 0) -> FileRef:
    return FileRef(
        f"s3://b/t/data/{name}", FileContent.EQUALITY_DELETES, spec_id, partition, "p", 2, 50, seq, equality_ids=(1,)
    )


def vector(name: str, seq: int, referenced: FileRef, partition: tuple[Any, ...] = P1) -> FileRef:
    return FileRef(
        f"s3://b/t/data/{name}",
        FileContent.DELETION_VECTOR,
        0,
        partition,
        "p",
        2,
        50,
        seq,
        referenced_data_file=referenced.path,
        content_offset=4,
        content_size_bytes=40,
        file_format="PUFFIN",
    )


def view(data_files: list[FileRef], delete_files: list[FileRef]) -> TableView:
    return TableView("db.t", "s3://b/t", 2, 1, 9, "s3://b/t/metadata/snap.avro", tuple(data_files), tuple(delete_files))


def names(files: tuple[FileRef, ...]) -> list[str]:
    return [f.path.rsplit("/", 1)[-1] for f in files]


def test_sequence_rules_at_the_boundary() -> None:
    assert position_sequence_applies(5, 5)
    assert position_sequence_applies(4, 5)
    assert not position_sequence_applies(6, 5)
    assert not equality_sequence_applies(5, 5)
    assert equality_sequence_applies(4, 5)
    assert not equality_sequence_applies(6, 5)


def test_partition_rules() -> None:
    assert same_partition(data("a", 1), position("d", 1))
    assert not same_partition(data("a", 1), position("d", 1, P2))
    assert not same_partition(data("a", 1), position("d", 1, spec_id=1))
    assert is_global_delete(equality("e", 1, ()))
    assert not is_global_delete(equality("e", 1, P1))


def test_position_delete_applies_to_same_or_older_data_in_its_partition() -> None:
    older, same, newer, elsewhere = data("older", 2), data("same", 3), data("newer", 4), data("else", 1, P2)
    delete = position("pd", 3)
    index = DeleteIndex(view([older, same, newer, elsewhere], [delete]))
    assert names(index.deletes_for(older)) == ["pd"]
    assert names(index.deletes_for(same)) == ["pd"]
    assert index.deletes_for(newer) == ()
    assert index.deletes_for(elsewhere) == ()


def test_referenced_position_delete_applies_only_to_that_file() -> None:
    target, neighbour = data("target", 2), data("neighbour", 2)
    delete = position("pd", 3, referenced=target)
    index = DeleteIndex(view([target, neighbour], [delete]))
    assert names(index.deletes_for(target)) == ["pd"]
    assert index.deletes_for(neighbour) == ()


def test_referenced_position_delete_needs_the_sequence_and_the_partition_too() -> None:
    target = data("target", 5)
    too_old = position("old", 4, referenced=target)
    wrong_partition = position("wrong", 9, P2, referenced=target)
    wrong_spec = position("spec", 9, spec_id=1, referenced=target)
    index = DeleteIndex(view([target], [too_old, wrong_partition, wrong_spec]))
    assert index.deletes_for(target) == ()
    assert names(index.dangling()) == ["old", "wrong", "spec"]


def test_equality_delete_applies_to_strictly_older_data_in_its_partition() -> None:
    older, same, elsewhere = data("older", 2), data("same", 3), data("else", 1, P2)
    delete = equality("eq", 3)
    index = DeleteIndex(view([older, same, elsewhere], [delete]))
    assert names(index.deletes_for(older)) == ["eq"]
    assert index.deletes_for(same) == ()
    assert index.deletes_for(elsewhere) == ()


def test_equality_delete_under_another_spec_does_not_apply() -> None:
    older = data("older", 2)
    index = DeleteIndex(view([older], [equality("eq", 3, P1, spec_id=1)]))
    assert index.deletes_for(older) == ()


def test_unpartitioned_equality_delete_is_global() -> None:
    first, second, newer = data("first", 2, P1), data("second", 2, P2), data("newer", 7, P2)
    delete = equality("global", 5, ())
    index = DeleteIndex(view([first, second, newer], [delete]))
    assert names(index.deletes_for(first)) == ["global"]
    assert names(index.deletes_for(second)) == ["global"]
    assert index.deletes_for(newer) == ()


def test_unpartitioned_table_matches_on_the_empty_partition() -> None:
    older, newer = data("older", 1, ()), data("newer", 3, ())
    index = DeleteIndex(view([older, newer], [position("pd", 2, ()), equality("eq", 3, ())]))
    assert names(index.deletes_for(older)) == ["pd", "eq"]
    assert index.deletes_for(newer) == ()


def test_deletion_vector_applies_by_path_sequence_and_partition() -> None:
    target, other = data("target", 2), data("other", 2)
    index = DeleteIndex(view([target, other], [vector("dv", 3, target)]))
    assert names(index.deletes_for(target)) == ["dv"]
    assert index.deletes_for(other) == ()
    assert DeleteIndex(view([target], [vector("dv", 1, target)])).deletes_for(target) == ()
    assert DeleteIndex(view([target], [vector("dv", 3, target, P2)])).deletes_for(target) == ()


@pytest.mark.parametrize("kind", ["scoped", "unscoped", "equality"])
def test_a_delete_on_the_second_data_file_only_is_not_dangling(kind: str) -> None:
    """Mutant B16: ``dangling`` must ask every live data file, not the first one."""
    first, second = data("first", 5), data("second", 2)
    delete = {
        "scoped": position("scoped", 4, referenced=second),
        "unscoped": position("unscoped", 4),
        "equality": equality("eq", 4),
    }[kind]
    index = DeleteIndex(view([first, second], [delete]))
    assert index.deletes_for(first) == ()
    assert index.deletes_for(second) == (delete,)
    assert index.dangling() == ()


def test_deletion_vector_hides_position_delete_files_but_not_equality_deletes() -> None:
    target, neighbour = data("target", 2), data("neighbour", 2)
    dv = vector("dv", 5, target)
    scoped = position("scoped", 4, referenced=target)
    unscoped = position("unscoped", 4)
    eq = equality("eq", 6)
    index = DeleteIndex(view([target, neighbour], [dv, scoped, unscoped, eq]))
    assert names(index.deletes_for(target)) == ["dv", "eq"]
    assert names(index.deletes_for(neighbour)) == ["unscoped", "eq"]
    assert names(index.dangling()) == ["scoped"]


def test_deletes_are_ordered_oldest_first() -> None:
    target = data("target", 1)
    deletes = [equality("c", 9), position("b", 5), position("a", 5, referenced=target), equality("d", 2)]
    assert names(DeleteIndex(view([target], deletes)).deletes_for(target)) == ["d", "a", "b", "c"]


def test_dangling_without_a_resolver_is_conservative() -> None:
    live = data("live", 2)
    for_live = position("for-live", 3)
    for_gone = position("for-gone", 3, referenced=data("gone", 1))
    other_partition = position("other-partition", 3, P2)
    old_equality = equality("old-eq", 2)
    index = DeleteIndex(view([live], [for_live, for_gone, other_partition, old_equality]))
    assert names(index.dangling()) == ["for-gone", "other-partition", "old-eq"]


def test_resolver_makes_unscoped_position_deletes_exact() -> None:
    live, gone = data("live", 2), data("gone", 2)
    targets = {"hits-live": frozenset({live.path}), "hits-gone": frozenset({gone.path})}
    asked: list[str] = []

    def resolver(delete_file: FileRef) -> frozenset[str]:
        asked.append(delete_file.path)
        return targets[delete_file.path.rsplit("/", 1)[-1]]

    index = DeleteIndex(view([live], [position("hits-live", 3), position("hits-gone", 3)]), resolver)
    assert names(index.deletes_for(live)) == ["hits-live"]
    assert names(index.dangling()) == ["hits-gone"]
    assert len(asked) == 2


def test_resolver_is_not_asked_about_scoped_or_out_of_partition_deletes() -> None:
    live = data("live", 2)

    def resolver(_delete_file: FileRef) -> frozenset[str]:
        pytest.fail("resolver must not be called")

    index = DeleteIndex(view([live], [position("scoped", 3, referenced=live), position("elsewhere", 3, P2)]), resolver)
    assert names(index.deletes_for(live)) == ["scoped"]


def test_empty_view_has_no_deletes_and_nothing_dangling() -> None:
    index = DeleteIndex(view([], []))
    assert index.dangling() == ()
    assert index.deletes_for(data("a", 1)) == ()


def test_position_delete_targets_reads_the_distinct_paths() -> None:
    store = InMemoryStore()
    ref = write_position_delete_file(
        store, "mem://t/data/pd.parquet", {"mem://t/data/b.parquet": [5, 1], "mem://t/data/a.parquet": [0]}
    )
    assert position_delete_targets(store, ref) == frozenset({"mem://t/data/a.parquet", "mem://t/data/b.parquet"})


def test_an_equality_delete_under_an_all_void_spec_is_global() -> None:
    """Spec review M1: globality was read from an empty partition tuple. A spec whose fields
    were all removed on a v1 table keeps one void field, and its tuple is ``(None,)``."""
    old_file = data("old.parquet", seq=1, partition=P1, spec_id=0)
    void_delete = FileRef(
        "s3://b/t/data/eq.parquet",
        FileContent.EQUALITY_DELETES,
        1,
        (None,),
        "",
        1,
        50,
        5,
        equality_ids=(1,),
        unpartitioned_spec=True,
    )
    assert is_global_delete(void_delete)
    index = DeleteIndex(view([old_file], [void_delete]))
    assert index.deletes_for(old_file) == (void_delete,)
    assert index.dangling() == ()
    # A null partition value of a real partition field is not global.
    null_partition = FileRef(
        "s3://b/t/data/eq2.parquet", FileContent.EQUALITY_DELETES, 0, (None,), "p", 1, 50, 5, equality_ids=(1,)
    )
    assert not is_global_delete(null_partition)
    assert DeleteIndex(view([old_file], [null_partition])).deletes_for(old_file) == ()
