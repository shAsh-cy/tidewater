"""What counts as work in flight for I4 when a maintenance run commits and goes on.

A six-hour soak reported I4 for five seeds: "1 file(s) of an in-flight writer were deleted".
In each a compaction had committed its first group and was still working on the next; an
hour later an expiry of the other maintainer expired that snapshot and deleted its manifest
list. The snapshot was a snapshot of the table by then, so the delete was right and the
judgement was wrong: the harness took everything a run in flight had written for
uncommitted work.
"""

from __future__ import annotations

from pathlib import Path

import pytest

from tests.harness.conftest import WorldMaker
from tidewater.core.types import OpKind
from tidewater.harness import ops
from tidewater.harness.ops import Op
from tidewater.harness.reference import reference_engine
from tidewater.harness.soak import SoakConfig, run_soak
from tidewater.harness.world import WorldConfig

SOAK_SEED = 118
COMPACTION = 1
EXPIRY = 4
HOUR_MS = 3_600_000
EXPIRE_OLD = {"older_than_age_ms": HOUR_MS, "retain_last": 2, "allow_delete": True}
MINIMIZED: tuple[Op, ...] = (
    ops.append(1, 13, days=[0, 1, 4, 5, 6, 7], writer=1),
    ops.start(COMPACTION, OpKind.COMPACT, engine=1, options={"min_input_files": 2}),
    ops.append(14, 13, days=[0, 1, 2, 3, 4, 5, 6], writer=0),
    *(ops.step(COMPACTION) for _ in range(5)),
    ops.advance(600_000),
    ops.start(EXPIRY, OpKind.EXPIRE, engine=0, options=EXPIRE_OLD),
    ops.append(172, 9, days=[2, 4, 5, 6, 7], writer=1),
    ops.advance(HOUR_MS),
    ops.delete([3, 9, 65, 138], writer=1),
    *(ops.step(EXPIRY) for _ in range(3)),
)
"""Seed 118 of the soak (workload microbatch) as the minimizer left it: 16 of 49 operations."""
FAILING_SEEDS = (118, 595, 673, 20000306, 20000548)


def test_a_snapshot_a_run_in_flight_has_committed_may_be_expired(make_world: WorldMaker) -> None:
    world = make_world([reference_engine, reference_engine], WorldConfig(seed=SOAK_SEED))
    committed: dict[int, str] = {}
    for op in MINIMIZED:
        done = world.apply(op)
        assert not done.violations, (op, done.violations)
        made = done.step.get("snapshot_id")
        if done.step.get("op") == "compact" and made is not None:
            snapshot = world.state().metadata.snapshot_by_id(int(made))
            assert snapshot is not None
            committed[int(made)] = snapshot.manifest_list
    assert len(committed) == 1
    (snapshot_id, manifest_list), *_ = committed.items()
    assert world.state().metadata.snapshot_by_id(snapshot_id) is None
    assert not world.store.exists(manifest_list)
    still_running = world.apply(ops.step(COMPACTION))
    assert not still_running.skipped
    assert not still_running.violations


@pytest.mark.slow
@pytest.mark.parametrize("seed", FAILING_SEEDS)
def test_the_seeds_the_long_soak_reported_pass(tmp_path: Path, seed: int) -> None:
    config = SoakConfig(first_seed=seed, max_steps=1)
    result = run_soak([reference_engine, reference_engine], config, tmp_path / "work", tmp_path / "progress.jsonl")
    assert [(record.seed, record.invariants) for record in result.records] == [(seed, ())]
    assert result.records[0].steps > 40
