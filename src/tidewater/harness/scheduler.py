"""The seeded scheduler: one seed gives one interleaving of writers, maintenance and faults.

Used for long runs and for fixed-budget searches. Every choice comes from a ``SeededRng``
and from the world's state, so the same seed against the same engine repeats exactly.
"""

from __future__ import annotations

from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from tidewater.core.protocols import DeleteMode, StoreOp
from tidewater.core.types import OpKind
from tidewater.harness import ops
from tidewater.harness import workloads as kinds
from tidewater.harness.faults import FaultKind
from tidewater.harness.ops import Op
from tidewater.harness.readers import DuckDBReader
from tidewater.harness.rng import SeededRng, derive_seed
from tidewater.harness.run import RunResult, run_script
from tidewater.harness.workloads import MS_PER_DAY, MS_PER_HOUR, MS_PER_MINUTE, Profile, profile_named
from tidewater.harness.world import EngineFactory, World, WorldConfig

MAX_RUNS_IN_FLIGHT = 3
MAX_STAGED = 2
MAX_REFS = 3
_MAINTENANCE: Sequence[tuple[OpKind, int]] = (
    (OpKind.COMPACT, 6),
    (OpKind.EXPIRE, 2),
    (OpKind.ORPHANS, 2),
    (OpKind.DANGLING, 2),
)
_FAULTS: Sequence[tuple[FaultKind, int]] = (
    (FaultKind.CRASH_AFTER_DATA, 2),
    (FaultKind.CRASH_AFTER_MANIFESTS, 2),
    (FaultKind.CRASH_AFTER_COMMIT, 2),
    (FaultKind.AMBIGUOUS_COMMIT, 3),
    (FaultKind.AMBIGUOUS_THEN_OUTAGE, 1),
    (FaultKind.CONFLICT, 4),
    (FaultKind.STORE_TRANSIENT, 2),
    (FaultKind.STORE_PERMANENT, 1),
    (FaultKind.CLOCK_SKEW, 1),
)
_STORE_OPS: Sequence[StoreOp] = (StoreOp.PUT, StoreOp.GET, StoreOp.HEAD, StoreOp.LIST, StoreOp.DELETE)
_SMALL_ADVANCES: Sequence[int] = (MS_PER_MINUTE, 10 * MS_PER_MINUTE, MS_PER_HOUR, 6 * MS_PER_HOUR)
_EXPIRY_AGES: Sequence[int] = (0, MS_PER_HOUR, MS_PER_DAY)


@dataclass(frozen=True, slots=True)
class SchedulerConfig:
    profile: str = "mixed"
    steps: int = 60
    faults: bool = True
    pyiceberg_append_percent: int = 0
    """Share of appends that go through PyIceberg's writer. Its file names and snapshot ids
    are random, so runs that must repeat byte for byte keep this at zero (docs/adr/0030)."""
    max_files_per_commit: int = 8
    """Caps the profile's files per commit: every check reads the whole table with every reader,
    so the cost of a run grows with the square of the file count."""


class OpGenerator:
    """Chooses the next operation from the profile's weights and what the world allows."""

    def __init__(self, profile: Profile, rng: SeededRng, config: SchedulerConfig) -> None:
        self._profile = profile
        self._rng = rng
        self._config = config
        self._next_run = 1
        self._next_staged = 1
        self._refs = 0
        self._makers: Mapping[str, Callable[[World], Op]] = {
            kinds.OP_APPEND: self._append,
            kinds.OP_DELETE: self._delete,
            kinds.OP_UPSERT: self._upsert,
            kinds.OP_STAGE: self._stage,
            kinds.OP_COMMIT_STAGED: self._commit_staged,
            kinds.OP_START: self._start,
            kinds.OP_STEP: self._step,
            kinds.OP_ADVANCE: self._advance,
            kinds.OP_TAG: self._tag,
            kinds.OP_BRANCH: self._branch,
            kinds.OP_ARM: self._arm,
        }

    def next(self, world: World) -> Op:
        choices = [(kind, weight) for kind, weight in self._profile.weights.items() if self._allowed(kind, world)]
        return self._makers[self._rng.weighted(choices)](world)

    def drain(self, world: World) -> list[Op]:
        """Operations that end a run cleanly: finish every run, commit staged writes, read all."""
        finishing = [ops.finish(run) for run in world.runs_in_flight()]
        committing = [ops.commit_staged(staged) for staged in world.staged_ids()]
        return [*finishing, *committing, ops.read()]

    def _allowed(self, kind: str, world: World) -> bool:
        has_rows = bool(world.model.live_keys())
        rules: Mapping[str, bool] = {
            kinds.OP_DELETE: has_rows,
            kinds.OP_UPSERT: has_rows,
            kinds.OP_STAGE: len(world.staged_ids()) < MAX_STAGED,
            kinds.OP_COMMIT_STAGED: bool(world.staged_ids()),
            kinds.OP_START: has_rows and len(world.runs_in_flight()) < MAX_RUNS_IN_FLIGHT,
            kinds.OP_STEP: bool(world.runs_in_flight()),
            kinds.OP_TAG: has_rows and self._refs < MAX_REFS,
            kinds.OP_BRANCH: has_rows and self._refs < MAX_REFS,
            kinds.OP_ARM: self._config.faults,
        }
        return rules.get(kind, True)

    def _shape(self) -> dict[str, Any]:
        """Rows, files and days of one append, from the profile's ranges."""
        profile, rng = self._profile, self._rng
        days = rng.sample(range(profile.day_span), rng.randint(*profile.partitions_per_commit))
        if profile.large_batch_percent and rng.percent(profile.large_batch_percent):
            return {"rows": profile.large_batch_rows, "files": rng.randint(1, 4), "days": days}
        low, high = profile.files_per_commit
        files = max(len(days), rng.randint(low, min(high, self._config.max_files_per_commit)))
        rows = sum(rng.randint(*profile.rows_per_file) for _ in range(files))
        return {"rows": max(rows, files), "files": max(1, files // len(days)), "days": days}

    def _append(self, world: World) -> Op:
        via = ops.VIA_PYICEBERG if self._rng.percent(self._config.pyiceberg_append_percent) else ops.VIA_DIRECT
        return ops.append(world.next_key, **self._shape(), writer=self._rng.randint(0, 1), via=via)

    def _stage(self, world: World) -> Op:
        staged, self._next_staged = self._next_staged, self._next_staged + 1
        return ops.stage(staged, world.next_key, **self._shape())

    def _commit_staged(self, world: World) -> Op:
        return ops.commit_staged(self._rng.choice(world.staged_ids()))

    def _keys(self, world: World) -> list[int]:
        return self._rng.sample(world.model.live_keys(), self._rng.randint(*self._profile.keys_per_change))

    def _mode(self) -> DeleteMode:
        equality = self._rng.percent(self._profile.equality_delete_percent)
        return DeleteMode.EQUALITY if equality else DeleteMode.POSITION

    def _delete(self, world: World) -> Op:
        return ops.delete(self._keys(world), mode=self._mode(), writer=self._rng.randint(0, 1))

    def _upsert(self, world: World) -> Op:
        return ops.upsert(self._keys(world), mode=self._mode(), writer=self._rng.randint(0, 1))

    def _start(self, world: World) -> Op:
        rng = self._rng
        kind = rng.weighted(_MAINTENANCE)
        run, self._next_run = self._next_run, self._next_run + 1
        partitions: list[str] | None = None
        options: dict[str, Any] = {}
        if kind is OpKind.COMPACT:
            options = {"min_input_files": 2}
            known = world.partitions()
            if known and rng.percent(40):
                partitions = rng.sample(known, rng.randint(1, len(known)))
        elif kind is OpKind.EXPIRE:
            options = {"older_than_age_ms": rng.choice(_EXPIRY_AGES), "retain_last": rng.randint(1, 3)}
        elif kind is OpKind.ORPHANS:
            options = {"grace_ms": world.config.grace_ms, "max_delete_fraction": 1.0, "allow_delete": True}
        engine = rng.randint(0, world.engine_count - 1)
        return ops.start(run, kind, engine=engine, partitions=partitions, options=options)

    def _step(self, world: World) -> Op:
        return ops.step(self._rng.choice(world.runs_in_flight()))

    def _advance(self, world: World) -> Op:
        if self._rng.percent(15):
            return ops.advance(world.config.grace_ms + MS_PER_DAY)
        return ops.advance(self._rng.choice(_SMALL_ADVANCES))

    def _tag(self, world: World) -> Op:
        del world
        self._refs += 1
        return ops.tag(f"tag-{self._refs}", back=self._rng.randint(0, 3))

    def _branch(self, world: World) -> Op:
        del world
        self._refs += 1
        return ops.branch(f"branch-{self._refs}", back=self._rng.randint(0, 3))

    def _arm(self, world: World) -> Op:
        rng = self._rng
        fault = rng.weighted(_FAULTS)
        engine = rng.randint(0, world.engine_count - 1)
        if fault is FaultKind.CONFLICT:
            return ops.arm(fault, engine=engine, first_key=world.next_key, rows=rng.randint(1, 3))
        if fault is FaultKind.CLOCK_SKEW:
            bound = world.config.max_skew_ms
            return ops.arm(fault, engine=engine, skew_ms=rng.randint(0, 2 * bound) - bound)
        if fault in (FaultKind.STORE_TRANSIENT, FaultKind.STORE_PERMANENT):
            return ops.arm(fault, engine=engine, count=rng.randint(1, 2), store_op=rng.choice(_STORE_OPS))
        return ops.arm(fault, engine=engine)


def scheduled_script(seed: int, config: SchedulerConfig) -> Callable[[World], None]:
    """The script that drives a world for ``config.steps`` operations, then drains it."""

    def script(world: World) -> None:
        generator = OpGenerator(
            profile_named(config.profile), SeededRng(derive_seed(seed, f"schedule:{config.profile}")), config
        )
        for _ in range(config.steps):
            if world.apply(generator.next(world)).violations:
                return
        for op in generator.drain(world):
            if world.apply(op).violations:
                return

    return script


def run_seed(
    root: Path,
    engines: Sequence[EngineFactory],
    seed: int,
    config: SchedulerConfig,
    world_config: WorldConfig | None = None,
    *,
    duckdb_reader: DuckDBReader | None = None,
) -> RunResult:
    """One seeded run against a fresh warehouse under ``root``. Stops at the first violation."""
    base = world_config if world_config is not None else WorldConfig()
    world = WorldConfig(
        seed=seed,
        grace_ms=base.grace_ms,
        max_skew_ms=base.max_skew_ms,
        record_frames=base.record_frames,
        full_checks=base.full_checks,
        readers=base.readers,
    )
    return run_script(root, engines, world, scheduled_script(seed, config), duckdb_reader=duckdb_reader)
