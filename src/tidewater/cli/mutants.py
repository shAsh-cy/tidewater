"""``tidewater mutants``: measure how often the harness detects each injected bug."""

from __future__ import annotations

import argparse
from pathlib import Path

from tidewater.cli.common import Subparsers, add_summary_argument, write_summary
from tidewater.core.errors import UsageError
from tidewater.harness.mutants import QUICK_SEEDS, STATUS_RAN, MutantOptions, MutantsResult, run_mutants
from tidewater.report.build import timestamp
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
    parser.add_argument(
        "--quick",
        action="store_true",
        help="the quick set: reliably detected mutants on seeds measured to detect them; never published",
    )
    add_summary_argument(parser)
    parser.set_defaults(handler=run)


def options_from(args: argparse.Namespace) -> MutantOptions:
    if args.quick:
        return quick_options(args)
    only = tuple(name.strip() for name in args.only.split(",") if name.strip()) if args.only else None
    if only is not None and not args.no_publish:
        raise UsageError("--only measures part of the set; add --no-publish so the published table stays complete")
    return MutantOptions(searches=args.searches, budget_steps=args.steps, only=only, workers=args.workers)


def quick_options(args: argparse.Namespace) -> MutantOptions:
    """The quick set on its pinned seeds. A mutant of the set that no pinned seed detects fails the run."""
    if args.only:
        raise UsageError("--quick names its own mutants; do not combine it with --only")
    searches = max(len(seeds) for _name, seeds in QUICK_SEEDS)
    names = tuple(name for name, _seeds in QUICK_SEEDS)
    return MutantOptions(
        searches=searches, budget_steps=args.steps, only=names, workers=args.workers, pinned=QUICK_SEEDS
    )


def run(args: argparse.Namespace) -> int:
    result = run_mutants(options_from(args))
    print(result.markdown(), end="")
    print(summary_line(result))
    write_summary(args.summary, counts(result))
    if not args.no_publish and not args.quick:
        print(f"wrote {result.publish(args.evidence, timestamp(SystemClock().now_ms()))}")
    return result.exit_code


def counts(result: MutantsResult) -> dict[str, int]:
    ran = sum(outcome.status == STATUS_RAN for outcome in result.mutants)
    return {
        "searches": sum(len(outcome.records) for outcome in result.mutants),
        "mutants run": ran,
        "mutants not run": len(result.mutants) - ran,
    }


def summary_line(result: MutantsResult) -> str:
    missed = ", ".join(outcome.spec.id for outcome in result.missed) or "none"
    below = ", ".join(outcome.spec.id for outcome in result.below_minimum) or "none"
    control = len(result.control_violations)
    return (
        f"not detected in any search: {missed}; below the required minimum (exit 1): {below}; "
        f"control searches with a violation (exit 10): {control}; wall time {result.wall_seconds:.1f} s"
    )
