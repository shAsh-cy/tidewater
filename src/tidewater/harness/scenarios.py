"""The seven curated scenarios (plan section 5.8) as small deterministic scripts.

A scenario only applies recorded operations, so a failing scenario is minimized and replayed
exactly like a failing seeded run. ``scale`` shrinks or grows the number of writer commits;
the interleaving that makes each scenario interesting does not depend on it.
"""

from __future__ import annotations

from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass
from types import MappingProxyType
from typing import Any

from tidewater.core.errors import UsageError
from tidewater.core.protocols import DeleteMode
from tidewater.core.types import OpKind
from tidewater.harness import ops
from tidewater.harness.faults import FaultKind
from tidewater.harness.ops import Op
from tidewater.harness.run import Script
from tidewater.harness.workloads import MS_PER_DAY, MS_PER_HOUR, MS_PER_MINUTE
from tidewater.harness.world import StepResult, World

DEFAULT_SCALE = 4
FULL_SCALE = 24
PHASES_BEFORE_VALIDATE = 3
"""Plan, read and write: a run stepped this often has written its files and not yet committed."""
_CLEAN: Mapping[str, Any] = MappingProxyType({"max_delete_fraction": 1.0, "allow_delete": True})
_EXPIRE_ALL: Mapping[str, Any] = MappingProxyType({"older_than_ms": 0, "retain_last": 1, "allow_delete": True})


class _Stop(Exception):  # noqa: N818 - control flow inside this module only, never raised to callers
    """A step violated an invariant; the scenario ends where it is."""


class Driver:
    """Applies operations for a scenario and hands out keys and run ids."""

    def __init__(self, world: World) -> None:
        self.world = world
        self._next_run = 1

    def do(self, op: Op) -> StepResult:
        result = self.world.apply(op)
        if result.violations:
            raise _Stop
        return result

    def append(self, rows: int, *, days: Sequence[int] = (0,), files: int = 1) -> None:
        self.do(ops.append(self.world.next_key, rows, days=days, files=files))

    def keys(self, count: int, *, offset: int = 0) -> list[int]:
        """``count`` live keys, every other one starting at ``offset``, so deletes spread over files."""
        return self.world.model.live_keys()[offset::2][:count]

    def start(self, kind: OpKind, *, engine: int = 0, options: Mapping[str, Any] | None = None) -> int:
        run, self._next_run = self._next_run, self._next_run + 1
        merged = {"grace_ms": self.world.config.grace_ms, **(options or {})} if kind is OpKind.ORPHANS else options
        self.do(ops.start(run, kind, engine=engine, options=merged))
        return run

    def steps(self, run: int, count: int) -> None:
        for _ in range(count):
            self.do(ops.step(run))

    def maintain(self, kind: OpKind, *, engine: int = 0, options: Mapping[str, Any] | None = None) -> None:
        """Start a run and take it to its end."""
        self.do(ops.finish(self.start(kind, engine=engine, options=options)))


def fragment_and_heal(driver: Driver, scale: int) -> None:
    """Hourly microbatches for two simulated days, then compaction and expiry."""
    for day in (0, 1):
        for hour in range(scale):
            driver.append(4 + hour % 3, days=[day], files=1 + hour % 3)
            driver.do(ops.advance(MS_PER_HOUR * FULL_SCALE // scale))
    driver.maintain(OpKind.COMPACT)
    driver.do(ops.advance(MS_PER_HOUR))
    driver.maintain(OpKind.EXPIRE, options=_EXPIRE_ALL)
    driver.maintain(OpKind.ORPHANS, options=_CLEAN)
    driver.do(ops.advance(4 * MS_PER_DAY))
    driver.maintain(OpKind.ORPHANS, options=_CLEAN)
    driver.do(ops.read())


def merge_pressure(driver: Driver, scale: int) -> None:
    """A MERGE every simulated minute; delete files pile up; compaction, then dangling-delete removal."""
    driver.append(24, days=[0, 1, 2], files=2)
    driver.append(12, days=[0, 1], files=1)
    for minute in range(2 * scale):
        mode = DeleteMode.EQUALITY if minute % 3 == 2 else DeleteMode.POSITION
        driver.do(ops.upsert(driver.keys(3, offset=minute % 2), mode=mode))
        if minute % 4 == 3:
            driver.do(ops.delete(driver.keys(1, offset=1), mode=mode))
        if minute == scale:
            driver.maintain(OpKind.DANGLING)
        driver.do(ops.advance(MS_PER_MINUTE))
    driver.maintain(OpKind.COMPACT)
    driver.maintain(OpKind.DANGLING)
    driver.maintain(OpKind.EXPIRE, options=_EXPIRE_ALL)
    driver.do(ops.read())


def race_the_merge(driver: Driver, scale: int) -> None:
    """A compaction plans and writes, a MERGE deletes rows of a file in its group, the compaction commits.

    Round one uses position deletes: a correct engine fails validation or retries, an
    incorrect one brings the rows back. Round two uses equality deletes, which are not a
    conflict but need the replacement files to keep the starting sequence number.
    """
    driver.append(6 * scale, days=[0, 1], files=3)
    driver.append(3 * scale, days=[0], files=2)
    for mode in (DeleteMode.POSITION, DeleteMode.EQUALITY):
        run = driver.start(OpKind.COMPACT)
        driver.steps(run, PHASES_BEFORE_VALIDATE)
        driver.do(ops.upsert(driver.keys(2), mode=mode))
        driver.do(ops.delete(driver.keys(2, offset=1), mode=mode))
        driver.do(ops.finish(run))
        driver.maintain(OpKind.COMPACT)
        driver.append(2 * scale, days=[0, 1], files=2)
    driver.do(ops.read())


def crash_mid_rewrite(driver: Driver, scale: int) -> None:
    """Crash after the data files are written. Cleanup inside the grace window deletes nothing;
    after it, the orphans go and nothing else."""
    driver.append(6 * scale, days=[0, 1], files=3)
    driver.append(4 * scale, days=[0, 1], files=2)
    driver.do(ops.delete(driver.keys(3)))
    driver.do(ops.arm(FaultKind.CRASH_AFTER_DATA))
    driver.maintain(OpKind.COMPACT)
    driver.do(ops.advance(MS_PER_HOUR))
    driver.maintain(OpKind.ORPHANS, options=_CLEAN)
    driver.do(ops.advance(4 * MS_PER_DAY))
    driver.maintain(OpKind.ORPHANS, options=_CLEAN)
    driver.maintain(OpKind.COMPACT)
    driver.do(ops.read())


def ambiguous_commit(driver: Driver, scale: int) -> None:
    """The commit lands and the client sees a timeout: once with the catalog reachable
    afterwards, once with the catalog gone until the run gives up."""
    driver.append(6 * scale, days=[0, 1], files=3)
    driver.append(3 * scale, days=[0, 1], files=2)
    driver.do(ops.arm(FaultKind.AMBIGUOUS_COMMIT))
    driver.maintain(OpKind.COMPACT)
    driver.append(3 * scale, days=[0, 1], files=2)
    driver.do(ops.delete(driver.keys(2)))
    driver.do(ops.arm(FaultKind.AMBIGUOUS_THEN_OUTAGE))
    driver.maintain(OpKind.COMPACT)
    driver.do(ops.advance(4 * MS_PER_DAY))
    driver.maintain(OpKind.ORPHANS, options=_CLEAN)
    driver.do(ops.read())


def two_maintainers(driver: Driver, scale: int) -> None:
    """Two engines maintain the same table at once, phase by phase."""
    second = 1 % driver.world.engine_count
    driver.append(6 * scale, days=[0, 1], files=3)
    driver.append(4 * scale, days=[0, 1], files=2)
    driver.do(ops.delete(driver.keys(2)))
    first_run = driver.start(OpKind.COMPACT, engine=0)
    second_run = driver.start(OpKind.COMPACT, engine=second)
    for _ in range(PHASES_BEFORE_VALIDATE):
        driver.do(ops.step(first_run))
        driver.do(ops.step(second_run))
    driver.do(ops.finish(first_run))
    driver.do(ops.finish(second_run))
    driver.append(2 * scale, days=[1], files=2)
    driver.do(ops.advance(MS_PER_HOUR))
    expiry = driver.start(OpKind.EXPIRE, engine=second, options=_EXPIRE_ALL)
    cleanup = driver.start(OpKind.ORPHANS, engine=0, options=_CLEAN)
    driver.do(ops.step(expiry))
    driver.do(ops.step(cleanup))
    driver.do(ops.finish(expiry))
    driver.do(ops.finish(cleanup))
    driver.do(ops.advance(4 * MS_PER_DAY))
    driver.maintain(OpKind.ORPHANS, engine=second, options=_CLEAN)
    driver.do(ops.read())


def branch_and_tag(driver: Driver, scale: int) -> None:
    """A tag and a branch pin old snapshots; expiry and orphan cleanup must respect them."""
    driver.append(6 * scale, days=[0, 1], files=3)
    driver.do(ops.tag("release"))
    driver.append(3 * scale, days=[0], files=2)
    driver.do(ops.delete(driver.keys(2)))
    driver.do(ops.branch("audit"))
    driver.append(3 * scale, days=[1], files=2)
    driver.do(ops.upsert(driver.keys(2, offset=1)))
    driver.maintain(OpKind.COMPACT)
    driver.do(ops.advance(5 * MS_PER_DAY))
    driver.maintain(OpKind.EXPIRE, options=_EXPIRE_ALL)
    driver.maintain(OpKind.ORPHANS, options=_CLEAN)
    driver.do(ops.read())


@dataclass(frozen=True, slots=True)
class Scenario:
    name: str
    title: str
    description: str
    body: Callable[[Driver, int], None]
    focus_partition: str | None = "ts_day=2025-12-01"

    def script(self, scale: int = DEFAULT_SCALE) -> Script:
        """A script for ``run.run_script``. It ends early when a step violates an invariant."""

        return guarded(lambda driver: self.body(driver, scale))


def guarded(body: Callable[[Driver], None]) -> Script:
    """A script that runs ``body`` and ends quietly at the first violated invariant."""

    def script(world: World) -> None:
        try:
            body(Driver(world))
        except _Stop:
            return

    return script


def _doc(body: Callable[[Driver, int], None]) -> str:
    return " ".join((body.__doc__ or "").split())


SCENARIOS: tuple[Scenario, ...] = (
    Scenario("fragment-and-heal", "Fragment and heal", _doc(fragment_and_heal), fragment_and_heal),
    Scenario("merge-pressure", "Merge pressure", _doc(merge_pressure), merge_pressure),
    Scenario("race-the-merge", "Race the merge", _doc(race_the_merge), race_the_merge),
    Scenario("crash-mid-rewrite", "Crash mid rewrite", _doc(crash_mid_rewrite), crash_mid_rewrite),
    Scenario("ambiguous-commit", "Ambiguous commit", _doc(ambiguous_commit), ambiguous_commit),
    Scenario("two-maintainers", "Two maintainers", _doc(two_maintainers), two_maintainers),
    Scenario("branch-and-tag", "Branch and tag", _doc(branch_and_tag), branch_and_tag),
)


def scenario_named(name: str) -> Scenario:
    for scenario in SCENARIOS:
        if scenario.name == name:
            return scenario
    raise UsageError(f"unknown scenario {name!r}; known: {', '.join(s.name for s in SCENARIOS)}")
