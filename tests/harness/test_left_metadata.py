"""A manifest the committer could not delete, seen from a whole run of the model tier.

The six-hour soak logged "could not delete unreferenced metadata file" 38 times. The unit
tests in tests/engine/test_unreferenced_metadata_left_behind.py show what the line means for
the committer alone. This is the same case as a schedule of the harness: no invariant is
violated while the file is there, a read finds nothing wrong, and the orphan cleanup that
runs after the grace window removes it.
"""

from __future__ import annotations

import logging

import pytest

from tests.harness.conftest import WorldMaker
from tidewater.core.protocols import StoreOp
from tidewater.core.types import OpKind
from tidewater.core.units import DAY_MS
from tidewater.harness import ops
from tidewater.harness.faults import FaultKind
from tidewater.harness.ops import Op
from tidewater.harness.reference import reference_engine
from tidewater.harness.world import World, WorldConfig

WARNING = "could not delete unreferenced metadata file "
COMPACTION = 1
CLEANUP = 2
REJECTED: tuple[Op, ...] = (ops.arm(FaultKind.CONFLICT, first_key=900, rows=1),)
"""Another writer appends between the load and the commit: the attempt is rejected for good."""
BUILD_FAILED: tuple[Op, ...] = (ops.arm(FaultKind.STORE_TRANSIENT, store_op=StoreOp.PUT, path_part="/snap-"),)
"""The store fails the write of the manifest list: nothing is sent to the catalog."""


def left_behind(caplog: pytest.LogCaptureFixture) -> set[str]:
    lines = [record.getMessage() for record in caplog.records if WARNING in record.getMessage()]
    return {line.split(WARNING, 1)[1].rpartition(": ")[0] for line in lines}


def apply_clean(world: World, script: tuple[Op, ...]) -> list[dict[str, object]]:
    steps = []
    for op in script:
        done = world.apply(op)
        assert not done.violations, (op, done.violations)
        steps.append(dict(done.step))
    return steps


@pytest.mark.parametrize("site", [REJECTED, BUILD_FAILED], ids=["rejected-attempt", "store-failure-while-building"])
@pytest.mark.parametrize("kind", [FaultKind.STORE_TRANSIENT, FaultKind.STORE_PERMANENT])
def test_a_left_manifest_violates_nothing_and_goes_with_the_next_cleanup(
    make_world: WorldMaker, caplog: pytest.LogCaptureFixture, site: tuple[Op, ...], kind: FaultKind
) -> None:
    world = make_world([reference_engine, reference_engine], WorldConfig(seed=7))
    cannot_delete = ops.arm(kind, store_op=StoreOp.DELETE, path_part="/metadata/", count=2)
    script = (
        ops.append(1, 6, days=[0]),
        ops.append(7, 6, days=[0]),
        *site,
        cannot_delete,
        ops.start(COMPACTION, OpKind.COMPACT, engine=0, options={"min_input_files": 2}),
        ops.finish(COMPACTION),
    )
    with caplog.at_level(logging.WARNING, logger="tidewater"):
        apply_clean(world, script)
    left = left_behind(caplog)
    assert left
    assert all(world.store.exists(path) for path in left)

    apply_clean(world, (ops.append(20, 3, days=[1]), ops.read()))
    assert all(world.store.exists(path) for path in left)

    options = {"grace_ms": world.config.grace_ms, "max_delete_fraction": 1.0, "allow_delete": True}
    cleanup = (
        ops.advance(world.config.grace_ms + DAY_MS),
        ops.start(CLEANUP, OpKind.ORPHANS, engine=1, options=options),
        ops.finish(CLEANUP),
        ops.read(),
    )
    steps = apply_clean(world, cleanup)
    assert not any(world.store.exists(path) for path in left)
    assert [step["deleted_objects"] for step in steps] == [0, 0, len(left), 0]


@pytest.mark.parametrize("site", [REJECTED, BUILD_FAILED], ids=["rejected-attempt", "store-failure-while-building"])
def test_nothing_is_left_when_the_store_takes_the_deletes(
    make_world: WorldMaker, caplog: pytest.LogCaptureFixture, site: tuple[Op, ...]
) -> None:
    """The same failed attempts without the fault on deletes: no line in the log and no file that
    the table does not name. So the line stands for a refused delete and for nothing else."""
    world = make_world([reference_engine, reference_engine], WorldConfig(seed=7))
    compaction = ops.start(COMPACTION, OpKind.COMPACT, engine=0, options={"min_input_files": 2})
    script = (ops.append(1, 6, days=[0]), ops.append(7, 6, days=[0]), *site, compaction, ops.finish(COMPACTION))
    with caplog.at_level(logging.WARNING, logger="tidewater"):
        apply_clean(world, script)
    assert not left_behind(caplog)
    state = world.state()
    stored = {info.path for info in world.store.list(f"{state.metadata.location}/metadata/")}
    assert {path for path in stored if path.endswith(".avro")} <= world._reachable(state)
