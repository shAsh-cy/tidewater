"""Spark as an extra reader of the model tier: every state of every scenario, and a lost file."""

from __future__ import annotations

from collections.abc import Iterator
from pathlib import Path

import pyarrow as pa
import pytest

from tests.harness.engines import correct_engine, second_engine
from tests.support.spark import running_spark
from tidewater.adapters.spark import SparkProcess
from tidewater.core.protocols import TableState
from tidewater.harness.ops import append, delete, read
from tidewater.harness.placement import Placement
from tidewater.harness.readers import DuckDBReader, PlacedSparkReader
from tidewater.harness.scenarios import SCENARIOS, Scenario
from tidewater.harness.world import World, WorldConfig

pytestmark = pytest.mark.slow
SCALE = 2


@pytest.fixture(scope="module")
def process(tmp_path_factory: pytest.TempPathFactory) -> Iterator[SparkProcess]:
    yield from running_spark(tmp_path_factory.mktemp("spark"))


class CountingReader(PlacedSparkReader):
    """Keeps the snapshots Spark returned rows for."""

    def __init__(self, process: SparkProcess, placement: Placement) -> None:
        super().__init__(process, placement)
        self.returned: list[int | None] = []

    def read(self, state: TableState, snapshot_id: int | None = None) -> pa.Table:
        rows = super().read(state, snapshot_id)
        self.returned.append(snapshot_id)
        return rows


@pytest.mark.parametrize("scenario", SCENARIOS, ids=lambda scenario: scenario.name)
def test_spark_agrees_on_every_state_of_every_scenario(
    tmp_path: Path, process: SparkProcess, duckdb_reader: DuckDBReader, scenario: Scenario
) -> None:
    spark = CountingReader(process, Placement.at(tmp_path))
    world = World(
        tmp_path,
        (correct_engine, second_engine),
        WorldConfig(seed=1),
        duckdb_reader=duckdb_reader,
        extra_readers=(spark,),
    )
    try:
        scenario.script(SCALE)(world)
        assert world.violations == []
        assert scenario.missing(world.facts) == []
        assert len(spark.returned) == world.checker.snapshots_read > 0
    finally:
        world.close()


def test_spark_reports_a_lost_file_by_its_fixed_name(
    tmp_path: Path, process: SparkProcess, duckdb_reader: DuckDBReader
) -> None:
    spark = PlacedSparkReader(process, Placement.at(tmp_path))
    world = World(tmp_path, (correct_engine,), duckdb_reader=duckdb_reader, extra_readers=(spark,))
    try:
        assert not world.apply(append(0, 6)).violations
        assert not world.apply(delete([1])).violations
        for data in (tmp_path / "warehouse").rglob("*.parquet"):
            data.unlink()
        lost = [found for found in world.apply(read()).violations if found.reader == "spark"]
        assert len(lost) >= 1
        assert "File /tidewater/model/warehouse/" in lost[0].summary
        assert str(tmp_path) not in lost[0].summary
    finally:
        world.close()


def test_spark_reports_a_delete_file_lost_after_an_earlier_read(
    tmp_path: Path, process: SparkProcess, duckdb_reader: DuckDBReader
) -> None:
    """Every world shares one process, so nothing Spark kept from a read may answer the next one."""
    spark = PlacedSparkReader(process, Placement.at(tmp_path))
    world = World(tmp_path, (correct_engine,), duckdb_reader=duckdb_reader, extra_readers=(spark,))
    try:
        assert not world.apply(append(0, 6)).violations
        data = set((tmp_path / "warehouse").rglob("*.parquet"))
        assert not world.apply(delete([1])).violations
        (lost,) = set((tmp_path / "warehouse").rglob("*.parquet")) - data
        lost.unlink()
        found = [violation for violation in world.apply(read()).violations if violation.reader == "spark"]
        assert any(lost.name in violation.summary for violation in found)
    finally:
        world.close()
