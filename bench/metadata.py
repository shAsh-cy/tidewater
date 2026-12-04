"""Suites ``plan`` and ``orphans``: metadata work against the least work that reads the same inputs.

One table with many small files, position deletes and many manifests is built once per
suite; neither measure changes it. In every run the floor is timed first and the engine
second, after one unrecorded warm-up of each. The catalog is taken out of both sides: the
table state is loaded once before timing and handed to the engine through a pinned
catalog, so both read the same manifests from the same store and nothing else differs.
"""

from __future__ import annotations

import dataclasses
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass

from pyiceberg.table.update import TableRequirement, TableUpdate

from bench.model import Layout, ModelEnv
from bench.raw import RawLog
from bench.suite import Options, SuiteOutput, bench_result, scratch, timed
from tidewater.core.errors import UsageError
from tidewater.core.protocols import ObjectStore, TableState
from tidewater.core.types import OpKind
from tidewater.engine import orphans, planner
from tidewater.engine.config import DAY_MS
from tidewater.engine.context import EngineContext
from tidewater.iceberg.metadata import MetadataReader
from tidewater.iceberg.reachability import reachable

FULL = Layout(partitions=8, files_per_partition=250, rows_per_file=20, delete_every=4, files_per_commit=25)
QUICK = Layout(partitions=2, files_per_partition=12, rows_per_file=20, delete_every=4, files_per_commit=6)
PLAN_TARGET = 1.5
ORPHAN_TARGET = 1.3
ORPHAN_FILES_FULL = 100
ORPHAN_FILES_QUICK = 3


@dataclass(frozen=True, slots=True)
class PinnedCatalog:
    """A read-only catalog that answers with a state loaded earlier."""

    state: TableState
    locations: Mapping[str, str]

    def load(self, identifier: str) -> TableState:
        del identifier
        return self.state

    def commit(
        self, identifier: str, requirements: Sequence[TableRequirement], updates: Sequence[TableUpdate]
    ) -> TableState:
        del requirements, updates
        raise UsageError(f"the pinned catalog is read-only; refused a commit to {identifier}")

    def table_locations(self) -> Mapping[str, str]:
        return self.locations


def pinned_context(env: ModelEnv, identifier: str) -> EngineContext:
    catalog = PinnedCatalog(env.state(identifier), dict(env.catalog.table_locations()))
    return dataclasses.replace(env.ctx(), catalog=catalog)


def read_all_manifests(state: TableState, store: ObjectStore) -> int:
    """The plan floor: fetch and decode the manifest list and every manifest. Returns the entry count."""
    snapshot = state.metadata.current_snapshot()
    if snapshot is None:
        return 0
    reader = MetadataReader(state.metadata, store)
    return sum(len(reader.entries(manifest)) for manifest in reader.manifest_list(snapshot))


def list_and_reach(state: TableState, store: ObjectStore) -> int:
    """The orphan scan floor: list the table location and read the reachable set."""
    prefix = state.metadata.location.rstrip("/") + "/"
    listed = sum(1 for _info in store.list(prefix))
    return listed + len(reachable(state, store).all_paths())


def _pairs(
    raw: RawLog, name: str, runs: int, floor: Callable[[], object], engine: Callable[[], object]
) -> tuple[list[float], list[float]]:
    """Warm both once, then time floor and engine ``runs`` times, floor first."""
    floor()
    engine()
    floors: list[float] = []
    engines: list[float] = []
    for number in range(runs):
        floor_s, _ = timed(floor)
        engine_s, _ = timed(engine)
        floors.append(floor_s)
        engines.append(engine_s)
        raw.add(name, number, floor_s=floor_s, engine_s=engine_s)
    return floors, engines


def _table(env: ModelEnv, options: Options) -> str:
    return env.build("meta", QUICK if options.quick else FULL)


def run_plan(options: Options, raw: RawLog) -> SuiteOutput:
    with scratch(options, "plan") as root, ModelEnv(root) as env:
        identifier = _table(env, options)
        ctx = pinned_context(env, identifier)
        state = ctx.catalog.load(identifier)
        view = env.view(identifier)
        plan = planner.plan(ctx, identifier, [OpKind.COMPACT])
        raw.add(
            "plan.table",
            0,
            data_files=len(view.data_files),
            delete_files=len(view.delete_files),
            manifests=len(view.manifests),
            planned_groups=len(plan.actions),
        )
        floors, engines = _pairs(
            raw,
            "plan.time",
            options.runs,
            lambda: read_all_manifests(state, env.store),
            lambda: planner.plan(ctx, identifier, [OpKind.COMPACT]),
        )
        label = (
            f"Plan time for compaction over {len(view.data_files)} data files in {len(view.manifests)} manifests; "
            "the floor reads and decodes every manifest and does nothing else"
        )
        return SuiteOutput(
            results=[bench_result("plan.time", label, "s", engines, floor=floors, target_ratio=PLAN_TARGET)]
        )


def run_orphans(options: Options, raw: RawLog) -> SuiteOutput:
    with scratch(options, "orphans") as root, ModelEnv(root) as env:
        identifier = _table(env, options)
        env.add_orphans(identifier, ORPHAN_FILES_QUICK if options.quick else ORPHAN_FILES_FULL)
        env.clock.advance(4 * DAY_MS)
        ctx = pinned_context(env, identifier)
        state = ctx.catalog.load(identifier)
        found = orphans.scan(ctx, identifier, orphans.list_storage(ctx, identifier))
        raw.add("orphans.table", 0, listed=found.listed, candidates=len(found.candidates), abort=found.abort_reason)
        floors, engines = _pairs(
            raw,
            "orphans.scan",
            options.runs,
            lambda: list_and_reach(state, env.store),
            lambda: orphans.scan(ctx, identifier, orphans.list_storage(ctx, identifier)),
        )
        label = (
            f"Orphan scan over {found.listed} listed objects ({len(found.candidates)} orphans found); "
            "the floor lists the prefix and reads the reachable set"
        )
        result = bench_result("orphans.scan", label, "s", engines, floor=floors, target_ratio=ORPHAN_TARGET)
        return SuiteOutput(results=[result])
