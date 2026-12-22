"""The PyIceberg reader of the harness works out the schema of a file layout once, and reads every file."""

from __future__ import annotations

from collections import Counter
from pathlib import Path

import pyarrow as pa
import pyiceberg.io.pyarrow as pyiceberg_arrow
import pytest
from pyiceberg.schema import Schema

from tests.harness.conftest import WorldMaker
from tidewater.adapters import readers as adapter_readers
from tidewater.core.errors import ReadFailedError
from tidewater.harness import ops, readers
from tidewater.harness.manifests import Entry
from tidewater.harness.placement import Placement
from tidewater.harness.world import World
from tidewater.store.fileio import StoreFileIO


@pytest.fixture
def world(make_world: WorldMaker) -> World:
    world = make_world()
    for first in (1, 101, 201):
        assert not world.apply(ops.append(first, 40, files=8)).violations
    assert not world.apply(ops.delete([4, 105])).violations
    return world


def data_files(world: World) -> tuple[Entry, ...]:
    head = world.state().metadata.snapshot_by_name("main")
    assert head is not None
    return world.manifests.snapshot(head).data_files


def test_a_file_layout_is_converted_once_for_all_files_and_reads(world: World, monkeypatch: pytest.MonkeyPatch) -> None:
    converted: Counter[bytes] = Counter()
    original = pyiceberg_arrow.pyarrow_to_schema

    def counting(schema: pa.Schema, *options: object) -> Schema:
        converted[schema.serialize().to_pybytes()] += 1
        found: Schema = original(schema, *options)  # type: ignore[arg-type]
        return found

    monkeypatch.setattr(readers, "_FILE_SCHEMAS", readers._FileSchemas(counting))
    reader = readers.PyIcebergReader(world.store)
    for _ in range(3):
        assert reader.read(world.state()).num_rows == 118
    files = data_files(world)
    assert len(files) >= 24
    assert 0 < sum(converted.values()) == len(converted) < 4
    assert pyiceberg_arrow.pyarrow_to_schema is original


def test_reads_that_overlap_leave_pyiceberg_as_it_was() -> None:
    original = pyiceberg_arrow.pyarrow_to_schema
    first, second = readers._FILE_SCHEMAS.in_use(), readers._FILE_SCHEMAS.in_use()
    first.__enter__()
    second.__enter__()
    first.__exit__(None, None, None)
    second.__exit__(None, None, None)
    assert pyiceberg_arrow.pyarrow_to_schema is original


def test_the_rows_are_those_of_a_scan_that_converts_for_every_file(world: World) -> None:
    plain = adapter_readers.PyIcebergReader.for_io(StoreFileIO(world.store)).read(world.state())
    read = readers.PyIcebergReader(world.store).read(world.state())
    assert read.schema.equals(plain.schema, check_metadata=True)
    assert read.equals(plain)


def test_layouts_that_differ_only_in_field_ids_are_kept_apart() -> None:
    schemas = readers._FileSchemas(pyiceberg_arrow.pyarrow_to_schema)
    layouts = [pa.schema([pa.field("k", pa.int64(), metadata={"PARQUET:field_id": number})]) for number in ("1", "2")]
    assert layouts[0] == layouts[1]
    assert [schemas(layout).field_ids for layout in layouts] == [{1}, {2}]


def test_a_file_that_went_away_after_a_read_fails_the_next(world: World) -> None:
    reader = readers.PyIcebergReader(world.store)
    state = world.state()
    assert reader.read(state).num_rows == 118
    victim = data_files(world)[0].path
    Path(Placement.at(world.root).real(victim).removeprefix("file://")).unlink()
    with pytest.raises(ReadFailedError, match="FileNotFoundError"):
        reader.read(state)
