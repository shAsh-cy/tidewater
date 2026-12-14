"""Suite ``rewrite``: time and requests of one rewrite group against measured floors.

Per run a fresh table is built twice, once without deletes and once with every tenth row
deleted by a position delete file. The floor is measured first, on the same input files:
DuckDB's ``COPY (SELECT * FROM read_parquet([...])) TO ...`` with the same codec and no
deletes. Then the engine compacts the table. The rewrite time is the wall time of the
group's READ and WRITE phases; planning, validation and the commit are reported as stages
and are not part of the ratio, because the floor does none of them.
"""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import duckdb

from bench.model import Layout, ModelEnv
from bench.raw import RawLog
from bench.suite import Options, SuiteOutput, bench_result, median_by_key, scratch, timed
from tidewater.adapters.duck import sql_literal
from tidewater.core.errors import EnvironmentProblemError
from tidewater.core.outcome import Outcome, OutcomeKind
from tidewater.core.plan import Requests
from tidewater.core.protocols import MaintenanceRun, Stage, StoreOp
from tidewater.core.types import OpKind, Phase, TableView
from tidewater.core.units import MIB
from tidewater.engine.engine import start_run
from tidewater.iceberg.datafile import DEFAULT_COMPRESSION
from tidewater.meter.cost import CompactionShape, CostModel, minimum_requests
from tidewater.meter.prices import PriceTable
from tidewater.store.local import local_fs_path

FULL = Layout(partitions=1, files_per_partition=48, rows_per_file=25_000)
QUICK = Layout(partitions=1, files_per_partition=6, rows_per_file=2_000)
DELETE_EVERY = 10
TARGET_FILE_BYTES = 256 * MIB
"""Larger than the input, so the group becomes one output file, as the floor's does."""
TIME_TARGET = 1.3
REQUEST_TARGET = 1.5
MERGED_STAGES = "decode, delete application and encode run in one streaming loop and are one stage"


class BenchmarkFailedError(EnvironmentProblemError):
    """A benchmark step did not do what it measures, so there is nothing to publish for it."""


def layout_for(options: Options, *, deletes: bool) -> Layout:
    base = QUICK if options.quick else FULL
    return Layout(base.partitions, base.files_per_partition, base.rows_per_file, DELETE_EVERY if deletes else 0)


def floor_copy_seconds(paths: list[str], output: Path) -> float:
    """Seconds DuckDB takes to copy the parquet files at ``paths`` into one zstd parquet file."""
    listed = ", ".join(sql_literal(local_fs_path(path)) for path in paths)
    statement = (
        f"COPY (SELECT * FROM read_parquet([{listed}])) TO {sql_literal(str(output))} "
        f"(FORMAT parquet, COMPRESSION {DEFAULT_COMPRESSION})"
    )
    connection = duckdb.connect()
    try:
        seconds, _ = timed(lambda: connection.execute(statement))
    finally:
        connection.close()
    return seconds


def run_phases(run: MaintenanceRun) -> tuple[dict[Phase, float], Outcome]:
    """Step the run to its end and return the seconds spent in each phase."""
    seconds = dict.fromkeys(Phase, 0.0)
    while True:
        elapsed, phase = timed(run.step)
        if phase is None:
            return seconds, run.outcome()
        seconds[phase] += elapsed


def stage_seconds(env: ModelEnv, phases: Mapping[Phase, float], operation: str) -> dict[str, float]:
    """Seconds by stage of one compaction, from the phases and the meter.

    ``read`` is the latency of the GET requests of the READ and WRITE phases (input and
    delete files), ``upload`` the latency of the PUT requests of the WRITE phase, and
    ``decode_delete_encode`` what remains of those two phases. The meter's ``manifest``
    stage covers validation and manifest writing; the validation phase is subtracted to
    leave ``manifest_write``, which is in turn subtracted from the COMMIT phase.
    """
    events = env.meter.events(operation=operation)
    in_rewrite = (Stage.READ, Stage.WRITE)
    get_s = sum(e.latency_ns for e in events if e.stage in in_rewrite and e.op is StoreOp.GET) / 1e9
    put_s = sum(e.latency_ns for e in events if e.stage is Stage.WRITE and e.op is StoreOp.PUT) / 1e9
    manifest_wall = env.meter.wall_ms_by_stage(operation=operation).get(Stage.MANIFEST.value, 0.0) / 1000
    manifest_write = max(0.0, manifest_wall - phases[Phase.VALIDATE])
    return {
        "plan": phases[Phase.PLAN],
        "read": get_s,
        "decode_delete_encode": max(0.0, phases[Phase.READ] + phases[Phase.WRITE] - get_s - put_s),
        "upload": put_s,
        "validate": phases[Phase.VALIDATE],
        "manifest_write": manifest_write,
        "commit": max(0.0, phases[Phase.COMMIT] - manifest_write),
        "cleanup": phases[Phase.CLEANUP],
    }


def group_minimum(prices: PriceTable, model: CostModel, before: TableView, outcome: Outcome) -> Requests:
    """The computed minimum for the committed groups: one shape per group, summed."""
    total = Requests()
    data = before.data_by_path()
    deletes = {file.path: file for file in before.delete_files}
    for group in outcome.groups:
        inputs = [data[path] for path in group.files_removed if path in data]
        removed_deletes = [deletes[path] for path in group.files_removed if path in deletes]
        shape = CompactionShape(
            input_files=len(inputs),
            input_bytes=sum(file.size_bytes for file in inputs),
            delete_files=len(removed_deletes),
            delete_bytes=sum(file.size_bytes for file in removed_deletes),
            output_files=len(group.files_added),
            output_bytes=0,
            manifests_read=1,
            manifests_written=1,
        )
        total = total.plus(minimum_requests(shape, prices, model))
    return total


@dataclass(frozen=True, slots=True)
class Sample:
    """One run of one variant."""

    floor_s: float
    rewrite_s: float
    stages: dict[str, float]
    measured: Requests
    minimum: Requests

    @property
    def charged(self) -> int:
        return self.measured.class_a + self.measured.class_b

    @property
    def minimum_charged(self) -> int:
        return self.minimum.class_a + self.minimum.class_b


def measure(root: Path, layout: Layout) -> Sample:
    """Build the table, time the floor on its files, then time the engine's rewrite of them."""
    with ModelEnv(root) as env:
        identifier = env.build("rewrite", layout)
        before = env.view(identifier)
        paths = [file.path for file in before.data_files]
        floor_s = floor_copy_seconds(paths, root / "floor.parquet")
        env.meter.reset()
        ctx = env.ctx(target_file_size_bytes=TARGET_FILE_BYTES)
        phases, outcome = run_phases(start_run(ctx, identifier, OpKind.COMPACT))
        if outcome.kind is not OutcomeKind.COMMITTED or len(outcome.groups) != 1:
            raise BenchmarkFailedError(f"the rewrite did not commit as one group: {outcome.reason}")
        return Sample(
            floor_s=floor_s,
            rewrite_s=phases[Phase.READ] + phases[Phase.WRITE],
            stages=stage_seconds(env, phases, OpKind.COMPACT.value),
            measured=env.meter.requests(env.prices[0], operation=OpKind.COMPACT.value),
            minimum=group_minimum(env.prices[0], env.cost_model, before, outcome),
        )


def _record(raw: RawLog, name: str, run: int, sample: Sample) -> None:
    raw.add(
        name,
        run,
        floor_s=sample.floor_s,
        rewrite_s=sample.rewrite_s,
        stages=sample.stages,
        measured=sample.measured.to_dict(),
        minimum=sample.minimum.to_dict(),
    )


def _results(variant: str, title: str, samples: list[Sample], time_target: float | None) -> list[dict[str, Any]]:
    stages = median_by_key([sample.stages for sample in samples])
    return [
        bench_result(
            f"rewrite.{variant}",
            f"Rewrite time per group, {title} ({MERGED_STAGES})",
            "s",
            [sample.rewrite_s for sample in samples],
            floor=[sample.floor_s for sample in samples],
            target_ratio=time_target,
            stages=stages,
        ),
        bench_result(
            f"rewrite.requests_{variant}",
            f"Class A plus Class B requests per compaction, {title}; the floor is the computed minimum",
            "requests",
            [float(sample.charged) for sample in samples],
            floor=[float(sample.minimum_charged) for sample in samples],
            target_ratio=REQUEST_TARGET,
        ),
    ]


def run(options: Options, raw: RawLog) -> SuiteOutput:
    variants = (
        ("no_deletes", "no deletes", False, TIME_TARGET),
        ("with_deletes", "every tenth row deleted; the floor copies the same files without deletes", True, None),
    )
    samples: dict[str, list[Sample]] = {name: [] for name, _title, _deletes, _target in variants}
    for number in range(options.runs):
        for name, _title, deletes, _target in variants:
            with scratch(options, f"rewrite-{name}-{number}") as root:
                sample = measure(root, layout_for(options, deletes=deletes))
            samples[name].append(sample)
            _record(raw, f"rewrite.{name}", number, sample)
    output = SuiteOutput()
    for name, title, _deletes, target in variants:
        output.results.extend(_results(name, title, samples[name], target))
    return output
