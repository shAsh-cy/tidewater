"""A directed seeded search: random sequences of the interleavings that break maintenance.

The plain scheduler picks one operation at a time, so an interleaving that needs four
particular operations in a row is rare. Here the unit of choice is a motif, a short pattern
with its own random parameters: a writer racing a compaction, a fault during a commit,
cleanup inside and outside the grace window, expiry around refs, a staged write racing an
orphan listing. The curated scenarios are fixed instances of the same motifs. Nothing in a
motif knows which engine is under test.
"""

from __future__ import annotations

from collections.abc import Callable, Sequence
from dataclasses import dataclass
from typing import Any

from tidewater.core.protocols import DeleteMode, StoreOp
from tidewater.core.types import OpKind
from tidewater.harness import ops
from tidewater.harness.faults import FaultKind
from tidewater.harness.rng import SeededRng, derive_seed
from tidewater.harness.run import Script
from tidewater.harness.scenarios import Driver, guarded
from tidewater.harness.workloads import MS_PER_DAY, MS_PER_HOUR, MS_PER_MINUTE

DEFAULT_STEPS = 90
MAX_REFS = 3
_MODES: Sequence[DeleteMode] = (DeleteMode.POSITION, DeleteMode.EQUALITY)
_COMMIT_FAULTS: Sequence[FaultKind] = (
    FaultKind.CRASH_AFTER_DATA,
    FaultKind.CRASH_AFTER_MANIFESTS,
    FaultKind.CRASH_AFTER_COMMIT,
    FaultKind.AMBIGUOUS_COMMIT,
    FaultKind.AMBIGUOUS_THEN_OUTAGE,
)
_STORE_OPS: Sequence[StoreOp] = (StoreOp.PUT, StoreOp.GET, StoreOp.LIST)
_ORPHAN_WAITS: Sequence[int] = (MS_PER_HOUR, 4 * MS_PER_DAY, 4 * MS_PER_DAY)
_FAULTED_OPS: Sequence[OpKind] = (OpKind.COMPACT, OpKind.EXPIRE, OpKind.DANGLING)
_CLEAN: dict[str, Any] = {"max_delete_fraction": 1.0, "allow_delete": True}


@dataclass(slots=True)
class Search:
    """One directed search: the driver, its random source and what it has made so far."""

    driver: Driver
    rng: SeededRng
    refs: int = 0
    staged: int = 0

    @property
    def engines(self) -> int:
        return self.driver.world.engine_count

    def engine(self) -> int:
        return self.rng.randint(0, self.engines - 1)

    def some_keys(self, low: int = 1, high: int = 4) -> list[int]:
        live = self.driver.world.model.live_keys()
        return self.rng.sample(live, self.rng.randint(low, high)) if live else []


def grow(search: Search) -> None:
    """One or two appends over one to three days."""
    for _ in range(search.rng.randint(1, 2)):
        days = search.rng.sample(range(3), search.rng.randint(1, 3))
        search.driver.append(search.rng.randint(4, 14), days=days, files=search.rng.randint(1, 3))


def churn(search: Search) -> None:
    """Row-level changes in either delete mode."""
    for _ in range(search.rng.randint(1, 3)):
        make = ops.upsert if search.rng.percent(60) else ops.delete
        keys = search.some_keys()
        if keys:
            search.driver.do(make(keys, mode=search.rng.choice(_MODES)))
    search.driver.do(ops.advance(MS_PER_MINUTE))


def compact(search: Search) -> None:
    search.driver.maintain(OpKind.COMPACT, engine=search.engine())


def race(search: Search) -> None:
    """A compaction stops after some phases, a writer changes rows, the compaction goes on."""
    run = search.driver.start(OpKind.COMPACT, engine=search.engine())
    search.driver.steps(run, search.rng.randint(1, 4))
    churn(search)
    search.driver.do(ops.finish(run))


def conflict(search: Search) -> None:
    """Another writer commits inside the maintainer's commit: an append, or a delete of live rows."""
    world = search.driver.world
    engine = search.engine()
    keys = search.some_keys(1, 3) if search.rng.percent(60) else []
    search.driver.do(ops.arm(FaultKind.CONFLICT, engine=engine, first_key=world.next_key, rows=2, delete_keys=keys))
    search.driver.maintain(OpKind.COMPACT, engine=engine)


def commit_fault(search: Search) -> None:
    """A crash or an ambiguous answer around the commit of a compaction."""
    engine = search.engine()
    search.driver.do(ops.arm(search.rng.choice(_COMMIT_FAULTS), engine=engine))
    search.driver.maintain(OpKind.COMPACT, engine=engine)


def store_fault(search: Search) -> None:
    engine = search.engine()
    kind = FaultKind.STORE_TRANSIENT if search.rng.percent(70) else FaultKind.STORE_PERMANENT
    store_op = search.rng.choice(_STORE_OPS)
    search.driver.do(ops.arm(kind, engine=engine, store_op=store_op, count=search.rng.randint(1, 2)))
    search.driver.maintain(search.rng.choice(_FAULTED_OPS), engine=engine)


def orphans(search: Search) -> None:
    """Cleanup soon after other work, or after the grace window has passed."""
    search.driver.do(ops.advance(search.rng.choice(_ORPHAN_WAITS)))
    search.driver.maintain(OpKind.ORPHANS, engine=search.engine(), options=_CLEAN)


def pin(search: Search) -> None:
    """A tag or a branch on the current snapshot or an older one."""
    if search.refs >= MAX_REFS:
        return
    search.refs += 1
    make = ops.branch if search.rng.percent(40) else ops.tag
    search.driver.do(make(f"ref-{search.refs}", back=search.rng.randint(0, 2)))


def expire(search: Search) -> None:
    """Expiry of everything old enough, keeping one or two snapshots, then sometimes cleanup."""
    search.driver.do(ops.advance(search.rng.choice([MS_PER_HOUR, 5 * MS_PER_DAY])))
    options = {"older_than_ms": 0, "retain_last": search.rng.randint(1, 2), "allow_delete": True}
    search.driver.maintain(OpKind.EXPIRE, engine=search.engine(), options=options)
    if search.rng.percent(60):
        search.driver.maintain(OpKind.ORPHANS, engine=search.engine(), options=_CLEAN)


def dangling(search: Search) -> None:
    search.driver.maintain(OpKind.DANGLING, engine=search.engine())


def two_maintainers(search: Search) -> None:
    """Two compactions, phase by phase."""
    first = search.driver.start(OpKind.COMPACT, engine=0)
    second = search.driver.start(OpKind.COMPACT, engine=search.engines - 1)
    for _ in range(search.rng.randint(1, 3)):
        search.driver.do(ops.step(first))
        search.driver.do(ops.step(second))
    search.driver.do(ops.finish(first))
    search.driver.do(ops.finish(second))


def staged_race(search: Search) -> None:
    """A slow writer commits between an orphan cleanup's listing and its reachability check.

    The files are older than the grace window by then, so only the order of the two steps
    inside the cleanup protects them. The commit is placed right after the cleanup's first
    phase: a cleanup that finished before the commit would be entitled to delete the files.
    """
    world = search.driver.world
    search.staged += 1
    rows, files = search.rng.randint(2, 6), search.rng.randint(1, 2)
    search.driver.do(ops.stage(search.staged, world.next_key, rows, files=files))
    search.driver.do(ops.advance(world.config.grace_ms + MS_PER_DAY, force=True))
    run = search.driver.start(OpKind.ORPHANS, engine=search.engine(), options=_CLEAN)
    search.driver.do(ops.step(run))
    search.driver.do(ops.commit_staged(search.staged))
    search.driver.do(ops.finish(run))


def leftovers(search: Search) -> None:
    """A rewrite dies after writing files; cleanup comes an hour later, inside the grace window."""
    engine = search.engine()
    search.driver.do(ops.arm(FaultKind.CRASH_AFTER_DATA, engine=engine))
    search.driver.maintain(OpKind.COMPACT, engine=engine)
    search.driver.do(ops.advance(MS_PER_HOUR))
    search.driver.maintain(OpKind.ORPHANS, engine=search.engine(), options=_CLEAN)


def pinned_history(search: Search) -> None:
    """A ref on an older snapshot, a rewrite of what it points at, then expiry and cleanup."""
    pin(search)
    churn(search)
    compact(search)
    expire(search)


def read(search: Search) -> None:
    search.driver.do(ops.read())


Motif = Callable[[Search], None]
MOTIFS: Sequence[tuple[Motif, int]] = (
    (grow, 5),
    (churn, 6),
    (compact, 3),
    (race, 6),
    (conflict, 3),
    (commit_fault, 4),
    (store_fault, 1),
    (orphans, 4),
    (pin, 2),
    (expire, 3),
    (dangling, 3),
    (two_maintainers, 1),
    (staged_race, 2),
    (leftovers, 2),
    (pinned_history, 3),
    (read, 1),
)


def directed_script(seed: int, steps: int = DEFAULT_STEPS) -> Script:
    """Motifs chosen by ``seed`` until ``steps`` operations have been applied, then a full read."""

    def body(driver: Driver) -> None:
        search = Search(driver, SeededRng(derive_seed(seed, "directed")))
        grow(search)
        grow(search)
        while len(driver.world.steps) < steps:
            search.rng.weighted(MOTIFS)(search)
        driver.do(ops.read())

    return guarded(body)
