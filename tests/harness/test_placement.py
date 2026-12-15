"""Model-tier locations name a fixed root; the directory of the run is behind it (docs/adr/0097)."""

from __future__ import annotations

from pathlib import Path
from typing import Any

import duckdb
import pytest

from tests.harness.conftest import WorldMaker
from tidewater.core.errors import (
    ObjectNotFoundError,
    PermanentStoreError,
    ReaderUnsupportedError,
    ReadFailedError,
)
from tidewater.core.protocols import Reader
from tidewater.harness import ops
from tidewater.harness import readers as harness_readers
from tidewater.harness.placement import VIRTUAL_ROOT, VIRTUAL_WAREHOUSE, PlacedStore, Placement
from tidewater.harness.readers import DuckDBReader, PlacedDuckDBReader, PyIcebergReader, ReferenceReader
from tidewater.store.local import LocalStore

TABLE = f"{VIRTUAL_WAREHOUSE}/db/t"


@pytest.fixture
def placed(tmp_path: Path) -> PlacedStore:
    return PlacedStore(LocalStore(), Placement.at(tmp_path / "real"))


class TestPlacedStore:
    def test_an_object_is_a_file_under_the_real_directory(self, placed: PlacedStore, tmp_path: Path) -> None:
        placed.put(f"{TABLE}/data/a.parquet", b"abc")
        assert (tmp_path / "real" / "warehouse" / "db" / "t" / "data" / "a.parquet").read_bytes() == b"abc"
        assert placed.get(f"{TABLE}/data/a.parquet") == b"abc"
        assert placed.get_range(f"{TABLE}/data/a.parquet", 1, 1) == b"b"
        assert placed.exists(f"{TABLE}/data/a.parquet")
        assert not Path(VIRTUAL_ROOT).exists()

    def test_what_comes_back_names_the_fixed_root(self, placed: PlacedStore) -> None:
        placed.put(f"{TABLE}/data/a.parquet", b"abc")
        placed.put(f"{TABLE}/data/b.parquet", b"de")
        assert placed.head(f"{TABLE}/data/a.parquet").path == f"{TABLE}/data/a.parquet"
        listed = [(info.path, info.size_bytes) for info in placed.list(f"{TABLE}/")]
        assert listed == [(f"{TABLE}/data/a.parquet", 3), (f"{TABLE}/data/b.parquet", 2)]
        placed.delete(f"{TABLE}/data/a.parquet")
        assert [info.path for info in placed.list(f"{TABLE}/data/")] == [f"{TABLE}/data/b.parquet"]

    @pytest.mark.parametrize(
        "spelling",
        [
            f"file:{VIRTUAL_ROOT}/warehouse/db/t/data/a.parquet",
            f"{VIRTUAL_ROOT}/warehouse/db/t/data/a.parquet",
            f"file://{VIRTUAL_ROOT}/warehouse/db/t//data/a.parquet",
        ],
    )
    def test_another_spelling_of_a_location_is_left_to_the_store(self, placed: PlacedStore, spelling: str) -> None:
        placed.put(f"{TABLE}/data/a.parquet", b"abc")
        assert placed.get(spelling) == b"abc"
        assert placed.head(spelling).path == spelling

    def test_a_spelling_the_store_refuses_is_still_refused(self, placed: PlacedStore) -> None:
        placed.put(f"{TABLE}/data/a.parquet", b"abc")
        with pytest.raises(PermanentStoreError, match="not an object location"):
            placed.get(f"{TABLE}/data/../data/a.parquet")
        with pytest.raises(PermanentStoreError, match="not an object location"):
            placed.get(f"{TABLE}/data/a.parquet/")

    def test_an_error_names_the_fixed_root_and_keeps_its_type(self, placed: PlacedStore, tmp_path: Path) -> None:
        with pytest.raises(ObjectNotFoundError) as caught:
            placed.get(f"{TABLE}/data/none.parquet")
        assert VIRTUAL_ROOT in str(caught.value)
        assert str(tmp_path) not in str(caught.value)
        assert isinstance(caught.value.__cause__, ObjectNotFoundError)

    def test_a_location_outside_the_fixed_root_is_not_moved(self, placed: PlacedStore, tmp_path: Path) -> None:
        outside = tmp_path / "elsewhere" / "x.bin"
        placed.put(f"file://{outside}", b"1")
        assert outside.read_bytes() == b"1"


class TestWorldLocations:
    def test_nothing_in_a_table_names_the_directory_of_the_run(self, make_world: WorldMaker, tmp_path: Path) -> None:
        world = make_world()
        script = [
            ops.append(1, 12, days=[0, 1], files=2),
            ops.append(40, 6, via=ops.VIA_PYICEBERG),
            ops.delete([2, 3]),
            ops.upsert([5]),
            ops.read(),
        ]
        for op in script:
            assert not world.apply(op).violations
        state = world.state()
        assert state.metadata_location.startswith(f"{TABLE}/metadata/")
        assert state.metadata.location == TABLE
        stored = [path for path in world.root.rglob("warehouse/**/*") if path.is_file()]
        assert len(stored) > 10
        directory = str(tmp_path).encode()
        assert [path.name for path in stored if directory in path.read_bytes()] == []
        assert all(VIRTUAL_ROOT.encode() in path.read_bytes() for path in stored if path.suffix == ".json")

    def test_every_reader_reads_a_placed_table(self, make_world: WorldMaker, duckdb_reader: DuckDBReader) -> None:
        world = make_world()
        assert not world.apply(ops.append(1, 9, files=2)).violations
        assert not world.apply(ops.delete([4])).violations
        assert not world.apply(ops.read()).violations
        state = world.state()
        readers: list[Reader] = [
            PyIcebergReader(world.store),
            PlacedDuckDBReader(duckdb_reader, Placement.at(world.root)),
            ReferenceReader(world.store, world.manifests),
        ]
        assert [reader.read(state).num_rows for reader in readers] == [8, 8, 8]
        with pytest.raises(ReadFailedError):
            duckdb_reader.read(state)

    def test_a_reason_names_the_fixed_root(self, make_world: WorldMaker, tmp_path: Path) -> None:
        world = make_world()
        assert not world.apply(ops.append(1, 9, files=2)).violations
        head = world.state().metadata.snapshot_by_name("main")
        assert head is not None
        victim = world.manifests.snapshot(head).data_files[0].path
        Path(Placement.at(world.root).real(victim).removeprefix("file://")).unlink()
        found = world.apply(ops.read()).violations
        assert found
        text = " ".join(f"{one.summary} {' '.join(one.paths)}" for one in found)
        assert VIRTUAL_ROOT in text
        assert str(tmp_path) not in text

    def test_two_worlds_of_one_seed_do_not_see_each_other(self, make_world: WorldMaker) -> None:
        """Same seed, same file names, other content: PyIceberg's process-wide cache of
        manifest-list rows is keyed by path, and a kept row of the other world would put a
        wrong manifest length into the next manifest list."""
        first, second = make_world(), make_world()
        assert not first.apply(ops.append(1, 4, via=ops.VIA_PYICEBERG)).violations
        assert not second.apply(ops.append(1, 30, days=[0, 1, 2], via=ops.VIA_PYICEBERG)).violations
        assert not first.apply(ops.append(10, 4, via=ops.VIA_PYICEBERG)).violations
        assert not second.apply(ops.append(50, 5, via=ops.VIA_PYICEBERG)).violations
        assert not first.apply(ops.read()).violations
        assert not second.apply(ops.read()).violations


class _Refusing:
    """A DuckDB connection whose every query raises ``error``."""

    def __init__(self, error: duckdb.Error) -> None:
        self.error = error
        self.queries: list[str] = []

    def sql(self, query: str) -> Any:
        self.queries.append(query)
        raise self.error

    def close(self) -> None:
        self.queries.clear()


@pytest.mark.parametrize(
    ("error", "expected"),
    [
        (duckdb.NotImplementedException("Equality deletes need the relevant columns"), ReaderUnsupportedError),
        (duckdb.NotSupportedError("deletion vectors"), ReaderUnsupportedError),
        (duckdb.IOException("HTTP 404 Not Found"), ReadFailedError),
        (duckdb.InvalidInputException("this table feature is not supported"), ReadFailedError),
    ],
)
def test_a_read_of_a_placed_table_is_judged_by_the_rule_of_the_adapters(
    make_world: WorldMaker, monkeypatch: pytest.MonkeyPatch, error: duckdb.Error, expected: type[Exception]
) -> None:
    world = make_world()
    assert not world.apply(ops.append(1, 3)).violations
    state = world.state()
    refusing = _Refusing(error)
    monkeypatch.setattr(harness_readers, "open_local_session", lambda: refusing)
    reader = PlacedDuckDBReader(DuckDBReader(), Placement.at(world.root))
    with pytest.raises(expected, match=r"^duckdb: ") as caught:
        reader.read(state)
    assert caught.value.__cause__ is error
    assert "allow_moved_paths = true" in refusing.queries[0]
    assert str(world.root) in refusing.queries[0]


def test_an_error_of_duckdb_names_the_fixed_root(make_world: WorldMaker, duckdb_reader: DuckDBReader) -> None:
    world = make_world()
    assert not world.apply(ops.append(1, 3)).violations
    state = world.state()
    placement = Placement.at(world.root)
    Path(placement.real(state.metadata_location).removeprefix("file://")).unlink()
    with pytest.raises(ReadFailedError) as caught:
        PlacedDuckDBReader(duckdb_reader, placement).read(state)
    assert str(world.root) not in str(caught.value)
    assert VIRTUAL_ROOT in str(caught.value)
