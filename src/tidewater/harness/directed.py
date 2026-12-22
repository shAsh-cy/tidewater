"""A directed seeded search: random sequences of the interleavings that break maintenance.

The plain scheduler picks one operation at a time, so an interleaving that needs four
particular operations in a row is rare. Here the unit of choice is a motif, a short pattern
with its own random parameters: a writer racing a compaction, a fault during a commit,
cleanup inside and outside the grace window, expiry around refs, a staged write racing an
orphan listing, a commit whose answer is lost in each of its forms, a ref or main moved by
another client between a maintainer's load and its commit, a neighbouring table at an
overlapping location, a snapshot with misleading paths. The curated scenarios are fixed
instances of some of these motifs. Nothing in a motif knows which engine is under test.
"""

from __future__ import annotations

from collections.abc import Callable, Sequence
from dataclasses import dataclass, field
from typing import Any

from tidewater.core.protocols import DeleteMode, StoreOp
from tidewater.core.types import OpKind
from tidewater.core.units import DAY_MS, HOUR_MS, MINUTE_MS
from tidewater.harness import ops
from tidewater.harness.faults import FaultKind
from tidewater.harness.rng import SeededRng, derive_seed
from tidewater.harness.run import Script
from tidewater.harness.scenarios import Driver, guarded
from tidewater.harness.worldops import ALIASES, RELATION_NONE, RELATIONS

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
_ORPHAN_WAITS: Sequence[int] = (HOUR_MS, 4 * DAY_MS, 4 * DAY_MS)
_FAULTED_OPS: Sequence[OpKind] = (OpKind.COMPACT, OpKind.EXPIRE, OpKind.DANGLING)
_CLEAN: dict[str, Any] = {"max_delete_fraction": 1.0, "allow_delete": True}
_UNKNOWN_COMMITS: Sequence[FaultKind] = (
    FaultKind.AMBIGUOUS_COMMIT,
    FaultKind.AMBIGUOUS_LOST,
    FaultKind.AMBIGUOUS_LATE,
    FaultKind.AMBIGUOUS_THEN_OUTAGE,
)
_SECOND_ATTEMPTS: Sequence[FaultKind] = (FaultKind.COMMIT_ERROR, FaultKind.CONFLICT, FaultKind.AMBIGUOUS_LOST)
_METADATA_OPS: Sequence[OpKind] = (OpKind.EXPIRE, OpKind.EXPIRE, OpKind.DANGLING)
MAX_LATE_LOADS = 4
MAX_GROUP_STEPS = 24
_AFTER_A_HELD_COMMIT: Sequence[FaultKind] = (FaultKind.COMMIT_ERROR, FaultKind.COMMIT_ERROR, FaultKind.CONFLICT)


@dataclass(slots=True)
class Search:
    """One directed search: the driver, its random source and what it has made so far."""

    driver: Driver
    rng: SeededRng
    refs: int = 0
    staged: int = 0
    strays: int = 0
    names: list[str] = field(default_factory=list)
    """Refs made so far that a later motif may move or drop."""
    relations: list[str] = field(default_factory=lambda: list(RELATIONS))
    aliases: list[str] = field(default_factory=lambda: list(ALIASES))

    def expiry_options(self) -> dict[str, Any]:
        return {"older_than_age_ms": 0, "retain_last": self.rng.randint(1, 2), "allow_delete": True}

    def other_client(self) -> ops.Op:
        """Something another client does to refs or to main between a load and a commit."""
        choice = self.rng.randint(0, 3)
        if choice == 0 and self.names:
            return ops.move_ref(self.rng.choice(self.names), back=self.rng.randint(1, 3))
        if choice == 1 and self.names:
            return ops.drop_ref(self.names.pop(self.rng.randint(0, len(self.names) - 1)))
        if choice == 2:
            return ops.rollback(self.rng.randint(1, 3))
        self.refs += 1
        make = ops.branch if self.rng.percent(30) else ops.tag
        return make(f"late-{self.refs}", back=self.rng.randint(0, 3))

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
    search.driver.do(ops.advance(MINUTE_MS))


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
    """Cleanup soon after other work, or after the grace window has passed. Half the time a
    stray file is planted first, so that the cleanup has something to decide."""
    if search.rng.percent(50):
        search.strays += 1
        search.driver.do(ops.plant(f"s{search.strays}"))
    search.driver.do(ops.advance(search.rng.choice(_ORPHAN_WAITS)))
    search.driver.maintain(OpKind.ORPHANS, engine=search.engine(), options=_CLEAN)


def pin(search: Search) -> None:
    """A tag or a branch on the current snapshot or an older one."""
    if search.refs >= MAX_REFS:
        return
    search.refs += 1
    make = ops.branch if search.rng.percent(40) else ops.tag
    max_age = search.rng.choice([None, None, DAY_MS, 6 * DAY_MS])
    search.names.append(f"ref-{search.refs}")
    search.driver.do(make(f"ref-{search.refs}", back=search.rng.randint(0, 2), max_age_ms=max_age))


def expire(search: Search) -> None:
    """Expiry of everything old enough, keeping one or two snapshots, then sometimes cleanup."""
    search.driver.do(ops.advance(search.rng.choice([HOUR_MS, 5 * DAY_MS])))
    search.driver.maintain(OpKind.EXPIRE, engine=search.engine(), options=search.expiry_options())
    if search.rng.percent(60):
        search.driver.maintain(OpKind.ORPHANS, engine=search.engine(), options=_CLEAN)


def dangling(search: Search) -> None:
    """Dangling-delete removal, half the time after a writer removed the data files of a
    partition and kept their delete files."""
    if search.rng.percent(50):
        search.driver.do(ops.drop_files(search.rng.randint(0, 2)))
    search.driver.maintain(OpKind.DANGLING, engine=search.engine())


def fragment(search: Search) -> None:
    """Several small appends into one day, so that a later compaction has work."""
    day = search.rng.randint(0, 2)
    for _ in range(search.rng.randint(2, 4)):
        search.driver.append(search.rng.randint(2, 5), days=[day], files=1)


def unknown_commit(search: Search) -> None:
    """A commit whose answer is lost: applied, never applied, or applied late; sometimes with
    another fault on the attempt that follows. Before a compaction, an expiry or a dangling pass."""
    engine = search.engine()
    kind = search.rng.choice(_UNKNOWN_COMMITS)
    then = [search.rng.choice(_SECOND_ATTEMPTS)] if search.rng.percent(60) else []
    world = search.driver.world
    search.driver.do(
        ops.arm(
            kind,
            engine=engine,
            then=then,
            late_loads=search.rng.randint(1, MAX_LATE_LOADS),
            first_key=world.next_key,
            rows=2,
        )
    )
    op = OpKind.COMPACT if search.rng.percent(50) else search.rng.choice(_METADATA_OPS)
    options = search.expiry_options() if op is OpKind.EXPIRE else None
    if op is OpKind.EXPIRE:
        search.driver.do(ops.advance(5 * DAY_MS))
    search.driver.maintain(op, engine=engine, options=options)


def ref_race(search: Search) -> None:
    """Another client changes a ref or rolls main back inside the commit of an expiry or a
    compaction: after the maintainer loaded the table and before its commit is applied."""
    engine = search.engine()
    search.driver.do(ops.advance(5 * DAY_MS))
    search.driver.do(ops.arm(FaultKind.CONFLICT, engine=engine, action=search.other_client()))
    if search.rng.percent(70):
        search.driver.maintain(OpKind.EXPIRE, engine=engine, options=search.expiry_options())
    else:
        search.driver.maintain(OpKind.COMPACT, engine=engine)


def rollback_race(search: Search) -> None:
    """Main is rolled back while a compaction is between two of its phases."""
    run = search.driver.start(OpKind.COMPACT, engine=search.engine())
    search.driver.steps(run, search.rng.randint(1, 9))
    if search.rng.percent(30):
        churn(search)
    search.driver.do(ops.rollback(search.rng.randint(1, 2)))
    search.driver.do(ops.finish(run))


def rollback_between_groups(search: Search) -> None:
    """A compaction cut into one group per file, after an equality delete over a fragmented
    day: main is rolled back by one snapshot soon after the first group committed, so a later
    group that rests on what the earlier group removed commits onto a head without it."""
    world = search.driver.world
    first = world.next_key
    fragment(search)
    added = list(range(first, world.next_key))
    keys = search.rng.sample(added, min(len(added), search.rng.randint(2, 4)))
    search.driver.do(ops.delete(keys, mode=DeleteMode.EQUALITY))
    run = search.driver.start(OpKind.COMPACT, engine=search.engine(), options={"max_group_bytes": 1})
    head = world.state().metadata.current_snapshot_id
    for _ in range(MAX_GROUP_STEPS):
        search.driver.do(ops.step(run))
        if world.state().metadata.current_snapshot_id != head:
            break
    search.driver.steps(run, search.rng.randint(0, 3))
    search.driver.do(ops.rollback(1))
    search.driver.do(ops.finish(run))


def late_then_error(search: Search) -> None:
    """The commit of a compaction is held and its retry is answered with an error or a
    conflict; the held commit is applied a few loads later, or after the run gave up."""
    fragment(search)
    engine = search.engine()
    then = [search.rng.choice(_AFTER_A_HELD_COMMIT)]
    world = search.driver.world
    late = search.rng.randint(2, MAX_LATE_LOADS + 2)
    search.driver.do(
        ops.arm(FaultKind.AMBIGUOUS_LATE, engine=engine, then=then, late_loads=late, first_key=world.next_key, rows=2)
    )
    search.driver.maintain(OpKind.COMPACT, engine=engine)


def stepped_expiry(search: Search) -> None:
    """A ref changes between two phases of an expiry."""
    search.driver.do(ops.advance(5 * DAY_MS))
    run = search.driver.start(OpKind.EXPIRE, engine=search.engine(), options=search.expiry_options())
    search.driver.steps(run, search.rng.randint(1, 2))
    search.driver.do(search.other_client())
    search.driver.do(ops.finish(run))


def overlap(search: Search) -> None:
    """A neighbouring table appears at an overlapping location; then the table is maintained."""
    if not search.relations:
        return
    relation = search.relations.pop(search.rng.randint(0, len(search.relations) - 1))
    search.driver.do(ops.neighbour(relation))
    compact(search)
    expire(search)
    search.driver.do(ops.advance(4 * DAY_MS))
    search.driver.maintain(OpKind.ORPHANS, engine=search.engine(), options=_CLEAN)
    search.driver.do(ops.read())
    search.driver.do(ops.neighbour(RELATION_NONE))


def misleading_paths(search: Search) -> None:
    """An unreferenced snapshot names a live file under another spelling, or a file outside the
    table; an expiry then removes the snapshot."""
    if not search.aliases:
        return
    variant = search.aliases.pop(search.rng.randint(0, len(search.aliases) - 1))
    search.driver.do(ops.hostile(variant, file=search.rng.randint(0, 5)))
    search.driver.do(ops.advance(5 * DAY_MS))
    search.driver.maintain(OpKind.EXPIRE, engine=search.engine(), options=search.expiry_options())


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
    """A slow writer commits while an orphan cleanup works: during its listing, between the
    listing and the reachability check, or between that check and the deletes.

    The files are older than the grace window by then, so only what the cleanup reads, and
    when, protects them. The commit never comes later than the second phase: a cleanup that
    finished before the commit would be entitled to delete the files.
    """
    world = search.driver.world
    search.staged += 1
    rows, files = search.rng.randint(2, 6), search.rng.randint(1, 2)
    search.driver.do(ops.stage(search.staged, world.next_key, rows, files=files))
    search.driver.do(ops.advance(world.config.grace_ms + DAY_MS, force=True))
    engine = search.engine()
    phases_before = search.rng.randint(0, 2)
    if phases_before == 0:
        search.driver.do(ops.during_listing(ops.commit_staged(search.staged), engine=engine))
    run = search.driver.start(OpKind.ORPHANS, engine=engine, options=_CLEAN)
    search.driver.steps(run, max(phases_before, 1))
    if search.staged in world.staged_ids():
        search.driver.do(ops.commit_staged(search.staged))
    search.driver.do(ops.finish(run))


def carried_manifests(search: Search) -> None:
    """Appends that carry the manifests of the earlier ones forward unchanged, then an expiry
    of the older snapshots while the retained ones still use those manifests."""
    fragment(search)
    if search.rng.percent(50):
        pin(search)
    search.driver.append(search.rng.randint(2, 5), days=[search.rng.randint(0, 2)], files=1)
    search.driver.do(ops.advance(HOUR_MS))
    search.driver.maintain(OpKind.EXPIRE, engine=search.engine(), options=search.expiry_options())


def leftovers(search: Search) -> None:
    """A rewrite dies after writing files; cleanup comes an hour later, inside the grace window."""
    engine = search.engine()
    search.driver.do(ops.arm(FaultKind.CRASH_AFTER_DATA, engine=engine))
    search.driver.maintain(OpKind.COMPACT, engine=engine)
    search.driver.do(ops.advance(HOUR_MS))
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
    (staged_race, 6),
    (carried_manifests, 2),
    (leftovers, 2),
    (pinned_history, 3),
    (read, 1),
    (fragment, 4),
    (unknown_commit, 4),
    (ref_race, 4),
    (rollback_race, 2),
    (rollback_between_groups, 3),
    (late_then_error, 3),
    (stepped_expiry, 2),
    (overlap, 2),
    (misleading_paths, 3),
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
