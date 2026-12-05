"""``tidewater mutants``: measure how often the harness detects each injected bug."""

from __future__ import annotations

import argparse
from pathlib import Path

from tidewater.cli.common import Subparsers
from tidewater.cli.published import timestamp
from tidewater.core.errors import UsageError
from tidewater.harness.mutants import MutantOptions, MutantsResult, run_mutants
from tidewater.store.clock import SystemClock


def register(subparsers: Subparsers) -> None:
    defaults = MutantOptions()
    parser = subparsers.add_parser("mutants", help="run searches against copies of the package with injected bugs")
    parser.add_argument("--searches", type=int, default=defaults.searches, help="searches per mutant")
    parser.add_argument("--steps", type=int, default=defaults.budget_steps, help="step budget of one search")
    parser.add_argument("--only", metavar="IDS", help="comma-separated mutant ids; needs --no-publish")
    parser.add_argument("--workers", type=int, default=defaults.workers, help="searches run at the same time")
    parser.add_argument("--evidence", type=Path, default=Path("evidence"), help="evidence directory")
    parser.add_argument("--no-publish", action="store_true", help="print the table only")
    parser.set_defaults(handler=run)


def options_from(args: argparse.Namespace) -> MutantOptions:
    only = tuple(name.strip() for name in args.only.split(",") if name.strip()) if args.only else None
    if only is not None and not args.no_publish:
        raise UsageError("--only measures part of the set; add --no-publish so the published table stays complete")
    return MutantOptions(searches=args.searches, budget_steps=args.steps, only=only, workers=args.workers)


def run(args: argparse.Namespace) -> int:
    result = run_mutants(options_from(args))
    print(result.markdown(), end="")
    print(summary_line(result))
    if not args.no_publish:
        print(f"wrote {result.publish(args.evidence, timestamp(SystemClock()))}")
    return result.exit_code


def summary_line(result: MutantsResult) -> str:
    missed = ", ".join(outcome.spec.id for outcome in result.missed) or "none"
    return f"not detected in any search: {missed}; wall time {result.wall_seconds:.1f} s"
