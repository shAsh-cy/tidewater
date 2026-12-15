from __future__ import annotations

import dataclasses

import pytest

from tests.engine.support import Env
from tests.support.tables import DAY1, DAY2
from tidewater.core.errors import RefusedError, SafetyAbortError
from tidewater.core.protocols import StoreOp
from tidewater.core.types import FileContent, FileRef, OpKind, SnapshotChange
from tidewater.core.units import DAY_MS, HOUR_MS, MIB
from tidewater.engine.config import EngineConfig
from tidewater.engine.planner import (
    Candidate,
    compaction_actions,
    estimated_delete_ratio,
    group_reason,
    is_candidate,
    is_delete_heavy,
    is_small,
    pack,
    plan,
    worth_rewriting,
)
from tidewater.engine.priced_cost import PricedCostPredictor, default_price_tables
from tidewater.iceberg.metadata import load_view


def file_of(name: str, size: int, rows: int = 100) -> FileRef:
    return FileRef(f"file:///t/data/{name}", FileContent.DATA, 0, (), "", rows, size, 1)


def candidate(name: str, size: int, ratio: float = 0.0) -> Candidate:
    return Candidate(file_of(name, size), (), ratio)


# --- single rules ------------------------------------------------------------------------


def test_small_file_rule() -> None:
    config = EngineConfig(target_file_size_bytes=1000, small_file_fraction=0.75)
    assert is_small(file_of("a", 749), config)
    assert not is_small(file_of("a", 750), config)


def test_delete_heavy_rule() -> None:
    config = EngineConfig(delete_ratio_threshold=0.1)
    assert is_delete_heavy(0.11, config)
    assert not is_delete_heavy(0.1, config)
    assert is_candidate(candidate("big", 10**12, ratio=0.5), config)
    assert not is_candidate(candidate("big", 10**12, ratio=0.05), config)
    assert is_candidate(candidate("small", 10), config)


def test_estimated_delete_ratio_splits_shared_delete_files() -> None:
    data = file_of("a", 1000, rows=100)
    scoped = dataclasses.replace(file_of("d1", 10, rows=20), content=FileContent.POSITION_DELETES)
    shared = dataclasses.replace(file_of("d2", 10, rows=40), content=FileContent.POSITION_DELETES)
    assert estimated_delete_ratio(data, (), {}) == 0.0
    assert estimated_delete_ratio(data, (scoped,), {scoped.path: 1}) == pytest.approx(0.2)
    assert estimated_delete_ratio(data, (scoped, shared), {scoped.path: 1, shared.path: 4}) == pytest.approx(0.3)
    assert estimated_delete_ratio(data, (dataclasses.replace(shared, record_count=10**6),), {}) == 1.0
    assert estimated_delete_ratio(file_of("empty", 10, rows=0), (scoped,), {}) == 0.0


def test_pack_is_first_fit_decreasing_and_deterministic() -> None:
    sizes = {"e": 2, "a": 5, "c": 3, "b": 4, "d": 3}
    files = [candidate(name, size) for name, size in sizes.items()]
    packed = pack(files, capacity_bytes=7)
    assert [[c.file.path.rsplit("/", 1)[1] for c in group] for group in packed] == [["a", "e"], ["b", "c"], ["d"]]
    assert pack(list(reversed(files)), 7) == packed
    oversize = pack([candidate("huge", 100), candidate("tiny", 1)], 7)
    assert [len(group) for group in oversize] == [1, 1]
    assert pack([], 7) == []


def test_worth_rewriting_rule() -> None:
    config = EngineConfig(min_input_files=2)
    assert worth_rewriting([candidate("a", 1), candidate("b", 1)], config)
    assert not worth_rewriting([candidate("a", 1)], config)
    assert worth_rewriting([candidate("a", 1, ratio=0.5)], config)


def test_reason_names_the_counts_and_the_limit() -> None:
    config = EngineConfig()
    group = [candidate(f"f{n}", MIB) for n in range(14)]
    assert group_reason(group, 3, config) == "14 file(s) under 96 MiB; 3 delete file(s) apply"
    heavy = [candidate("big", 500 * MIB, ratio=0.4)]
    assert group_reason(heavy, 1, config) == (
        "0 file(s) under 96 MiB; 1 file(s) with more than 10% of rows deleted; 1 delete file(s) apply"
    )


# --- plans on real tables ----------------------------------------------------------------


def fragmented(env: Env) -> str:
    identifier = env.create_table()
    for start in range(0, 40, 5):
        env.append_day(identifier, DAY1 if start < 20 else DAY2, range(start, start + 5))
    return identifier


def test_plan_is_a_dry_run_and_reads_each_manifest_once(env: Env) -> None:
    identifier = fragmented(env)
    state = env.state(identifier)
    env.meter.reset()
    load_view(state, env.store)
    view_reads = env.meter.counts.get(StoreOp.GET, 0)
    head = env.head(identifier)
    stored = env.stored(identifier)
    env.meter.reset()

    planned = plan(env.ctx(), identifier, (OpKind.COMPACT,))

    metadata_reads = sum(1 for op, path in env.meter.paths if op is StoreOp.GET and path.endswith(".json"))
    assert env.meter.counts.get(StoreOp.GET, 0) - metadata_reads == view_reads
    assert env.meter.counts.get(StoreOp.PUT, 0) == 0
    assert env.meter.counts.get(StoreOp.DELETE, 0) == 0
    assert env.head(identifier) == head
    assert env.stored(identifier) == stored
    assert planned.starting_snapshot_id == head
    assert planned.created_at_ms == env.clock.now_ms()
    assert planned.table_location == env.location(identifier)


def test_compaction_plan_has_one_action_per_partition_group(env: Env) -> None:
    identifier = fragmented(env)
    view = env.view(identifier)
    planned = plan(env.ctx(), identifier, (OpKind.COMPACT,))

    assert [action.id for action in planned.actions] == ["compact-0001", "compact-0002"]
    assert [action.partition_path for action in planned.actions] == ["ts_day=2026-12-01", "ts_day=2026-12-02"]
    first = planned.actions[0]
    day1 = [file for file in view.data_files if file.partition_path == "ts_day=2026-12-01"]
    assert sorted(first.inputs) == sorted(file.path for file in day1)
    assert first.input_bytes == sum(file.size_bytes for file in day1)
    assert first.input_rows == 20
    assert first.delete_inputs == ()
    assert first.reason == "4 file(s) under 96 MiB; 0 delete file(s) apply"
    # Four data files, the manifest list and every manifest are read; one data file, two
    # manifests and the manifest list are written (quality review M1, M3: one vocabulary).
    assert first.cost.terms == {
        "data_file_gets": 4,
        "delete_file_gets": 0,
        "manifest_list_gets": 1,
        "manifest_gets": len(view.manifests),
        "output_puts": 1,
        "output_multipart_requests": 0,
        "manifest_puts": 2,
        "manifest_list_puts": 1,
    }
    assert first.cost.requests.class_b == 4 + 1 + len(view.manifests)
    assert first.cost.requests.class_a == 1 + 2 + 1
    assert first.cost.requests.bytes_read == first.input_bytes + (1 + len(view.manifests)) * 8192
    assert (first.cost.dollars, first.cost.payback_reads) == ({}, None)
    priced_ctx = dataclasses.replace(env.ctx(), cost=PricedCostPredictor())
    priced = plan(priced_ctx, identifier, (OpKind.COMPACT,)).actions[0].cost
    assert (priced.requests.class_a, priced.requests.class_b, priced.terms) == (
        first.cost.requests.class_a,
        first.cost.requests.class_b,
        first.cost.terms,
    )
    assert priced.dollars["r2"] > 0
    # Three fewer GETs per scan afterwards, against four PUTs and the GETs of the rewrite.
    r2 = default_price_tables()[0]
    assert priced.payback_reads == pytest.approx(priced.dollars["r2"] / r2.dollars(0, 3))


def test_plan_records_every_config_value(env: Env) -> None:
    identifier = fragmented(env)
    ctx = env.ctx(min_input_files=3, older_than_ms=5)
    planned = plan(ctx, identifier, (OpKind.COMPACT,))
    assert planned.config == ctx.config.to_dict()
    assert set(planned.config) == {field.name for field in dataclasses.fields(EngineConfig)}
    assert planned.config["min_input_files"] == 3


def test_plan_lists_the_delete_files_that_apply(env: Env) -> None:
    identifier = env.create_table()
    first = env.append_day(identifier, DAY1, range(0, 10))
    env.append_day(identifier, DAY1, range(10, 20))
    delete = env.delete_positions(identifier, first, [0, 1, 2])
    planned = plan(env.ctx(), identifier, (OpKind.COMPACT,))
    (action,) = planned.actions
    assert action.delete_inputs == (delete.path,)
    assert "1 file(s) with more than 10% of rows deleted; 1 delete file(s) apply" in action.reason
    assert action.cost.terms["delete_file_gets"] == 1


def test_candidates_follow_the_size_and_delete_rules(env: Env) -> None:
    identifier = env.create_table()
    small_a = env.append_day(identifier, DAY1, range(0, 5))
    small_b = env.append_day(identifier, DAY1, range(5, 10))
    big = env.append_day(identifier, DAY1, range(100, 400))
    lone = env.append_day(identifier, DAY2, range(500, 505))
    limit = int((small_b.size_bytes + big.size_bytes) / 2 / 0.75)
    ctx = env.ctx(target_file_size_bytes=limit, max_group_bytes=10 * limit)

    actions = compaction_actions(ctx, env.view(identifier))
    assert [sorted(action.inputs) for action in actions] == [sorted([small_a.path, small_b.path])]
    assert lone.path not in actions[0].inputs

    env.delete_positions(identifier, big, list(range(0, 100)))
    actions = compaction_actions(ctx, env.view(identifier))
    assert sorted(actions[0].inputs) == sorted([small_a.path, small_b.path, big.path])

    alone = compaction_actions(env.ctx(target_file_size_bytes=limit), env.view(identifier))
    assert [big.path] in [list(action.inputs) for action in alone]
    assert compaction_actions(ctx, env.view(identifier), ["ts_day=2026-12-02"]) == []
    assert compaction_actions(env.ctx(min_input_files=4), env.view(identifier)) != []


def test_plan_covers_every_operation_in_a_fixed_order(env: Env) -> None:
    identifier = env.create_table()
    gone = env.append_day(identifier, DAY1, range(0, 5))
    env.append_day(identifier, DAY1, range(5, 10))
    env.append_day(identifier, DAY1, range(10, 15))
    dangling = env.delete_positions(identifier, gone, [0])
    env.commit(identifier, SnapshotChange(operation="delete", remove=(gone.path,)))
    orphan = f"{env.location(identifier)}/data/orphan.parquet"
    env.store.put(orphan, b"x")
    env.clock.advance(4 * DAY_MS)
    ctx = env.ctx(older_than_ms=HOUR_MS, max_delete_fraction=1.0)

    planned = plan(ctx, identifier, (OpKind.ORPHANS, OpKind.EXPIRE, OpKind.DANGLING, OpKind.COMPACT))

    assert [action.op for action in planned.actions] == [
        OpKind.COMPACT,
        OpKind.DANGLING,
        OpKind.EXPIRE,
        OpKind.ORPHANS,
    ]
    by_op = {action.op: action for action in planned.actions}
    assert by_op[OpKind.DANGLING].inputs == (dangling.path,)
    assert by_op[OpKind.EXPIRE].inputs == tuple(str(i) for i in env.snapshot_ids(identifier)[:4])
    assert by_op[OpKind.EXPIRE].params == {"remove_refs": []}
    assert by_op[OpKind.ORPHANS].inputs == (orphan,)
    assert by_op[OpKind.ORPHANS].input_bytes == 1
    assert by_op[OpKind.ORPHANS].cost.terms["list_pages"] == 1
    assert by_op[OpKind.ORPHANS].cost.requests.free_ops == 1
    # Quality review M1: each operation hands the cost model its own counts.
    snapshots = len(env.snapshot_ids(identifier))
    manifests = len(env.view(identifier).manifests)
    assert by_op[OpKind.ORPHANS].cost.terms == {
        "list_pages": 1,
        "manifest_list_gets": snapshots,
        "manifest_gets": by_op[OpKind.ORPHANS].cost.terms["manifest_gets"],
        "proof_heads": 1,
        "deletes": 1,
    }
    assert by_op[OpKind.ORPHANS].cost.terms["manifest_gets"] >= manifests
    assert by_op[OpKind.DANGLING].cost.terms == {
        "manifest_list_gets": 1,
        "manifest_gets": manifests,
        "delete_file_gets": 0,
        "manifest_puts": 1,
        "manifest_list_puts": 1,
    }
    assert by_op[OpKind.EXPIRE].cost.terms["manifest_list_gets"] == snapshots
    assert by_op[OpKind.EXPIRE].cost.terms["deletes"] == by_op[OpKind.EXPIRE].cost.terms["proof_heads"] > 0
    assert plan(ctx, identifier, (OpKind.EXPIRE,)).actions == (by_op[OpKind.EXPIRE],)


def test_plan_of_a_healthy_table_is_empty(env: Env) -> None:
    identifier = env.create_table()
    env.append_day(identifier, DAY1, range(5))
    planned = plan(env.ctx(max_delete_fraction=1.0), identifier, tuple(OpKind))
    assert planned.actions == ()
    empty = plan(env.ctx(), env.create_table("empty"), tuple(OpKind))
    assert (empty.actions, empty.starting_snapshot_id) == ((), None)


def test_plan_reports_an_orphan_safety_abort(env: Env) -> None:
    identifier = env.create_table()
    env.append_day(identifier, DAY1, range(5))
    for number in range(6):
        env.store.put(f"{env.location(identifier)}/data/orphan-{number}", b"x")
    env.clock.advance(4 * DAY_MS)
    with pytest.raises(SafetyAbortError, match="orphan cleanup would abort"):
        plan(env.ctx(), identifier, (OpKind.ORPHANS,))


def test_plan_refuses_a_rewrite_of_a_v1_table(env: Env) -> None:
    identifier = env.create_table("v1", partitioned=False, properties={"format-version": "1"})
    with pytest.raises(RefusedError, match="format v1"):
        plan(env.ctx(), identifier, (OpKind.COMPACT,))
    assert plan(env.ctx(), identifier, (OpKind.EXPIRE,)).actions == ()
