"""Shared fixtures for the harness tests."""

from __future__ import annotations

from collections.abc import Callable, Iterator, Sequence
from pathlib import Path

import pytest
from hypothesis.internal.conjecture import engine

from tests.harness.engines import correct_engine, second_engine
from tidewater.harness.ops import Op
from tidewater.harness.readers import DuckDBReader
from tidewater.harness.run import RunResult, Script, replay, run_script
from tidewater.harness.scheduler import SchedulerConfig, scheduled_script
from tidewater.harness.world import EngineFactory, World, WorldConfig
from tidewater.iceberg import compat

Runner = Callable[..., RunResult]
WorldMaker = Callable[..., World]


def version_id(key: int, rev: int) -> int:
    """The id of one version of a row as the harness encodes it: the key above 20 bits of revision."""
    return (key << 20) + rev


def run_seed(
    root: Path,
    engines: Sequence[EngineFactory],
    seed: int,
    config: SchedulerConfig,
    *,
    duckdb_reader: DuckDBReader | None = None,
) -> RunResult:
    """One seeded run against a fresh warehouse under ``root``. Stops at the first violation."""
    script = scheduled_script(seed, config)
    return run_script(root, engines, WorldConfig(seed=seed), script, duckdb_reader=duckdb_reader)


@pytest.fixture(scope="session", autouse=True)
def shrinking_ends_by_count() -> Iterator[None]:
    """Hypothesis stops shrinking after 300 s of wall time, so on a loaded machine the example a
    failing state machine ends with depended on the load. Its limit on the number of shrinks stays."""
    with pytest.MonkeyPatch.context() as patch:
        patch.setattr(engine, "MAX_SHRINKING_SECONDS", 24 * 3600)
        yield


@pytest.fixture(scope="session")
def duckdb_reader() -> Iterator[DuckDBReader]:
    """One DuckDB connection for the whole session: opening one costs about half a second."""
    reader = DuckDBReader()
    yield reader
    reader.close()


@pytest.fixture
def make_world(tmp_path: Path, duckdb_reader: DuckDBReader) -> Iterator[WorldMaker]:
    """Worlds over fresh warehouses, closed at teardown."""
    made: list[World] = []

    def make(
        engines: Sequence[EngineFactory] = (correct_engine, second_engine),
        config: WorldConfig | None = None,
        **kwargs: object,
    ) -> World:
        root = tmp_path / f"world-{len(made)}"
        # Every world has the same locations, and PyIceberg keeps manifests by their path. A test that
        # writes through PyIceberg would be given those of a world an earlier test left in this process.
        compat.forget_cached_manifests()
        world = World(root, engines, config, duckdb_reader=duckdb_reader, **kwargs)  # type: ignore[arg-type]  # test passthrough of keyword options
        made.append(world)
        return world

    yield make
    for world in made:
        world.close()


@pytest.fixture
def run(tmp_path: Path, duckdb_reader: DuckDBReader) -> Runner:
    """Run a script or replay operations in a fresh warehouse."""
    count = [0]

    def go(
        script: Script | Sequence[Op],
        engines: Sequence[EngineFactory] = (correct_engine, second_engine),
        config: WorldConfig | None = None,
    ) -> RunResult:
        count[0] += 1
        root = tmp_path / f"run-{count[0]}"
        chosen = config if config is not None else WorldConfig(seed=1)
        if callable(script):
            return run_script(root, engines, chosen, script, duckdb_reader=duckdb_reader)
        return replay(root, engines, chosen, script, duckdb_reader=duckdb_reader)

    return go
