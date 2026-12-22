"""A ref that is really lost is reported, whatever becomes of the run that lost it.

Only one loss is excused (ADR 0038): the ref was created after the last load before the
commit, the run says it went wrong or dies, and every file of the snapshot is still stored.
Each engine here misses one of the three.
"""

from __future__ import annotations

import pytest

from tests.harness.conftest import WorldMaker
from tests.harness.engines import FullRewriteEngine, Phases, correct_engine
from tests.harness.test_claims import EXPIRE, appended, fired
from tidewater.core.outcome import Outcome
from tidewater.core.protocols import MaintenanceRequest
from tidewater.core.types import OpKind
from tidewater.harness import ops
from tidewater.harness.faults import FaultKind, SimulatedCrash
from tidewater.harness.reference import reference_engine
from tidewater.harness.world import EngineFactory, World


class DiesAfterItsDeletes(FullRewriteEngine):
    """Deletes the files of the snapshots it expired and dies before it reports."""

    def _expire(self, request: MaintenanceRequest) -> Phases:
        outcome: Outcome = yield from super()._expire(request)
        raise SimulatedCrash(f"after {len(outcome.files_deleted)} delete(s)")


def lost_unseen(world: World, *, stepped: bool = False) -> World:
    """A tag on an old snapshot is created inside the commit of the expiry."""
    appended(world, 4)
    world.apply(ops.arm(FaultKind.CONFLICT, action=ops.tag("late", back=3)))
    world.apply(ops.start(9, OpKind.EXPIRE, options=EXPIRE))
    if stepped:
        while "late" not in world.steps[-1]["reason"]:
            world.apply(ops.step(9))
        assert "late" not in world.state().metadata.refs
        assert world.violations == []
    world.apply(ops.finish(9))
    return world


@pytest.mark.parametrize("fault", [None, FaultKind.CRASH_AFTER_COMMIT, FaultKind.AMBIGUOUS_THEN_OUTAGE])
def test_a_ref_the_last_load_showed_is_reported_at_once(make_world: WorldMaker, fault: FaultKind | None) -> None:
    """The tag is there when the engine loads the table for its commit; no way to end excuses
    its loss, although no file is deleted after a crash or an unknown answer."""
    world = appended(make_world((correct_engine, reference_engine)), 4)
    if fault is not None:
        world.apply(ops.arm(fault))
    world.apply(ops.start(9, OpKind.EXPIRE, options=EXPIRE))
    world.apply(ops.step(9))
    world.apply(ops.tag("held", back=3))
    world.apply(ops.step(9))
    lost_at = len(world.steps)
    world.apply(ops.step(9))
    assert "I2" in fired(world)
    assert {violation.step for violation in world.violations} == {lost_at}


@pytest.mark.parametrize("stepped", [False, True])
@pytest.mark.parametrize("engine", [correct_engine, DiesAfterItsDeletes])
def test_an_unseen_ref_is_reported_when_success_is_claimed_or_files_are_gone(
    make_world: WorldMaker, engine: EngineFactory, stepped: bool
) -> None:
    world = lost_unseen(make_world((engine, reference_engine)), stepped=stepped)
    assert fired(world) == ["I2"]
    assert "'late'" in world.violations[0].summary


def test_a_ref_another_maintainer_drops_is_not_excused_by_a_crash(make_world: WorldMaker) -> None:
    """The first expiry dies after its commit. The tag it could not see was made and lost later."""
    world = appended(make_world((reference_engine, correct_engine)), 4)
    world.apply(ops.start(1, OpKind.EXPIRE, options={**EXPIRE, "retain_last": 3}))
    world.apply(ops.step(1))
    world.apply(ops.step(1))
    world.apply(ops.start(2, OpKind.EXPIRE, engine=1, options=EXPIRE))
    world.apply(ops.step(2))
    world.apply(ops.tag("held", back=1))
    world.apply(ops.finish(2))
    assert "I2" in fired(world)
