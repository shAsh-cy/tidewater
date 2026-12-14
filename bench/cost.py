"""Suite ``cost``: predicted against measured requests for every maintenance operation, model tier.

One fragmented table with position deletes, a dangling delete file and a few orphan files
goes through compaction, dangling-delete removal, snapshot expiry with cleanup and orphan
cleanup, in that order. Before each operation the planner's estimate is taken from a plan
priced with the cost model; the operation then applies that plan and the meter's requests
are the measurement. Request counts in the model tier do not vary between runs, so the
scenario runs once whatever ``--runs`` says.
"""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from bench.costdoc import OperationEntry, combined_payback, predicted_requests
from bench.model import Layout, ModelEnv, day_of
from bench.raw import RawLog
from bench.rewrite import BenchmarkFailedError, group_minimum
from bench.suite import Options, SuiteOutput, scratch
from tidewater.core.outcome import Outcome, OutcomeKind
from tidewater.core.plan import Requests
from tidewater.core.protocols import drive
from tidewater.core.types import OpKind, TableView
from tidewater.core.units import DAY_MS
from tidewater.engine import planner
from tidewater.engine.engine import start_run
from tidewater.engine.planfile import OP_ORDER
from tidewater.iceberg.reachability import reachable
from tidewater.meter.cost import DanglingShape, ExpireShape, OrphanShape, minimum_requests
from tidewater.meter.meter import requests_from_events

SCENARIO = "fragmented-deletes"
FULL = Layout(partitions=4, files_per_partition=40, rows_per_file=2_000, delete_every=5, files_per_commit=10)
QUICK = Layout(partitions=2, files_per_partition=6, rows_per_file=200, delete_every=5, files_per_commit=3)
ORPHAN_FILES = 5
DANGLING_SOURCE_FILES = 3
LABELS: Mapping[OpKind, str] = {
    OpKind.COMPACT: "Compaction of every partition",
    OpKind.DANGLING: "Dangling-delete removal",
    OpKind.EXPIRE: "Snapshot expiry with file cleanup",
    OpKind.ORPHANS: "Orphan cleanup",
}
OPTIONS: Mapping[OpKind, Mapping[str, Any]] = {
    OpKind.COMPACT: {},
    OpKind.DANGLING: {},
    OpKind.EXPIRE: {"older_than_ms": DAY_MS, "retain_last": 1, "allow_delete": True},
    OpKind.ORPHANS: {"allow_delete": True, "max_delete_fraction": 0.9},
}


def build_scenario(env: ModelEnv, layout: Layout) -> str:
    """The table, plus one partition whose data files were dropped while their delete file stayed."""
    identifier = env.build("cost", layout)
    day = day_of(layout.partitions)
    first_key = 10_000_000
    tables = [
        env.rows(day, first_key + number * layout.rows_per_file, layout.rows_per_file)
        for number in range(DANGLING_SOURCE_FILES)
    ]
    env.append_files(identifier, day, tables)
    doomed = [file for file in env.view(identifier).data_files if file.partition_path.endswith(day.isoformat())]
    env.delete_every(identifier, doomed, 2)
    env.remove_files(identifier, [file.path for file in doomed])
    env.add_orphans(identifier, ORPHAN_FILES)
    return identifier


@dataclass(frozen=True, slots=True)
class Before:
    """What the table held before an operation ran; the inputs of its computed minimum."""

    view: TableView
    manifest_lists: int
    manifests: int
    listed: int


def observe(env: ModelEnv, identifier: str) -> Before:
    state = env.state(identifier)
    reach = reachable(state, env.virtual)
    listed = sum(1 for _info in env.virtual.list(state.metadata.location.rstrip("/") + "/"))
    return Before(env.view(identifier), len(reach.manifest_lists), len(reach.manifests), listed)


def metadata_minimum(env: ModelEnv, op: OpKind, before: Before, outcome: Outcome) -> Requests:
    """The computed minimum for a metadata operation, from the table as it was before the run."""
    r2 = env.prices[0]
    deleted = len(outcome.files_deleted)
    if op is OpKind.DANGLING:
        dangling = DanglingShape(manifests_read=len(before.view.manifests), manifests_written=1)
        return minimum_requests(dangling, r2, env.cost_model)
    if op is OpKind.EXPIRE:
        expire = ExpireShape(before.manifest_lists, before.manifests, deleted)
        return minimum_requests(expire, r2, env.cost_model)
    orphan = OrphanShape(before.listed, before.manifests, deleted, manifest_lists_read=before.manifest_lists)
    return minimum_requests(orphan, r2, env.cost_model)


def measure_operation(env: ModelEnv, identifier: str, op: OpKind) -> dict[str, Any]:
    """Plan ``op``, apply the plan, and return the ``CostOperation`` entry."""
    ctx = env.ctx(**OPTIONS[op])
    before = observe(env, identifier)
    plan = planner.plan(ctx, identifier, [op])
    if not plan.actions:
        raise BenchmarkFailedError(f"the scenario gave {op.value} nothing to do")
    mark = env.meter.mark()
    outcome = drive(start_run(ctx, identifier, op, planned=plan))
    measured = requests_from_events(env.meter.events_since(mark), env.prices[0])
    if outcome.kind is not OutcomeKind.COMMITTED:
        raise BenchmarkFailedError(f"{op.value} did not commit: {outcome.kind.value}: {outcome.reason}")
    if op is OpKind.COMPACT:
        minimum = group_minimum(env.prices[0], env.cost_model, before.view, outcome)
        payback = combined_payback(plan.actions, env.prices[0].id)
    else:
        minimum = metadata_minimum(env, op, before, outcome)
        payback = None
    return OperationEntry(
        id=f"model.{op.value}",
        label=LABELS[op],
        op=op.value,
        scenario=SCENARIO,
        tier="model",
        predicted=predicted_requests(plan.actions),
        measured=measured,
        minimum=minimum,
        payback_reads=payback,
    ).to_dict()


def run_scenario(root: Path, layout: Layout) -> list[dict[str, Any]]:
    with ModelEnv(root) as env:
        identifier = build_scenario(env, layout)
        entries = []
        for op in OP_ORDER:
            if op is OpKind.EXPIRE:
                env.clock.advance(6 * DAY_MS)
            entries.append(measure_operation(env, identifier, op))
        return entries


def run(options: Options, raw: RawLog) -> SuiteOutput:
    with scratch(options, "cost") as root:
        entries = run_scenario(root, QUICK if options.quick else FULL)
    for entry in entries:
        raw.add("cost.operation", 0, **entry)
    return SuiteOutput(operations=entries)
