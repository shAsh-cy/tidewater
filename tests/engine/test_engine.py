from __future__ import annotations

import shutil
from pathlib import Path

import pytest

import tidewater
from tests.engine.support import Env, finish
from tests.engine.v3_support import v3_catalog
from tests.support.tables import DAY1, DAY2, rows_on
from tidewater.core.errors import RefusedError, UsageError
from tidewater.core.outcome import OutcomeKind
from tidewater.core.protocols import MaintenanceEngine, MaintenanceRequest, StoreOp
from tidewater.core.types import OpKind, Phase
from tidewater.core.units import DAY_MS, HOUR_MS
from tidewater.engine.engine import TidewaterEngine
from tidewater.engine.inspect import inspect_table, size_bucket
from tidewater.engine.planner import plan
from tidewater.iceberg.reachability import reachable


def test_engine_identity_and_capabilities(env: Env) -> None:
    engine: MaintenanceEngine = TidewaterEngine(env.ctx())
    assert engine.name == "tidewater"
    assert engine.version == tidewater.__version__
    assert engine.capabilities() == frozenset(OpKind)


def test_unknown_or_invalid_options_are_usage_errors(env: Env) -> None:
    identifier = env.create_table()
    engine = TidewaterEngine(env.ctx())
    with pytest.raises(UsageError, match="unknown engine option"):
        engine.start(MaintenanceRequest(identifier, OpKind.COMPACT, options={"target_size": 5}))
    with pytest.raises(UsageError, match="wrong type"):
        engine.start(MaintenanceRequest(identifier, OpKind.COMPACT, options={"allow_delete": "yes"}))


@pytest.mark.parametrize("op", [OpKind.EXPIRE, OpKind.ORPHANS, OpKind.DANGLING])
def test_a_partition_filter_is_refused_where_it_cannot_be_honoured(env: Env, op: OpKind) -> None:
    """Quality review M8: the filter was dropped and the operation ran on the whole table."""
    identifier = env.create_table()
    engine = TidewaterEngine(env.ctx())
    with pytest.raises(UsageError, match="cannot be restricted to partitions"):
        engine.start(MaintenanceRequest(identifier, op, partitions=("ts_day=2026-12-01",)))
    run = engine.start(MaintenanceRequest(identifier, OpKind.COMPACT, partitions=("ts_day=2026-12-01",)))
    assert finish(run)[1].kind is OutcomeKind.NOTHING_TO_DO


def test_outcome_is_valid_only_after_the_last_step(env: Env) -> None:
    identifier = env.create_table()
    run = env.start(identifier, OpKind.COMPACT)
    with pytest.raises(UsageError, match="has not finished"):
        run.outcome()
    assert run.step() is Phase.PLAN
    assert run.step() is None
    assert run.step() is None
    assert run.outcome().kind is OutcomeKind.NOTHING_TO_DO


def test_a_missing_table_is_a_failed_outcome(env: Env) -> None:
    phases, outcome = finish(env.start("db.nope", OpKind.EXPIRE))
    assert phases == [Phase.PLAN]
    assert outcome.kind is OutcomeKind.FAILED
    assert "no such table" in outcome.reason


def test_request_options_override_the_engine_config(env: Env) -> None:
    identifier = env.create_table()
    for start in (0, 5):
        env.append_day(identifier, DAY1, range(start, start + 5))
    assert env.run(identifier, OpKind.COMPACT, env.ctx(min_input_files=3)).kind is OutcomeKind.NOTHING_TO_DO
    assert env.run(identifier, OpKind.COMPACT, env.ctx(min_input_files=3), min_input_files=2).kind is (
        OutcomeKind.COMMITTED
    )


# --- format versions ---------------------------------------------------------------------


@pytest.mark.parametrize("op", [OpKind.COMPACT, OpKind.DANGLING])
def test_format_v3_rewrites_are_refused(env: Env, op: OpKind) -> None:
    catalog = v3_catalog(env)
    catalog.add_snapshot(env, rows_on(DAY1, [1, 2]), "a")
    catalog.add_snapshot(env, rows_on(DAY1, [3, 4]), "b")
    before = {info.path for info in env.store.list(f"file://{env.root}/")}
    env.meter.reset()

    phases, outcome = finish(env.start("db.v3", op, env.ctx(catalog=catalog)))

    assert phases == [Phase.PLAN]
    assert outcome.kind is OutcomeKind.REFUSED
    assert "format v3" in outcome.reason
    assert outcome.exit_code == 4
    assert env.meter.counts.get(StoreOp.PUT, 0) == 0
    assert env.meter.counts.get(StoreOp.DELETE, 0) == 0
    assert {info.path for info in env.store.list(f"file://{env.root}/")} == before
    with pytest.raises(RefusedError, match="format v3"):
        plan(env.ctx(catalog=catalog), "db.v3", (op,))


def test_format_v3_expiry_works_and_cleans_up(env: Env) -> None:
    catalog = v3_catalog(env)
    first = catalog.add_snapshot(env, rows_on(DAY1, [1, 2]), "a")
    env.clock.advance(HOUR_MS)
    second = catalog.add_snapshot(env, rows_on(DAY1, [3, 4]), "b")
    env.clock.advance(HOUR_MS)
    ctx = env.ctx(catalog=catalog)

    phases, outcome = finish(env.start("db.v3", OpKind.EXPIRE, ctx, older_than_ms=0, allow_delete=True))

    assert phases == [Phase.PLAN, Phase.COMMIT, Phase.CLEANUP]
    assert outcome.kind is OutcomeKind.COMMITTED
    assert len(catalog.state.metadata.snapshots) == 1
    assert catalog.state.metadata.format_version == 3
    assert first.path in outcome.files_deleted
    assert len(outcome.files_deleted) == 3
    stored = {info.path for info in env.store.list(f"{catalog.state.metadata.location}/")}
    assert first.path not in stored
    assert second.path in stored
    assert reachable(catalog.state, env.store).data_files == frozenset({second.path})


def test_format_v3_orphan_cleanup_works(env: Env) -> None:
    catalog = v3_catalog(env)
    live = catalog.add_snapshot(env, rows_on(DAY1, [1, 2]), "a")
    orphan = f"{catalog.state.metadata.location}/data/orphan.parquet"
    env.store.put(orphan, b"x")
    env.clock.advance(4 * DAY_MS)
    ctx = env.ctx(catalog=catalog)

    outcome = env.run("db.v3", OpKind.ORPHANS, ctx, allow_delete=True, max_delete_fraction=1.0)

    assert outcome.kind is OutcomeKind.COMMITTED
    assert outcome.files_deleted == (orphan,)
    stored = {info.path for info in env.store.list(f"{catalog.state.metadata.location}/")}
    assert live.path in stored
    assert orphan not in stored


def test_format_v1_rewrites_are_refused(env: Env) -> None:
    identifier = env.create_table("v1", partitioned=False, properties={"format-version": "1"})
    outcome = env.run(identifier, OpKind.COMPACT)
    assert outcome.kind is OutcomeKind.REFUSED
    assert "format v1" in outcome.reason


# --- determinism -------------------------------------------------------------------------


def scenario(root: Path, seed: int) -> tuple[str, list[str], list[str]]:
    """Build a table, plan and compact it. Returns the plan hash, data and manifest file names."""
    env = Env(root, seed=seed)
    identifier = env.create_table()
    for start in range(0, 40, 5):
        day = DAY1 if start < 20 else DAY2
        env.append_day(identifier, day, range(start, start + 5))
    planned = plan(env.ctx(), identifier, (OpKind.COMPACT,))
    outcome = env.run(identifier, OpKind.COMPACT)
    assert outcome.kind is OutcomeKind.COMMITTED
    names = sorted(path for path in env.stored(identifier) if not path.endswith(".metadata.json"))
    env.raw_catalog.close()
    return planned.sha256, [name for name in names if "/data/" in name], [n for n in names if "/metadata/" in n]


def test_the_same_seed_and_clock_give_the_same_plan_hash_and_file_names(tmp_path: Path) -> None:
    root = tmp_path / "env"
    first = scenario(root, seed=11)
    shutil.rmtree(root)
    second = scenario(root, seed=11)
    shutil.rmtree(root)
    other = scenario(root, seed=12)
    assert first == second
    assert first[1] != other[1]
    assert first[2] != other[2]


# --- inspect -----------------------------------------------------------------------------


def test_inspect_reports_sizes_delete_pressure_snapshots_and_manifests(env: Env) -> None:
    identifier = env.create_table()
    first = env.append_day(identifier, DAY1, range(0, 10))
    env.append_day(identifier, DAY1, range(10, 20))
    env.append_day(identifier, DAY2, range(20, 30))
    env.delete_positions(identifier, first, [0, 1, 2, 3, 4])
    env.clock.advance(HOUR_MS)

    health = inspect_table(env.ctx(), identifier)

    assert health.snapshot_count == 4
    assert health.format_version == 2
    assert health.current_snapshot_id == env.head(identifier)
    assert health.manifest_count == 4
    assert health.data_files == 3
    assert health.delete_files == 1
    assert health.newest_snapshot_age_ms == HOUR_MS
    assert health.oldest_snapshot_age_ms == HOUR_MS + 3000
    day1, day2 = health.partitions
    assert (day1.partition_path, day1.data_files, day1.rows) == ("ts_day=2026-12-01", 2, 20)
    assert day1.size_histogram == {"under 1 MiB": 2}
    assert (day1.delete_files, day1.position_delete_files, day1.equality_delete_files) == (1, 1, 0)
    assert day1.estimated_deleted_row_ratio == pytest.approx(0.25)
    assert (day2.delete_files, day2.estimated_deleted_row_ratio) == (0, 0.0)
    as_dict = health.to_dict()
    assert as_dict["partitions"][0]["size_histogram"] == {"under 1 MiB": 2}
    assert as_dict["data_bytes"] == health.data_bytes


def test_inspect_an_empty_table(env: Env) -> None:
    health = inspect_table(env.ctx(), env.create_table())
    assert (health.snapshot_count, health.oldest_snapshot_age_ms, health.partitions) == (0, None, ())


def test_size_buckets() -> None:
    assert size_bucket(0) == "under 1 MiB"
    assert size_bucket(1024 * 1024) == "1 to 8 MiB"
    assert size_bucket(100 * 1024 * 1024) == "64 to 128 MiB"
    assert size_bucket(1 << 40) == "512 MiB and over"


def test_commits_never_delete_old_metadata_files(env: Env) -> None:
    """Security review L1: PyIceberg can delete old metadata files after a commit through an
    unguarded FileIO delete. That happens in a code path the catalog wrapper does not use;
    this pins it, because a PyIceberg upgrade could change which path a commit takes."""
    properties = {"write.metadata.delete-after-commit.enabled": "true", "write.metadata.previous-versions-max": "1"}
    identifier = env.create_table(partitioned=False, properties=properties)
    written = [env.state(identifier).metadata_location]
    for number in range(4):
        env.append(identifier, rows_on(DAY1, [number]))
        written.append(env.state(identifier).metadata_location)
    assert len(set(written)) == 5
    assert all(env.store.exists(location) for location in written)
