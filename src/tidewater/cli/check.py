"""``tidewater check``: run the conformance scenarios and seeded schedules against an engine."""

from __future__ import annotations

import argparse
from pathlib import Path

from tidewater.cli.common import Subparsers
from tidewater.cli.published import timestamp, write_document
from tidewater.core.errors import UsageError
from tidewater.harness import documents
from tidewater.harness.check import CheckOptions, CheckResult, run_check
from tidewater.harness.engine_check import EngineCheckOptions, EngineCheckResult, run_engine_check
from tidewater.harness.engine_world import ENGINES
from tidewater.harness.reference import REFERENCE_SPEC
from tidewater.store.clock import SystemClock

REFERENCE_ENGINE = "tidewater"
ALL_ENGINES = "all"


def register(subparsers: Subparsers) -> None:
    parser = subparsers.add_parser("check", help="run conformance scenarios and seeded schedules against an engine")
    parser.add_argument("--engine", default=REFERENCE_ENGINE, help="engine name, a comma-separated list, or all")
    parser.add_argument("--tier", choices=[documents.TIER_MODEL, documents.TIER_ENGINE], default=documents.TIER_MODEL)
    parser.add_argument("--scenario", action="append", metavar="NAME", help="scenario to run (repeatable; default all)")
    parser.add_argument("--seeds", type=int, default=0, help="seeded schedules to run after the scenarios (model tier)")
    parser.add_argument("--faults", action="store_true", help="inject faults in seeded schedules (model tier)")
    parser.add_argument("--out", type=Path, default=Path("out"), help="directory for reproductions and failures")
    parser.add_argument("--evidence", type=Path, default=Path("evidence"), help="evidence directory")
    parser.add_argument("--publish", action="store_true", help="write the results under the evidence directory")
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
    if args.tier == documents.TIER_ENGINE:
        return _engine_tier(args, names, scenarios)
    if names != (REFERENCE_ENGINE,):
        raise UsageError("the model tier runs the reference engine only; use --tier engine for other engines")
    return _model_tier(args, scenarios)


def _model_tier(args: argparse.Namespace, scenarios: tuple[str, ...] | None) -> int:
    options = CheckOptions(engine_specs=(REFERENCE_SPEC, REFERENCE_SPEC), out_dir=args.out)
    result = run_check(None, scenarios, args.seeds, documents.TIER_MODEL, args.faults, options=options)
    for line in model_lines(result):
        print(line)
    if args.publish:
        for name, document in result.scenario_documents().items():
            print(f"wrote {write_document(args.evidence / 'scenarios' / f'{name}.json', document)}")
    return result.exit_code


def model_lines(result: CheckResult) -> list[str]:
    lines = [f"engine {result.engine} {result.engine_version}, tier {result.tier}"]
    for checked in (*result.scenarios, *result.seeded):
        violation = checked.result.violation
        verdict = "pass" if violation is None else f"VIOLATION {violation.invariant}: {violation.summary}"
        lines.append(f"  {checked.name}: {len(checked.result.steps)} steps, {verdict}")
        if checked.repro_dir is not None:
            lines.append(f"    reproduction: {checked.repro_dir}")
    lines.append(f"{len(result.failures)} of {len(result.scenarios) + len(result.seeded)} runs violated an invariant")
    return lines


def _engine_tier(args: argparse.Namespace, names: tuple[str, ...], scenarios: tuple[str, ...] | None) -> int:
    result = run_engine_check(EngineCheckOptions(engines=names, scenarios=scenarios))
    for line in engine_lines(result):
        print(line)
    if args.publish:
        print(f"wrote {result.publish(args.evidence, timestamp(SystemClock()))}")
    return result.exit_code


def engine_lines(result: EngineCheckResult) -> list[str]:
    lines = [f"  {cell.engine} / {cell.scenario.name}: {cell.status} ({cell.reason})" for cell in result.cells]
    lines.append(f"{len(result.findings)} of {len(result.cells)} cells are findings")
    return lines
