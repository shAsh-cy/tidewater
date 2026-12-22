"""What a run names for removal, and what an expiry leaves: the rules of I8 and I9 that need
no damage in storage to see a planning mistake.

Each mistake is made by replacing one function of the reference engine; the deletion proof
stays in place unless a test says otherwise.
"""

from __future__ import annotations

from collections.abc import Mapping
from typing import Any

import pytest

from tests.harness.conftest import WorldMaker
from tidewater.core.errors import UsageError
from tidewater.core.types import OpKind
from tidewater.core.units import DAY_MS, HOUR_MS
from tidewater.engine import expiry, orphans, proof
from tidewater.engine.config import EngineConfig
from tidewater.harness import ops
from tidewater.harness.reference import reference_engine
from tidewater.harness.world import World

REFERENCE = (reference_engine, reference_engine)
CLEAN: Mapping[str, Any] = {"max_delete_fraction": 1.0, "allow_delete": True, "grace_ms": 3 * DAY_MS}
EXPIRE: Mapping[str, Any] = {"older_than_age_ms": 0, "retain_last": 1, "allow_delete": True}


def fired(world: World) -> list[str]:
    return [violation.invariant for violation in world.violations]


def appended(world: World, count: int = 3) -> World:
    """``count`` appends to one day: each snapshot carries the manifests before it forward."""
    for index in range(count):
        world.apply(ops.append(1 + 4 * index, 4, days=[0]))
    world.apply(ops.advance(HOUR_MS))
    return world


def slow_commit(world: World, phases_before: int) -> dict[str, Any]:
    """A cleanup during which files older than the grace window are committed: during its
    listing (0), after its listing (1) or after its reachability check (2)."""
    appended(world)
    world.apply(ops.stage(1, 100, 3))
    world.apply(ops.advance(4 * DAY_MS, force=True))
    if phases_before == 0:
        world.apply(ops.during_listing(ops.commit_staged(1)))
    world.apply(ops.start(1, OpKind.ORPHANS, options=CLEAN))
    for _ in range(phases_before):
        world.apply(ops.step(1))
    if phases_before:
        world.apply(ops.commit_staged(1))
    return dict(world.apply(ops.finish(1)).step)


def expire(world: World, **options: Any) -> dict[str, Any]:
    world.apply(ops.start(9, OpKind.EXPIRE, options={**EXPIRE, **options}))
    return dict(world.apply(ops.finish(9)).step)


class TestNamedForRemoval:
    @pytest.mark.parametrize(
        ("phases_before", "outcome"), [(0, "nothing-to-do"), (1, "nothing-to-do"), (2, "safety-abort")]
    )
    def test_a_slow_commit_during_a_correct_cleanup_is_clean(
        self, make_world: WorldMaker, phases_before: int, outcome: str
    ) -> None:
        """After the check the cleanup names the files rightly and the proof refuses them."""
        world = make_world(REFERENCE)
        assert slow_commit(world, phases_before)["outcome"] == outcome
        assert world.staged_ids() == []
        assert set(range(100, 103)) <= set(world.model.live_keys())
        assert world.violations == []

    def test_a_cleanup_judging_by_metadata_from_before_its_listing_fires(
        self, make_world: WorldMaker, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        monkeypatch.setattr(orphans, "metadata_for_reachability", lambda _ctx, _identifier, before: before)
        world = make_world(REFERENCE)
        step = slow_commit(world, 0)
        assert (step["outcome"], step["deleted_objects"]) == ("safety-abort", 0)
        assert fired(world) == ["I8"]
        assert "named" in world.violations[0].summary
        assert world.violations[0].paths

    def test_an_expiry_naming_files_of_a_shared_manifest_fires(
        self, make_world: WorldMaker, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        monkeypatch.setattr(expiry, "newly_unreachable", lambda expired, _still: expired)
        world = appended(make_world(REFERENCE))
        assert expire(world)["deleted_objects"] == 0
        assert fired(world) == ["I8"]

    def test_a_correct_expiry_over_shared_manifests_is_clean(self, make_world: WorldMaker) -> None:
        world = appended(make_world(REFERENCE))
        step = expire(world)
        assert step["outcome"] == "committed"
        assert step["deleted_objects"] > 0
        assert world.violations == []

    def test_only_the_proof_saves_a_commit_after_the_check(
        self, make_world: WorldMaker, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        monkeypatch.setattr(proof, "still_unreachable", lambda _normalized, _reach: True)
        world = make_world(REFERENCE)
        assert slow_commit(world, 2)["deleted_objects"] > 0
        assert "I3" in fired(world)

    def test_only_what_another_client_can_do_may_happen_during_a_listing(self) -> None:
        with pytest.raises(UsageError):
            ops.during_listing(ops.read())


class TestExpiryLeavesNothingBehind:
    def test_an_expiry_that_removes_nothing_it_was_asked_to_fires(
        self, make_world: WorldMaker, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        monkeypatch.setattr(EngineConfig, "snapshot_age_ms", lambda _config, now_ms: now_ms)
        world = appended(make_world(REFERENCE))
        assert expire(world)["outcome"] == "nothing-to-do"
        assert fired(world) == ["I9"]

    @pytest.mark.parametrize("options", [{"older_than_age_ms": DAY_MS}, {"retain_last": 3}])
    def test_young_or_retained_snapshots_are_not_leaks(self, make_world: WorldMaker, options: dict[str, int]) -> None:
        world = appended(make_world(REFERENCE))
        assert expire(world, **options)["outcome"] == "nothing-to-do"
        assert world.violations == []

    def test_snapshots_in_the_history_of_another_ref_are_not_leaks(self, make_world: WorldMaker) -> None:
        world = appended(make_world(REFERENCE))
        world.apply(ops.branch("kept", back=1))
        expire(world)
        assert world.violations == []

    def test_a_rollback_and_an_append_during_the_expiry_are_not_leaks(self, make_world: WorldMaker) -> None:
        world = appended(make_world(REFERENCE), 4)
        world.apply(ops.start(9, OpKind.EXPIRE, options=EXPIRE))
        world.apply(ops.step(9))
        world.apply(ops.rollback(1))
        world.apply(ops.append(50, 2, days=[0]))
        assert world.apply(ops.finish(9)).step["outcome"] == "committed"
        assert world.violations == []
