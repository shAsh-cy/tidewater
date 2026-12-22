"""``tidewater check``: run the conformance scenarios and seeded schedules against an engine."""

from __future__ import annotations

import argparse
import multiprocessing
import os
import signal
import threading
from collections.abc import Iterator, Sequence
from concurrent.futures import ProcessPoolExecutor
from concurrent.futures.process import BrokenProcessPool
from contextlib import contextmanager
from dataclasses import replace
from pathlib import Path

from tidewater.cli.common import Subparsers, add_summary_argument, write_summary
from tidewater.core.errors import EnvironmentProblemError, UsageError
from tidewater.core.outcome import EXIT_INVARIANT_VIOLATION, EXIT_OK
from tidewater.harness import documents
from tidewater.harness.check import CheckOptions, CheckResult, run_check
from tidewater.harness.engine_check import EngineCheckOptions, EngineCheckResult, run_engine_check
from tidewater.harness.engine_world import ENGINES
from tidewater.harness.machine import MachineConfig, MachineResult, run_machine
from tidewater.harness.reference import REFERENCE_SPEC
from tidewater.harness.run import RunResult, load_factory, primary
from tidewater.harness.scenarios import DEFAULT_SCALE, PUBLISHED_SIZING, SCENARIOS, Sizing, scenario_named
from tidewater.report.build import timestamp
from tidewater.report.disclosure import PENDING_REASON, REFERENCE_ENGINE
from tidewater.report.documents import DISCLOSURES, write_document
from tidewater.store.clock import SystemClock

ALL_ENGINES = "all"


def register(subparsers: Subparsers) -> None:
    parser = subparsers.add_parser("check", help="run conformance scenarios and seeded schedules against an engine")
    parser.add_argument("--engine", default=REFERENCE_ENGINE, help="engine name, a comma-separated list, or all")
    parser.add_argument("--tier", choices=[documents.Tier.MODEL, documents.Tier.ENGINE], default=documents.Tier.MODEL)
    parser.add_argument("--scenario", action="append", metavar="NAME", help="scenario to run (repeatable; default all)")
    parser.add_argument("--seeds", type=int, default=0, help="seeded schedules to run after the scenarios (model tier)")
    parser.add_argument("--faults", action="store_true", help="inject faults in seeded schedules (model tier)")
    parser.add_argument("--out", type=Path, default=Path("out"), help="directory for reproductions and failures")
    parser.add_argument("--workers", type=int, default=1, help="processes that share the runs (model tier)")
    add_summary_argument(parser)
    parser.add_argument("--evidence", type=Path, default=Path("evidence"), help="evidence directory")
    parser.add_argument(
        "--disclosures",
        type=Path,
        default=DISCLOSURES,
        help="engine tier: directory for the full records of violations whose report is pending; not published",
    )
    parser.add_argument("--publish", action="store_true", help="write the results under the evidence directory")
    parser.add_argument("--scale", type=int, default=DEFAULT_SCALE, help="how many operations a scenario has")
    parser.add_argument("--row-factor", type=int, default=1, help="multiplies the rows of every append")
    parser.add_argument("--target-file-size", type=int, metavar="BYTES", help="target of the scenarios' compactions")
    parser.add_argument(
        "--published-size", action="store_true", help="the scale, row factor and target of the published runs"
    )
    parser.add_argument(
        "--machine", type=int, default=0, metavar="N", help="run N examples of the state machine (model tier)"
    )
    parser.add_argument(
        "--gate-reference-only",
        action="store_true",
        help="engine tier: exit non-zero only for a finding in the reference engine",
    )
    parser.set_defaults(handler=run)


def engine_names(text: str) -> tuple[str, ...]:
    if text == ALL_ENGINES:
        return tuple(ENGINES)
    names = tuple(name.strip() for name in text.split(",") if name.strip())
    unknown = [name for name in names if name not in ENGINES]
    if unknown or not names:
        raise UsageError(f"--engine takes all or a comma-separated list of {', '.join(ENGINES)}; got {text!r}")
    return names


def run(args: argparse.Namespace) -> int:
    names = engine_names(args.engine)
    scenarios = tuple(args.scenario) if args.scenario else None
    if args.seeds < 0:
        raise UsageError("--seeds must be 0 or more")
    if args.workers < 1:
        raise UsageError("--workers must be at least 1")
    if args.tier == documents.Tier.ENGINE:
        if args.workers > 1:
            raise UsageError("--workers is for the model tier; the engine tier runs in one process")
        return _engine_tier(args, names, scenarios)
    if names != (REFERENCE_ENGINE,):
        raise UsageError("the model tier runs the reference engine only; use --tier engine for other engines")
    return _model_tier(args, scenarios)


def sizing(args: argparse.Namespace) -> Sizing:
    if args.published_size:
        return PUBLISHED_SIZING
    return Sizing(args.scale, args.row_factor, args.target_file_size)


def _model_tier(args: argparse.Namespace, scenarios: tuple[str, ...] | None) -> int:
    size = sizing(args)
    options = CheckOptions(
        engine_specs=(REFERENCE_SPEC, REFERENCE_SPEC),
        out_dir=args.out,
        scale=size.scale,
        row_factor=size.row_factor,
        target_file_size_bytes=size.target_file_size_bytes,
        faults=args.faults,
    )
    result = check_in_processes(options, scenarios, args.seeds, args.workers)
    for line in model_lines(result):
        print(line)
    write_summary(args.summary, model_summary(result))
    if args.publish:
        for name, document in result.scenario_documents().items():
            print(f"wrote {write_document(args.evidence / 'scenarios' / f'{name}.json', document)}")
    if args.machine > 0 and result.exit_code == EXIT_OK:
        return _machine(args.machine)
    return result.exit_code


def _check(scenarios: Sequence[str] | None, seeds: int, options: CheckOptions) -> CheckResult:
    return run_check(None, scenarios, seeds, documents.Tier.MODEL, options=options)


def _end_with_parent() -> None:
    parent = multiprocessing.parent_process()
    if parent is not None:
        parent.join()
    os._exit(1)


def _start_worker() -> None:
    """Leave Ctrl-C to the parent, which ends the workers, and end when the parent is gone.

    A worker would take Ctrl-C for the end of one run and begin the next. A parent that ends by
    a signal tells its workers nothing, and they would wait for their next run forever.
    """
    signal.signal(signal.SIGINT, signal.SIG_IGN)
    threading.Thread(target=_end_with_parent, daemon=True).start()


@contextmanager
def _worker_pool(workers: int) -> Iterator[ProcessPoolExecutor]:
    """Fresh processes that end at once, in the middle of a run too, when the block fails."""
    context = multiprocessing.get_context("spawn")
    with ProcessPoolExecutor(workers, mp_context=context, initializer=_start_worker) as pool:
        try:
            yield pool
        except BaseException as error:
            for worker in multiprocessing.active_children():
                worker.terminate()
            if isinstance(error, BrokenProcessPool):
                raise EnvironmentProblemError(
                    "a worker process ended before its run did, killed or out of memory; there is no result"
                ) from error
            raise


def check_in_processes(options: CheckOptions, scenarios: Sequence[str] | None, seeds: int, workers: int) -> CheckResult:
    """One check whose runs are shared by ``workers`` fresh processes.

    Every run is a check of its own in the process that is free next. A run depends on its
    seed and its profile only, and the results are put together in the order of one process.
    """
    if workers == 1:
        return _check(scenarios, seeds, options)
    names = [scenario.name for scenario in SCENARIOS] if scenarios is None else scenarios
    seeded = [
        replace(
            options,
            first_seed=options.first_seed + offset,
            profiles=(options.profiles[offset % len(options.profiles)],),
        )
        for offset in range(seeds)
    ]
    with _worker_pool(workers) as pool:
        futures = [pool.submit(_check, (name,), 0, options) for name in names]
        futures += [pool.submit(_check, (), 1, one) for one in seeded]
        parts = [future.result() for future in futures]
    return replace(
        parts[0],
        # The scenario itself, not the copy from the other process: a check tells them apart by identity.
        scenarios=[replace(run, scenario=scenario_named(run.name)) for part in parts for run in part.scenarios],
        seeded=[run for part in parts for run in part.seeded],
    )


def _machine(examples: int) -> int:
    """The Hypothesis state machine against the reference engine, ``examples`` examples."""
    engines = [load_factory(REFERENCE_SPEC), load_factory(REFERENCE_SPEC)]
    result = run_machine(engines, MachineConfig(max_examples=examples))
    for line in machine_lines(result):
        print(line)
    return EXIT_OK if result.failure is None else EXIT_INVARIANT_VIOLATION


def machine_lines(result: MachineResult) -> list[str]:
    if result.failure is None:
        return [f"  state machine: {result.examples} example(s), pass"]
    violation = primary(result.failure.violations)
    told = f"{violation.invariant}: {violation.summary}" if violation is not None else "unknown"
    return [
        f"  state machine: VIOLATION {told}",
        f"    {len(result.failure.ops)} operation(s) after shrinking",
    ]


def model_summary(result: CheckResult) -> dict[str, int]:
    return {
        "runs": len(result.scenarios) + len(result.seeded),
        "scenarios": len(result.scenarios),
        "seeded schedules": len(result.seeded),
        "runs with a violation": len(result.failures),
    }


def engine_summary(result: EngineCheckResult) -> dict[str, int]:
    not_run = sum(cell.status == documents.CellStatus.NOT_RUN for cell in result.cells)
    return {"cells run": len(result.cells) - not_run, "cells not run": not_run}


def _notes(result: RunResult | None) -> list[str]:
    """What a run saw and did not judge, so that it does not look like one in which all was judged."""
    return [f"    note: {text}" for text in result.observations] if result is not None else []


def model_lines(result: CheckResult) -> list[str]:
    lines = [f"engine {result.engine} {result.engine_version}, tier {result.tier}"]
    for checked in (*result.scenarios, *result.seeded):
        violation = checked.result.violation
        verdict = "pass" if violation is None else f"VIOLATION {violation.invariant}: {violation.summary}"
        if checked.missing:
            verdict = f"NOT EXERCISED, the subject did not occur: {', '.join(checked.missing)}"
        lines.append(f"  {checked.name}: {len(checked.result.steps)} steps, {verdict}")
        lines += _notes(checked.result)
        if checked.repro_dir is not None:
            lines.append(f"    reproduction: {checked.repro_dir}")
    lines.append(f"{len(result.failures)} of {len(result.scenarios) + len(result.seeded)} runs violated an invariant")
    if result.not_exercised:
        lines.append(f"{len(result.not_exercised)} scenario(s) did not exercise their subject")
    return lines


def _engine_tier(args: argparse.Namespace, names: tuple[str, ...], scenarios: tuple[str, ...] | None) -> int:
    size = sizing(args)
    options = EngineCheckOptions(
        engines=names,
        scenarios=scenarios,
        scale=size.scale,
        row_factor=size.row_factor,
        target_file_size_bytes=size.target_file_size_bytes,
    )
    result = run_engine_check(options)
    for line in engine_lines(result):
        print(line)
    write_summary(args.summary, engine_summary(result))
    if args.publish:
        print(f"wrote {result.publish(args.evidence, args.disclosures, timestamp(SystemClock().now_ms()))}")
    else:
        result.keep_withheld(args.disclosures)
    if any(result.pending(cell) for cell in result.cells):
        print(f"details of pending violations are under {args.disclosures}")
    return result.gate_exit_code(reference_only=args.gate_reference_only)


def engine_lines(result: EngineCheckResult) -> list[str]:
    lines = []
    for cell in result.cells:
        pending = result.pending(cell)
        reason = PENDING_REASON if pending else cell.reason
        lines.append(f"  {cell.engine} / {cell.scenario.name}: {cell.status} ({reason})")
        if not pending:
            lines += _notes(cell.result)
    lines.append(f"{len(result.findings)} of {len(result.cells)} cells are findings")
    for status in (documents.CellStatus.OBSERVED, documents.CellStatus.NOT_EXERCISED):
        count = sum(1 for cell in result.cells if cell.status == status)
        if count:
            lines.append(f"{count} of {len(result.cells)} cells are {status}, which is not a pass")
    return lines
