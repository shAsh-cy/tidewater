import pytest
from hypothesis import given, settings
from hypothesis import strategies as st
from pyiceberg.partitioning import UNPARTITIONED_PARTITION_SPEC
from pyiceberg.typedef import Record

from tests.support.avro import declared_fields
from tests.support.env import Env
from tests.support.tables import DAY1, SCHEMA, arrow_rows, rows_on
from tidewater.core.errors import EnvironmentProblemError, RefusedError, UntrustedMetadataError, UsageError
from tidewater.core.protocols import StoreOp
from tidewater.core.types import FileContent, FileMetrics, FileRef
from tidewater.iceberg import compat
from tidewater.iceberg.days import DAY_SPEC, day_target
from tidewater.store.fileio import StoreFileIO
from tidewater.store.memory import InMemoryStore


def test_every_probe_passes_on_the_pinned_pyiceberg() -> None:
    results = compat.run_probes()
    assert [r.name for r in results] == [
        "delete-manifest-writer",
        "explicit-sequence-number",
        "shared-manifest-entry-reader",
        "manifest-list-writer",
        "snapshot-construction",
        "store-backed-catalog",
        "injected-catalog",
        "deletion-vector-reader",
        "parquet-statistics",
        "format-v3-writers-absent",
    ]
    assert [r for r in results if not r.ok] == []
    assert all(r.detail for r in results)


def test_a_failing_probe_is_reported_not_raised(monkeypatch: pytest.MonkeyPatch) -> None:
    def broken() -> str:
        raise AttributeError("private API moved")

    monkeypatch.setattr(compat, "_PROBES", (("broken", broken), ("fine", lambda: "ok")))
    results = compat.run_probes()
    assert results == [
        compat.ProbeResult("broken", ok=False, detail="AttributeError: private API moved"),
        compat.ProbeResult("fine", ok=True, detail="ok"),
    ]


@pytest.mark.parametrize("api", ["write_manifest", "pyiceberg_write_manifest_list"])
def test_a_pyiceberg_that_writes_format_v3_fails_the_probe_of_the_refusal(
    monkeypatch: pytest.MonkeyPatch, api: str
) -> None:
    monkeypatch.setattr(compat, api, lambda *_args: None)
    (failed,) = [result for result in compat.run_probes() if not result.ok]
    assert failed.name == "format-v3-writers-absent"
    assert "now accepts format v3; decide docs/adr/0132 again" in failed.detail


def _ref(content: FileContent = FileContent.DATA, **changes: object) -> FileRef:
    fields: dict[str, object] = {
        "path": "mem://t/data/a.parquet",
        "content": content,
        "spec_id": 0,
        "partition": (20788,),
        "partition_path": "ts_day=2026-12-01",
        "record_count": 5,
        "size_bytes": 123,
        "data_sequence_number": -1,
        "metrics": FileMetrics(
            column_sizes={1: 10},
            value_counts={1: 5},
            null_value_counts={1: 0},
            nan_value_counts={},
            lower_bounds={1: b"\x01"},
            upper_bounds={1: b"\x09"},
            split_offsets=(4,),
            sort_order_id=0,
        ),
        **changes,
    }
    return FileRef(**fields)  # type: ignore[arg-type]  # test builder with keyword overrides


def _round_trip(ref: FileRef, sequence_number: int | None) -> FileRef:
    store = InMemoryStore()
    content = "data" if ref.is_data else "deletes"
    output = StoreFileIO(store).new_output("mem://t/metadata/m.avro")
    with compat.manifest_writer(content, DAY_SPEC, SCHEMA, output, 11) as writer:
        writer.add_entry(compat.added_entry(11, compat.data_file_from_ref(ref), sequence_number))
    manifest = writer.to_manifest_file()
    manifest.sequence_number = 6
    entries = compat.parse_manifest(manifest, store.get("mem://t/metadata/m.avro"))
    assert len(entries) == 1
    assert compat.is_live(entries[0])
    assert compat.is_added(entries[0])
    return compat.file_ref_from_entry(entries[0], DAY_SPEC, SCHEMA)


def test_data_file_round_trips_through_a_manifest_with_metrics() -> None:
    original = _ref()
    read = _round_trip(original, None)
    assert read == FileRef(
        path=original.path,
        content=FileContent.DATA,
        spec_id=0,
        partition=(20788,),
        partition_path="ts_day=2026-12-01",
        record_count=5,
        size_bytes=123,
        data_sequence_number=6,
        file_sequence_number=6,
        added_snapshot_id=11,
    )
    assert read.metrics == original.metrics


def test_explicit_sequence_number_survives_and_file_sequence_is_inherited() -> None:
    read = _round_trip(_ref(), 4)
    assert read.data_sequence_number == 4
    assert read.file_sequence_number == 6


SPEC_ENTRY = {
    0: ("status", "int", True),
    1: ("snapshot_id", "long", False),
    3: ("sequence_number", "long", False),
    4: ("file_sequence_number", "long", False),
    2: ("data_file", "struct", True),
    134: ("content", "int", True),
    100: ("file_path", "string", True),
    101: ("file_format", "string", True),
    102: ("partition", "struct", True),
    103: ("record_count", "long", True),
    104: ("file_size_in_bytes", "long", True),
    108: ("column_sizes", "map<117: int, 118: long>", False),
    109: ("value_counts", "map<119: int, 120: long>", False),
    110: ("null_value_counts", "map<121: int, 122: long>", False),
    137: ("nan_value_counts", "map<138: int, 139: long>", False),
    125: ("lower_bounds", "map<126: int, 127: bytes>", False),
    128: ("upper_bounds", "map<129: int, 130: bytes>", False),
    131: ("key_metadata", "bytes", False),
    132: ("split_offsets", "list<133: long>", False),
    135: ("equality_ids", "list<136: int>", False),
    140: ("sort_order_id", "int", False),
    143: ("referenced_data_file", "string", False),
}
"""``manifest_entry`` and ``data_file`` of format v2: field id, name, Avro type, required. From
``format/spec.md`` at the tag apache-iceberg-1.12.0. Left out: ``distinct_counts`` (111), which the
spec says not to write."""

SPEC_MANIFEST_LIST = {
    500: ("manifest_path", "string", True),
    501: ("manifest_length", "long", True),
    502: ("partition_spec_id", "int", True),
    517: ("content", "int", True),
    515: ("sequence_number", "long", True),
    516: ("min_sequence_number", "long", True),
    503: ("added_snapshot_id", "long", True),
    504: ("added_files_count", "int", True),
    505: ("existing_files_count", "int", True),
    506: ("deleted_files_count", "int", True),
    512: ("added_rows_count", "long", True),
    513: ("existing_rows_count", "long", True),
    514: ("deleted_rows_count", "long", True),
    507: ("partitions", "list<508: struct>", False),
    509: ("contains_null", "boolean", True),
    518: ("contains_nan", "boolean", False),
    510: ("lower_bound", "bytes", False),
    511: ("upper_bound", "bytes", False),
    519: ("key_metadata", "bytes", False),
}
"""``manifest_file`` and ``field_summary`` of format v2, from the same place."""


@pytest.mark.parametrize("content", ["data", "deletes"])
def test_manifests_and_their_list_declare_every_field_as_the_spec_does(content: str) -> None:
    """Iceberg's Java library trusts the declared type: it fails on ``equality_ids`` as a list of long."""
    store = InMemoryStore()
    io = StoreFileIO(store)
    with compat.manifest_writer(content, DAY_SPEC, SCHEMA, io.new_output("mem://t/m.avro"), 11) as writer:
        writer.add_entry(compat.added_entry(11, compat.data_file_from_ref(_ref()), None))
    compat.write_manifest_list(io.new_output("mem://t/l.avro"), 11, None, 1, [writer.to_manifest_file()])

    assert declared_fields(store, "mem://t/m.avro") == SPEC_ENTRY
    assert declared_fields(store, "mem://t/l.avro") == SPEC_MANIFEST_LIST


def test_delete_file_fields_round_trip() -> None:
    position = _round_trip(
        _ref(FileContent.POSITION_DELETES, referenced_data_file="mem://t/data/a.parquet", metrics=None), None
    )
    assert position.content is FileContent.POSITION_DELETES
    assert position.referenced_data_file == "mem://t/data/a.parquet"
    assert position.metrics == FileMetrics(split_offsets=None)
    equality = _round_trip(_ref(FileContent.EQUALITY_DELETES, equality_ids=(1, 3)), None)
    assert equality.content is FileContent.EQUALITY_DELETES
    assert equality.equality_ids == (1, 3)


def test_deletion_vectors_cannot_be_written() -> None:
    with pytest.raises(RefusedError):
        compat.data_file_from_ref(_ref(FileContent.DELETION_VECTOR, file_format="PUFFIN"))


def test_manifest_writer_and_snapshot_reject_unknown_kinds() -> None:
    output = StoreFileIO(InMemoryStore()).new_output("mem://t/m.avro")
    with pytest.raises(UsageError):
        compat.manifest_writer("puffins", DAY_SPEC, SCHEMA, output, 1)
    with pytest.raises(UsageError):
        compat.new_snapshot(
            compat.SnapshotIdentity(1, None, 1, 0),
            timestamp_ms=1,
            manifest_list="mem://t/s.avro",
            operation="compact",
            summary={},
        )


def test_partition_helpers() -> None:
    record = compat.partition_record((20788,))
    assert compat.partition_tuple(record) == (20788,)
    assert compat.partition_path(DAY_SPEC, SCHEMA, record) == "ts_day=2026-12-01"
    assert compat.partition_path(UNPARTITIONED_PARTITION_SPEC, SCHEMA, Record()) == ""
    assert compat.partition_tuple(Record()) == ()


def test_stale_sequence_error_is_recognized_only_for_that_message() -> None:
    assert compat.is_stale_sequence_error(
        ValueError("Cannot add snapshot with sequence number 2 older than last sequence number 3")
    )
    assert not compat.is_stale_sequence_error(ValueError("Snapshot with id 5 already exists"))
    assert not compat.is_stale_sequence_error(RuntimeError("older than last sequence number"))


def test_catalog_file_io_needs_a_store_in_the_properties() -> None:
    with pytest.raises(EnvironmentProblemError):
        compat.CatalogStoreFileIO({})
    with pytest.raises(EnvironmentProblemError):
        compat.CatalogStoreFileIO({compat.STORE_PROPERTY: "not a store"})


def test_sql_catalog_routes_all_table_io_through_the_store(env: Env) -> None:
    identifier = env.create_table("routed")
    table = env.raw_catalog.load_table(identifier)
    assert isinstance(table.io, compat.CatalogStoreFileIO)
    table.append(arrow_rows(rows_on(DAY1, range(4))).cast(table.schema().as_arrow()))
    written = {path for op, path, *_ in env.meter.records if op is StoreOp.PUT}
    assert sum(path.endswith(".parquet") for path in written) == 1
    assert sum(path.endswith(".metadata.json") for path in written) == 2
    assert sum(path.endswith(".avro") for path in written) == 2
    on_disk = {f"file://{p}" for p in (env.root / "warehouse").rglob("*") if p.is_file()}
    assert on_disk == written
    env.meter.records.clear()
    assert env.read_pyiceberg(identifier).num_rows == 4
    read = [path for op, path, *_ in env.meter.records if op is StoreOp.GET]
    assert any(path.endswith(".parquet") for path in read)
    assert any(path.endswith(".avro") for path in read)


def test_parquet_metrics_match_the_file(env: Env) -> None:
    identifier = env.create_table("metrics")
    ref = env.data_file(identifier, rows_on(DAY1, [3, 1, 2]), day_target(DAY1))
    assert ref.record_count == 3
    assert ref.metrics is not None
    assert ref.metrics.value_counts == {1: 3, 2: 3, 3: 3}
    assert ref.metrics.lower_bounds[1] == (1).to_bytes(8, "little")
    assert ref.metrics.upper_bounds[1] == (3).to_bytes(8, "little")
    assert ref.metrics.split_offsets == (4,)


def test_empty_deletion_vector_decodes_to_nothing() -> None:
    assert compat.deletion_vector_positions(compat.encode_deletion_vector([])).to_pylist() == []


@settings(max_examples=50, deadline=None)
@given(st.sets(st.integers(min_value=0, max_value=(5 << 32) + 1000), max_size=60))
def test_deletion_vector_round_trip(positions: set[int]) -> None:
    decoded = compat.deletion_vector_positions(compat.encode_deletion_vector(positions)).to_pylist()
    assert decoded == sorted(positions)


def test_an_entry_that_cannot_inherit_a_sequence_number_is_refused() -> None:
    """Spec review L5: such an entry read as sequence number 0, and every equality delete
    then applied to it."""
    store = InMemoryStore()
    output = StoreFileIO(store).new_output("mem://t/metadata/m.avro")
    with compat.manifest_writer("data", DAY_SPEC, SCHEMA, output, 11) as writer:
        writer.add_entry(compat.added_entry(11, compat.data_file_from_ref(_ref()), None))
    manifest = writer.to_manifest_file()
    manifest.sequence_number = 6
    (entry,) = compat.parse_manifest(manifest, store.get("mem://t/metadata/m.avro"))
    entry.sequence_number = None  # type: ignore[assignment]  # the invalid state a hostile manifest holds
    with pytest.raises(UntrustedMetadataError, match="no data sequence number"):
        compat.file_ref_from_entry(entry, DAY_SPEC, SCHEMA)


@pytest.mark.parametrize("outside", [2**31, -(2**31) - 1])
def test_an_equality_id_that_is_no_int_is_refused(outside: int) -> None:
    """A manifest that declares a list of long can hold one; the file we write declares int."""
    output = StoreFileIO(InMemoryStore()).new_output("mem://t/metadata/m.avro")
    ref = _ref(FileContent.EQUALITY_DELETES, equality_ids=(2**31 - 1, outside))
    with (
        compat.manifest_writer("deletes", DAY_SPEC, SCHEMA, output, 11) as writer,
        pytest.raises(UntrustedMetadataError, match=str(outside)),
    ):
        writer.add_entry(compat.added_entry(11, compat.data_file_from_ref(ref), None))


def test_a_spec_without_fields_or_with_only_void_fields_is_unpartitioned() -> None:
    assert compat.spec_is_unpartitioned(UNPARTITIONED_PARTITION_SPEC)
    assert not compat.spec_is_unpartitioned(DAY_SPEC)
    assert not _round_trip(_ref(), None).unpartitioned_spec
