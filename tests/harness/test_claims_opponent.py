"""I8 and I9 against correct engines at the edges of what they may do, and against mistakes
made in another way than the mutant patches make them.

A rule that reports a correct engine is worse than one that misses, so the first two classes
hold only schedules in which nothing may fire.
"""

from __future__ import annotations

from typing import Any

import pytest

from tests.harness.claim_engines import Judgement, Naming, proving
from tests.harness.conftest import Runner, WorldMaker
from tests.harness.engines import correct_engine
from tests.harness.test_claims import CLEAN, EXPIRE, appended, expire, fired, slow_commit
from tidewater.core.types import OpKind
from tidewater.core.units import DAY_MS, HOUR_MS, MINUTE_MS
from tidewater.harness import ops
from tidewater.harness.directed import directed_script
from tidewater.harness.faults import FaultKind
from tidewater.harness.ops import Op
from tidewater.harness.reference import reference_engine
from tidewater.harness.world import EngineFactory, World, WorldConfig

SKEW_MS = WorldConfig().max_skew_ms
both_designs = pytest.mark.parametrize(
    "engine", [pytest.param(reference_engine, id="reference"), pytest.param(proving(), id="proving")]
)


def finish(world: World, run: int = 9) -> dict[str, Any]:
    return dict(world.apply(ops.finish(run)).step)


@both_designs
class TestCorrectCleanupsAreClean:
    @pytest.mark.parametrize(
        "action",
        [
            ops.append(60, 3),
            ops.delete([1, 2]),
            ops.upsert([3]),
            ops.rollback(1),
            ops.branch("late", back=1),
            ops.drop_ref("early"),
            ops.move_ref("early", back=1),
        ],
        ids=lambda action: action.kind,
    )
    def test_whatever_another_client_does_during_the_listing(
        self, make_world: WorldMaker, engine: EngineFactory, action: Op
    ) -> None:
        world = appended(make_world((engine, engine)))
        world.apply(ops.tag("early", back=2))
        world.apply(ops.plant("old"))
        world.apply(ops.advance(4 * DAY_MS))
        world.apply(ops.during_listing(action))
        world.apply(ops.start(9, OpKind.ORPHANS, options=CLEAN))
        step = finish(world)
        assert (step["outcome"], step["deleted_objects"]) == ("committed", 1)
        assert f"during the listing, another client did {action.kind}" in step["reason"]
        assert world.violations == []

    def test_a_reference_lost_to_another_maintainer_after_the_listing(
        self, make_world: WorldMaker, engine: EngineFactory
    ) -> None:
        """What an expiry leaves behind was in use when the listing ended and is not when the
        cleanup judges it. The cleanup is entitled to name it and to delete it."""
        world = appended(make_world((engine, reference_engine)))
        world.apply(ops.advance(4 * DAY_MS))
        world.apply(ops.start(9, OpKind.ORPHANS, options=CLEAN))
        world.apply(ops.step(9))
        world.apply(ops.start(5, OpKind.EXPIRE, engine=1, options={**EXPIRE, "allow_delete": False}))
        assert finish(world, 5)["outcome"] == "committed"
        step = finish(world)
        assert (step["outcome"], step["deleted_objects"]) == ("committed", 2)
        assert world.violations == []

    def test_an_empty_table(self, make_world: WorldMaker, engine: EngineFactory) -> None:
        world = make_world((engine, engine))
        world.apply(ops.start(9, OpKind.ORPHANS, options=CLEAN))
        assert finish(world)["outcome"] == "nothing-to-do"
        assert expire(world)["outcome"] == "nothing-to-do"
        assert world.violations == []


@both_designs
class TestCorrectExpiriesAreClean:
    @pytest.mark.parametrize(
        ("skew_ms", "past_the_age_ms"), [(-SKEW_MS, SKEW_MS), (-SKEW_MS, SKEW_MS + 1), (0, 0), (0, 1), (SKEW_MS, 1)]
    )
    def test_an_age_at_the_limits_of_the_skew(
        self, make_world: WorldMaker, engine: EngineFactory, skew_ms: int, past_the_age_ms: int
    ) -> None:
        world = appended(make_world((engine, engine)))
        world.apply(ops.arm(FaultKind.CLOCK_SKEW, skew_ms=skew_ms))
        step = expire(world, older_than_age_ms=HOUR_MS - past_the_age_ms)
        assert step["outcome"] == ("committed" if past_the_age_ms + skew_ms > 0 else "nothing-to-do")
        assert world.violations == []

    def test_a_snapshot_that_becomes_due_while_the_expiry_runs(
        self, make_world: WorldMaker, engine: EngineFactory
    ) -> None:
        world = appended(make_world((engine, engine)))
        world.apply(ops.start(9, OpKind.EXPIRE, options={**EXPIRE, "older_than_age_ms": HOUR_MS + MINUTE_MS}))
        world.apply(ops.step(9))
        world.apply(ops.advance(HOUR_MS))
        # The reference engine has read its clock by now; the other one reads it at its commit.
        assert finish(world)["outcome"] == ("nothing-to-do" if engine is reference_engine else "committed")
        assert world.violations == []

    @pytest.mark.parametrize("missing", ["older_than_age_ms", "retain_last"])
    def test_a_request_that_leaves_a_limit_to_the_engine(
        self, make_world: WorldMaker, engine: EngineFactory, missing: str
    ) -> None:
        world = appended(make_world((engine, engine)))
        options = {key: value for key, value in EXPIRE.items() if key != missing}
        world.apply(ops.start(9, OpKind.EXPIRE, options=options))
        finish(world)
        assert world.violations == []

    @pytest.mark.parametrize("deletes", [(), (1, 2)], ids=["append", "delete"])
    def test_a_retry_after_a_conflict(
        self, make_world: WorldMaker, engine: EngineFactory, deletes: tuple[int, ...]
    ) -> None:
        world = appended(make_world((engine, engine)))
        world.apply(ops.arm(FaultKind.CONFLICT, first_key=50, rows=2, delete_keys=deletes))
        step = expire(world)
        assert step["outcome"] == "committed"
        assert "conflict injected" in step["reason"]
        assert world.violations == []

    def test_two_expiries_of_the_same_snapshots(self, make_world: WorldMaker, engine: EngineFactory) -> None:
        world = appended(make_world((engine, engine)))
        for run in (1, 2):
            world.apply(ops.start(run, OpKind.EXPIRE, engine=run - 1, options=EXPIRE))
            world.apply(ops.step(run))
        assert finish(world, 1)["outcome"] == "committed"
        assert finish(world, 2)["outcome"] in {"nothing-to-do", "committed", "conflict"}
        assert world.violations == []


@pytest.mark.parametrize(
    ("fault", "outcome"),
    [
        (FaultKind.AMBIGUOUS_COMMIT, "committed"),
        (FaultKind.AMBIGUOUS_THEN_OUTAGE, "failed"),
        (FaultKind.COMMIT_ERROR, "failed"),
        (FaultKind.CRASH_AFTER_COMMIT, "crashed"),
    ],
)
def test_an_expiry_that_ends_badly_owes_nothing(make_world: WorldMaker, fault: FaultKind, outcome: str) -> None:
    world = appended(make_world((reference_engine, reference_engine)))
    world.apply(ops.arm(fault))
    assert expire(world)["outcome"] == outcome
    assert world.violations == []


class TestOtherWaysToMakeTheMistakes:
    """The last check of these engines holds, so no file is lost: only the names tell."""

    def test_a_cleanup_that_loaded_the_table_before_it_was_stepped(self, make_world: WorldMaker) -> None:
        world = make_world((proving(Judgement.LOADED_AT_START), correct_engine))
        step = slow_commit(world, 0)
        assert (step["outcome"], step["deleted_objects"]) == ("safety-abort", 0)
        assert fired(world) == ["I8"]

    @pytest.mark.parametrize(
        ("mistaken", "expected"), [(Judgement.DATA_LISTED_LAST, ["I8"]), (Judgement.LOADED_BETWEEN_LISTINGS, [])]
    )
    def test_a_file_is_judged_from_the_end_of_the_listing_that_returned_it(
        self, make_world: WorldMaker, mistaken: Judgement, expected: list[str]
    ) -> None:
        """Data files are committed during the second listing, after the load that judges them.
        That load is too old for files the second listing returned. For files of the first it
        was new enough: the commit came after the check, and the last check caught it."""
        world = appended(make_world((proving(mistaken), correct_engine)))
        world.apply(ops.stage(1, 100, 3))
        world.apply(ops.advance(4 * DAY_MS, force=True))
        world.apply(ops.start(9, OpKind.ORPHANS, options=CLEAN))
        world.apply(ops.step(9))
        world.apply(ops.during_listing(ops.commit_staged(1)))
        assert finish(world)["outcome"] == "safety-abort"
        assert fired(world) == expected

    def test_an_expiry_that_forgets_carried_manifests(self, make_world: WorldMaker) -> None:
        world = appended(make_world((proving(Judgement.OWN_MANIFESTS_ONLY), correct_engine)))
        step = expire(world)
        assert (step["outcome"], step["deleted_objects"]) == ("safety-abort", 0)
        assert fired(world) == ["I8"]

    def test_an_expiry_that_forgets_what_a_tag_holds(self, make_world: WorldMaker) -> None:
        world = appended(make_world((proving(Judgement.HEAD_ONLY), correct_engine)))
        world.apply(ops.tag("held"))
        world.apply(ops.start(3, OpKind.COMPACT, engine=1))
        assert finish(world, 3)["outcome"] == "committed"
        world.apply(ops.advance(HOUR_MS))
        step = expire(world)
        assert (step["outcome"], step["deleted_objects"]) == ("safety-abort", 0)
        assert fired(world) == ["I8"]

    @pytest.mark.parametrize("mistaken", [Judgement.LOADED_AT_START, Judgement.OWN_MANIFESTS_ONLY])
    def test_an_outcome_that_names_no_file_is_not_judged(self, make_world: WorldMaker, mistaken: Judgement) -> None:
        """The blind spot docs/HARNESS.md states: the abort shows, and is no violation."""
        world = make_world((proving(mistaken, Naming.NOTHING), correct_engine))
        step = slow_commit(world, 0) if mistaken is Judgement.LOADED_AT_START else expire(appended(world))
        assert step["outcome"] == "safety-abort"
        assert world.violations == []


def test_a_search_is_the_same_in_every_directory(run: Runner) -> None:
    """Seed 26 lets another client commit during a listing."""
    engines = (reference_engine, reference_engine)
    config = WorldConfig(seed=26, record_frames=True)
    first, second = (run(directed_script(26, 60), engines, config) for _ in range(2))
    assert any(op.kind == ops.OP_DURING_LISTING for op in first.ops)
    assert [op.to_json() for op in first.ops] == [op.to_json() for op in second.ops]
    assert (first.steps, first.frames, first.violations) == (second.steps, second.frames, ())
