from __future__ import annotations

import dataclasses

import pytest

from tests.engine.support import Env
from tests.support.tables import DAY1, DAY2, rows_on
from tidewater.core.errors import RefusedError, UsageError
from tidewater.core.outcome import Outcome, OutcomeKind
from tidewater.core.plan import Plan
from tidewater.core.types import FileRef, OpKind, SnapshotChange
from tidewater.core.units import DAY_MS, HOUR_MS
from tidewater.engine.apply import apply
from tidewater.engine.config import MIN_GRACE_MS, EngineConfig, weaker_limits
from tidewater.engine.context import EngineContext
from tidewater.engine.explain import explain
from tidewater.engine.planfile import check_applicable, location_changed, plan_too_old, starting_snapshot_gone
from tidewater.engine.planner import plan
from tidewater.engine.priced_cost import PricedCostPredictor
from tidewater.iceberg import compat
from tidewater.iceberg.days import day_target

ALL_OPS = tuple(OpKind)


def messy_table(env: Env) -> tuple[str, dict[str, str]]:
    """Fragmented data, one dangling delete, old snapshots and one old orphan."""
    identifier = env.create_table()
    gone = env.append_day(identifier, DAY1, range(0, 5))
    for start in (5, 10, 15):
        env.append_day(identifier, DAY1, range(start, start + 5))
    for start in (20, 25):
        env.append_day(identifier, DAY2, range(start, start + 5))
    dangling = env.delete_positions(identifier, gone, [0])
    env.commit(identifier, SnapshotChange(operation="delete", remove=(gone.path,)))
    orphan = f"{env.location(identifier)}/data/orphan.parquet"
    env.store.put(orphan, b"x")
    env.clock.advance(4 * DAY_MS)
    return identifier, {"gone": gone.path, "dangling": dangling.path, "orphan": orphan}


def planning_ctx(env: Env) -> EngineContext:
    return env.ctx(older_than_ms=HOUR_MS, max_delete_fraction=1.0)


def applying_ctx(env: Env, plan_max_age_ms: int = DAY_MS) -> EngineContext:
    """The apply invocation allows what the plans of these tests were made with."""
    return env.ctx(max_delete_fraction=1.0, plan_max_age_ms=plan_max_age_ms)


def by_op(outcomes: list[Outcome]) -> dict[OpKind, Outcome]:
    return {outcome.op: outcome for outcome in outcomes}


def test_plan_and_apply_round_trip_through_the_plan_file(env: Env) -> None:
    identifier, paths = messy_table(env)
    planned = plan(planning_ctx(env), identifier, ALL_OPS)
    restored = Plan.from_json(planned.to_json())
    assert restored == planned
    assert restored.sha256 == planned.sha256
    env.clock.advance(HOUR_MS)

    outcomes = apply(applying_ctx(env), restored, allow_delete=True)

    assert [outcome.op for outcome in outcomes] == [OpKind.COMPACT, OpKind.DANGLING, OpKind.EXPIRE, OpKind.ORPHANS]
    assert [outcome.kind for outcome in outcomes] == [OutcomeKind.COMMITTED] * 4
    results = by_op(outcomes)
    assert results[OpKind.DANGLING].files_removed == (paths["dangling"],)
    assert results[OpKind.ORPHANS].files_deleted == (paths["orphan"],)
    assert paths["gone"] in results[OpKind.EXPIRE].files_deleted
    view = env.view(identifier)
    assert len(view.data_files) == 2
    assert view.delete_files == ()
    stored = env.stored(identifier)
    assert paths["orphan"] not in stored
    assert paths["gone"] not in stored
    for snapshot_id in (*results[OpKind.COMPACT].snapshot_ids, *results[OpKind.DANGLING].snapshot_ids):
        snapshot = env.state(identifier).metadata.snapshot_by_id(snapshot_id)
        assert snapshot is not None
        summary = compat.summary_properties(snapshot)
        assert summary["tidewater.plan-sha256"] == planned.sha256
        assert summary["tidewater.run-id"]
    env.check_readers(identifier, range(5, 30))


def test_apply_runs_with_the_plans_work_settings_and_the_callers_allow_delete(env: Env) -> None:
    identifier, paths = messy_table(env)
    planned = plan(planning_ctx(env), identifier, (OpKind.ORPHANS,))
    assert planned.config["allow_delete"] is False

    (refused,) = apply(applying_ctx(env), planned, allow_delete=False)
    assert refused.kind is OutcomeKind.REFUSED
    assert paths["orphan"] in env.stored(identifier)

    (done,) = apply(applying_ctx(env), planned, allow_delete=True)
    assert done.kind is OutcomeKind.COMMITTED
    assert done.files_deleted == (paths["orphan"],)


def test_an_empty_plan_applies_to_nothing(env: Env) -> None:
    identifier = env.create_table()
    env.append_day(identifier, DAY1, range(5))
    planned = plan(env.ctx(), identifier, (OpKind.COMPACT, OpKind.EXPIRE))
    assert apply(applying_ctx(env), planned, allow_delete=True) == []


# --- stale plans -------------------------------------------------------------------------


def test_a_plan_whose_starting_snapshot_was_expired_is_refused(env: Env) -> None:
    identifier, _paths = messy_table(env)
    planned = plan(planning_ctx(env), identifier, (OpKind.COMPACT,))
    env.append_day(identifier, DAY1, [900])
    env.run(identifier, OpKind.EXPIRE, older_than_ms=0)
    assert env.state(identifier).metadata.snapshot_by_id(planned.starting_snapshot_id or 0) is None
    head = env.head(identifier)

    with pytest.raises(RefusedError, match="starting snapshot"):
        apply(applying_ctx(env), planned, allow_delete=True)
    assert env.head(identifier) == head
    assert starting_snapshot_gone(planned, env.state(identifier))


def test_a_plan_older_than_the_limit_is_refused(env: Env) -> None:
    identifier, _paths = messy_table(env)
    planned = plan(planning_ctx(env), identifier, ALL_OPS)
    env.clock.advance(DAY_MS + 1)
    with pytest.raises(RefusedError, match="Plan again"):
        apply(applying_ctx(env), planned, allow_delete=True)
    assert len(apply(applying_ctx(env, plan_max_age_ms=2 * DAY_MS), planned, allow_delete=False)) == 4
    assert plan_too_old(planned, planned.created_at_ms + 11, 10)
    assert not plan_too_old(planned, planned.created_at_ms + 10, 10)


def test_a_plan_for_another_location_is_refused(env: Env) -> None:
    identifier, _paths = messy_table(env)
    planned = plan(planning_ctx(env), identifier, ALL_OPS)
    moved = dataclasses.replace(planned, table_location=planned.table_location + "-old")
    state = env.state(identifier)
    with pytest.raises(RefusedError, match="the table is now at"):
        apply(applying_ctx(env), moved, allow_delete=True)
    assert location_changed(dataclasses.replace(planned, table_location="relative/path"), state)
    assert not location_changed(planned, state)
    check_applicable(planned, state, now_ms=env.clock.now_ms(), max_age_ms=DAY_MS)


def test_a_plan_with_an_invalid_config_is_a_usage_error(env: Env) -> None:
    identifier, _paths = messy_table(env)
    planned = plan(planning_ctx(env), identifier, (OpKind.COMPACT,))
    broken = dataclasses.replace(planned, config={**planned.config, "no_such_knob": 1})
    with pytest.raises(UsageError, match="unknown engine option"):
        apply(applying_ctx(env), broken, allow_delete=False)


# --- the plan never authorizes by itself -------------------------------------------------


def with_inputs(planned: Plan, op: OpKind, inputs: tuple[str, ...]) -> Plan:
    actions = tuple(
        dataclasses.replace(action, inputs=inputs) if action.op is op else action for action in planned.actions
    )
    return dataclasses.replace(planned, actions=actions)


def test_apply_does_not_delete_a_planned_orphan_that_was_committed_since(env: Env) -> None:
    identifier = env.create_table()
    env.append_day(identifier, DAY1, range(5))
    pending: FileRef = env.data_file(identifier, rows_on(DAY1, [70, 71]), day_target(DAY1))
    env.clock.advance(4 * DAY_MS)
    planned = plan(planning_ctx(env), identifier, (OpKind.ORPHANS,))
    assert planned.actions[0].inputs == (pending.path,)
    env.commit(identifier, SnapshotChange(operation="append", add=(pending,)))

    (outcome,) = apply(applying_ctx(env), planned, allow_delete=True)

    assert outcome.kind is OutcomeKind.NOTHING_TO_DO
    assert outcome.files_deleted == ()
    assert pending.path in env.stored(identifier)
    env.check_readers(identifier, [0, 1, 2, 3, 4, 70, 71])


def test_apply_ignores_planned_paths_that_are_not_orphans_now(env: Env) -> None:
    identifier, paths = messy_table(env)
    live = env.view(identifier).data_files[0].path
    young = f"{env.location(identifier)}/data/young.parquet"
    env.store.put(young, b"y")
    planned = plan(planning_ctx(env), identifier, (OpKind.ORPHANS,))
    tampered = with_inputs(planned, OpKind.ORPHANS, (paths["orphan"], live, young, "s3://other/bucket/file"))

    (outcome,) = apply(applying_ctx(env), tampered, allow_delete=True)

    assert outcome.files_deleted == (paths["orphan"],)
    assert {live, young} <= env.stored(identifier)


def test_apply_expires_only_planned_snapshots_that_can_still_expire(env: Env) -> None:
    identifier, _paths = messy_table(env)
    ids = env.snapshot_ids(identifier)
    planned = plan(planning_ctx(env), identifier, (OpKind.EXPIRE,))
    assert planned.actions[0].inputs == tuple(str(i) for i in ids[:-1])
    env.tag(identifier, ids[0], "keep")
    narrowed = with_inputs(planned, OpKind.EXPIRE, (str(ids[0]), str(ids[1]), str(ids[-1]), "12345"))

    (outcome,) = apply(applying_ctx(env), narrowed, allow_delete=True)

    assert outcome.kind is OutcomeKind.COMMITTED
    assert env.snapshot_ids(identifier) == [ids[0], *ids[2:]]


def test_apply_drops_only_planned_delete_files_that_are_dangling_now(env: Env) -> None:
    identifier, paths = messy_table(env)
    live_file = env.view(identifier).data_files[0]
    live_delete = env.delete_positions(identifier, live_file, [0])
    planned = plan(planning_ctx(env), identifier, (OpKind.DANGLING,))
    tampered = with_inputs(planned, OpKind.DANGLING, (paths["dangling"], live_delete.path))

    (outcome,) = apply(applying_ctx(env), tampered, allow_delete=False)

    assert outcome.files_removed == (paths["dangling"],)
    assert [delete.path for delete in env.view(identifier).delete_files] == [live_delete.path]
    nothing = with_inputs(planned, OpKind.DANGLING, (live_delete.path,))
    assert apply(applying_ctx(env), nothing, allow_delete=False)[0].kind is OutcomeKind.NOTHING_TO_DO


def test_apply_reads_the_groups_as_of_the_starting_snapshot(env: Env) -> None:
    identifier, _paths = messy_table(env)
    planned = plan(planning_ctx(env), identifier, (OpKind.COMPACT,))
    env.append_day(identifier, DAY1, [900, 901])
    env.delete_keys(identifier, [6], day_target(DAY1))

    (outcome,) = apply(applying_ctx(env), planned, allow_delete=False)

    assert outcome.kind is OutcomeKind.COMMITTED
    assert len(outcome.groups) == 2
    expected = sorted((set(range(5, 30)) | {900, 901}) - {6})
    env.check_readers(identifier, expected, equality_deletes=True)


def test_apply_loses_a_group_whose_file_got_a_position_delete(env: Env) -> None:
    identifier, _paths = messy_table(env)
    planned = plan(planning_ctx(env), identifier, (OpKind.COMPACT,))
    victim = next(file for file in env.view(identifier).data_files if file.partition_path == "ts_day=2026-12-02")
    env.delete_positions(identifier, victim, [0])

    (outcome,) = apply(applying_ctx(env), planned, allow_delete=False)

    assert [group.kind for group in outcome.groups] == [OutcomeKind.COMMITTED, OutcomeKind.VALIDATION]
    env.check_readers(identifier, sorted(set(range(5, 30)) - {20}))


def test_a_planned_input_that_is_not_live_at_the_start_fails_its_group(env: Env) -> None:
    identifier, paths = messy_table(env)
    planned = plan(planning_ctx(env), identifier, (OpKind.COMPACT,))
    tampered = with_inputs(planned, OpKind.COMPACT, (paths["gone"],))
    (outcome,) = apply(applying_ctx(env), tampered, allow_delete=False)
    assert outcome.kind is OutcomeKind.VALIDATION
    assert "not live in the starting snapshot" in outcome.reason
    env.check_readers(identifier, range(5, 30))


# --- explain -----------------------------------------------------------------------------


def test_explain_shows_every_decision_with_cost_terms_and_payback(env: Env) -> None:
    identifier, _paths = messy_table(env)
    planned = plan(planning_ctx(env), identifier, ALL_OPS)
    lines = explain(planned)
    text = "\n".join(lines)
    assert lines[0] == f"plan {planned.sha256} for {identifier} at {planned.table_location}"
    assert f"starting snapshot: {planned.starting_snapshot_id}" in lines[1]
    assert "5 action(s)" in lines[1]
    assert "compact-0001: compact in partition ts_day=2026-12-01" in text
    assert "    why: 3 file(s) under 96 MiB; 0 delete file(s) apply" in text
    assert "    term data_file_gets: 3" in text
    assert "    payback: not computed; it is a ratio of dollars and no price table was given" in text
    assert "    payback: none; a scan needs no fewer requests afterwards" in text
    with_prices = dataclasses.replace(planning_ctx(env), cost=PricedCostPredictor())
    priced_text = "\n".join(explain(plan(with_prices, identifier, ALL_OPS)))
    assert "    payback: after " in priced_text
    assert "    cost r2: " in priced_text
    assert "not computed" not in priced_text
    assert "orphans: orphans" in text
    assert "    requests: class A 1, class B" in text

    priced = dataclasses.replace(
        planned.actions[0], cost=dataclasses.replace(planned.actions[0].cost, dollars={"r2": 0.0000125})
    )
    assert "    cost r2: 0.000013 USD" in explain(dataclasses.replace(planned, actions=(priced,)))
    empty = explain(plan(env.ctx(), env.create_table("empty"), ALL_OPS))
    assert empty[1].startswith("starting snapshot: none (empty table)")
    assert empty[-1] == "nothing to do"


# --- safety limits belong to the apply invocation (security review M4) ---------------------


def test_a_plan_cannot_weaken_the_delete_fraction(env: Env) -> None:
    """The plan was made (or edited) with the 20 percent check switched off. Applied by a run
    with the default limit, it is refused; accepted explicitly, the run's limit still holds."""
    identifier, paths = messy_table(env)
    planned = plan(planning_ctx(env), identifier, (OpKind.ORPHANS,))
    assert planned.config["max_delete_fraction"] == 1.0

    with pytest.raises(
        RefusedError, match=r"weaker safety limits than this run: max_delete_fraction 1\.0 is over 0\.2"
    ):
        apply(env.ctx(), planned, allow_delete=True)
    assert paths["orphan"] in env.stored(identifier)

    (outcome,) = apply(env.ctx(max_delete_fraction=0.01), planned, allow_delete=True, accept_weaker_plan_limits=True)
    assert outcome.kind is OutcomeKind.SAFETY_ABORT
    assert "more than the limit of 1%" in outcome.reason
    assert paths["orphan"] in env.stored(identifier)

    (done,) = apply(env.ctx(max_delete_fraction=1.0), planned, allow_delete=True)
    assert done.files_deleted == (paths["orphan"],)


def test_a_plan_cannot_shorten_the_grace_window(env: Env) -> None:
    identifier, paths = messy_table(env)
    young = f"{env.location(identifier)}/data/young.parquet"
    env.store.put(young, b"x")
    env.clock.advance(HOUR_MS)
    planned = plan(planning_ctx(env), identifier, (OpKind.ORPHANS,))
    edited_config = {**planned.config, "grace_ms": 0, "unsafe_short_grace": True, "min_grace_ms": 0}
    edited = with_inputs(dataclasses.replace(planned, config=edited_config), OpKind.ORPHANS, (paths["orphan"], young))

    with pytest.raises(RefusedError, match=r"grace_ms 0 is under 259200000; .*unsafe_short_grace is set"):
        apply(applying_ctx(env), edited, allow_delete=True)

    (outcome,) = apply(applying_ctx(env), edited, allow_delete=True, accept_weaker_plan_limits=True)
    assert outcome.files_deleted == (paths["orphan"],)
    assert young in env.stored(identifier)


def test_weaker_limits_are_named_one_by_one() -> None:
    own = EngineConfig()
    assert weaker_limits(own.to_dict(), own) == []
    assert weaker_limits({}, own) == []
    assert weaker_limits({"grace_ms": 10 * DAY_MS, "max_delete_fraction": 0.1}, own) == []
    assert weaker_limits({"grace_ms": DAY_MS}, own) == [f"grace_ms {DAY_MS} is under {3 * DAY_MS}"]
    assert weaker_limits({"max_delete_fraction": 0.5}, own) == ["max_delete_fraction 0.5 is over 0.2"]
    assert weaker_limits({"unsafe_short_grace": True}, own) == ["unsafe_short_grace is set"]
    assert weaker_limits({"unsafe_short_grace": True}, EngineConfig(unsafe_short_grace=True)) == []
    assert len(weaker_limits({"grace_ms": "0", "max_delete_fraction": True, "unsafe_short_grace": 1}, own)) == 3


def test_the_config_for_a_plan_takes_work_from_the_plan_and_limits_from_the_caller() -> None:
    recorded = EngineConfig(
        target_file_size_bytes=5, retain_last=7, grace_ms=10 * DAY_MS, max_delete_fraction=1.0, allow_delete=True
    ).to_dict()
    own = EngineConfig(max_delete_fraction=0.3, plan_max_age_ms=5)
    config = own.for_plan({**recorded, "min_grace_ms": 0}, allow_delete=False)
    assert (config.target_file_size_bytes, config.retain_last) == (5, 7)
    assert (config.grace_ms, config.max_delete_fraction, config.unsafe_short_grace) == (3 * DAY_MS, 0.3, False)
    assert config.allow_delete is False
    assert MIN_GRACE_MS == DAY_MS
    assert "min_grace_ms" not in EngineConfig().to_dict()
