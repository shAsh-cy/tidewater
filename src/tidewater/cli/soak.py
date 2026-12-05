"""``tidewater soak``: run seeded schedules against the reference engine until a bound is reached."""

from __future__ import annotations

import argparse
import multiprocessing
import time
from concurrent.futures import ProcessPoolExecutor
from dataclasses import replace
from pathlib import Path

from tidewater.cli.common import Subparsers
from tidewater.cli.published import timestamp, write_document
from tidewater.core.errors import UsageError
from tidewater.core.outcome import EXIT_INVARIANT_VIOLATION, EXIT_OK
from tidewater.harness import documents
from tidewater.harness.reference import REFERENCE_SPEC
from tidewater.harness.run import load_factory
from tidewater.harness.soak import STOPPED_BY_STEPS, STOPPED_BY_TIME, SoakConfig, SoakResult, run_soak
from tidewater.store.clock import SystemClock

SEEDS_PER_WORKER = 10_000_000


def register(subparsers: Subparsers) -> None:
    parser = subparsers.add_parser("soak", help="run seeded schedules until a step or time bound is reached")
    parser.add_argument("--max-steps", type=int, default=2_000, help="stop after this many steps in total")
    parser.add_argument("--max-seconds", type=float, default=60.0, help="stop after this much wall time")
    parser.add_argument("--workers", type=int, default=1, help="processes, each with its own seed range")
    parser.add_argument("--out", type=Path, default=Path("out/soak"), help="progress files and kept failures")
    parser.add_argument("--evidence", type=Path, default=Path("evidence"), help="evidence directory")
    parser.add_argument("--publish", action="store_true", help="write soak.json under the evidence directory")
    parser.set_defaults(handler=run)


def worker_configs(max_steps: int, max_seconds: float, workers: int) -> list[SoakConfig]:
    if workers < 1 or max_steps < 1 or max_seconds <= 0:
        raise UsageError("--workers and --max-steps must be at least 1 and --max-seconds above 0")
    share = -(-max_steps // workers)
    base = SoakConfig(max_steps=share, max_seconds=max_seconds, cores=1)
    return [replace(base, first_seed=1 + index * SEEDS_PER_WORKER) for index in range(workers)]


def run_worker(config: SoakConfig, out: Path, index: int) -> SoakResult:
    engines = [load_factory(REFERENCE_SPEC), load_factory(REFERENCE_SPEC)]
    root = out / f"worker-{index}"
    return run_soak(engines, config, root / "work", root / "progress.jsonl", failures_dir=out / "failures")


def run_workers(configs: list[SoakConfig], out: Path) -> list[SoakResult]:
    """One worker runs in this process; more run in fresh processes, each on its own seed range."""
    if len(configs) == 1:
        return [run_worker(configs[0], out, 0)]
    with ProcessPoolExecutor(max_workers=len(configs), mp_context=multiprocessing.get_context("spawn")) as pool:
        futures = [pool.submit(run_worker, config, out, index) for index, config in enumerate(configs)]
        return [future.result() for future in futures]


def run(args: argparse.Namespace) -> int:
    configs = worker_configs(args.max_steps, args.max_seconds, args.workers)
    started = time.perf_counter_ns()
    results = run_workers(configs, args.out)
    wall_seconds = (time.perf_counter_ns() - started) / 1e9
    document = merged_document(results, wall_seconds, timestamp(SystemClock()))
    print(
        f"{document['steps']} steps, {document['seeds']} seeds, {document['violations']} with a violation, "
        f"{wall_seconds:.1f} s on {len(results)} worker(s), stopped by {document['stopped_by']}"
    )
    if args.publish:
        print(f"wrote {write_document(args.evidence / 'soak.json', document)}")
    return EXIT_INVARIANT_VIOLATION if document["violations"] else EXIT_OK


def merged_document(results: list[SoakResult], wall_seconds: float, generated_at: str) -> dict[str, object]:
    """One soak document for all workers: totals over workers, wall time, one core per worker."""
    reasons = {result.stopped_by for result in results}
    stopped_by = STOPPED_BY_STEPS if reasons == {STOPPED_BY_STEPS} else sorted(reasons - {STOPPED_BY_STEPS})[0]
    return documents.soak_document(
        steps=sum(result.steps for result in results),
        seeds=sum(len(result.records) for result in results),
        violations=sum(result.violations for result in results),
        seconds=wall_seconds,
        cores=len(results),
        workloads=results[0].workloads,
        stopped_by=stopped_by if stopped_by else STOPPED_BY_TIME,
        generated_at=generated_at,
    )
