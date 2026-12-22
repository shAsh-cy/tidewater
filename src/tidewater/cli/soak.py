"""``tidewater soak``: run seeded schedules against the reference engine until a bound is reached."""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

from tidewater.cli.common import Subparsers, add_summary_argument, write_summary
from tidewater.core.errors import UsageError
from tidewater.core.outcome import EXIT_INVARIANT_VIOLATION, EXIT_OK
from tidewater.harness.soak import read_progress
from tidewater.harness.soak_workers import (
    MAX_MEMORY_MIB,
    SoakBounds,
    SoakDirectories,
    WorkersResult,
    run_bounded,
    sole_user,
)
from tidewater.report.build import timestamp
from tidewater.report.documents import write_document
from tidewater.store.clock import SystemClock


def register(subparsers: Subparsers) -> None:
    parser = subparsers.add_parser("soak", help="run seeded schedules until a step or time bound is reached")
    parser.add_argument("--max-steps", type=int, default=2_000, help="stop after this many steps in total")
    parser.add_argument("--max-seconds", type=float, default=60.0, help="stop after this much wall time")
    parser.add_argument("--workers", type=int, default=1, help="processes, each with its own seed range")
    parser.add_argument("--out", type=Path, default=Path("out/soak"), help="progress files, to go on from")
    parser.add_argument(
        "--failures", type=Path, help="where the warehouses of failing seeds are kept (default: failures under --out)"
    )
    parser.add_argument(
        "--max-memory", type=int, default=MAX_MEMORY_MIB, metavar="MIB", help="stop when a worker holds more than this"
    )
    parser.add_argument("--evidence", type=Path, default=Path("evidence"), help="evidence directory")
    parser.add_argument("--publish", action="store_true", help="write soak.json under the evidence directory")
    add_summary_argument(parser)
    parser.set_defaults(handler=run)


def recorded_steps(out: Path) -> int:
    return sum(record.steps for path in out.glob("worker-*/progress.jsonl") for record in read_progress(path))


def run(args: argparse.Namespace) -> int:
    directories = SoakDirectories(args.out, args.failures if args.failures is not None else args.out / "failures")
    bounds = SoakBounds(args.max_steps, args.max_seconds, args.workers, args.max_memory)
    with sole_user(args.out):
        before = recorded_steps(args.out)
        try:
            soak = run_bounded(bounds, directories)
        except UsageError:
            raise
        except BaseException:
            print(f"the soak did not end; its finished seeds are in {args.out}, to go on from", file=sys.stderr)
            raise
        return _report(args, soak, recorded_steps(args.out) - before)


def _report(args: argparse.Namespace, soak: WorkersResult, new_steps: int) -> int:
    """``new_steps``: a soak goes on from its progress files, so its document can hold steps of an earlier run."""
    document = soak.document(timestamp(SystemClock().now_ms()))
    print(
        f"{document['steps']} steps, {document['seeds']} seeds, {document['violations']} with a violation, "
        f"{soak.wall_seconds:.1f} s on {len(soak.results)} worker(s), stopped by {document['stopped_by']}"
    )
    for record in soak.failures:
        print(f"seed {record.seed} ({record.workload}) violated {', '.join(record.invariants)}: {record.kept}")
    write_summary(args.summary, {"new steps": new_steps})
    if args.publish and not new_steps:
        print(f"published nothing: no new step, the progress under {args.out} already reaches a bound")
    elif args.publish:
        print(f"wrote {write_document(args.evidence / 'soak.json', document)}")
    return EXIT_INVARIANT_VIOLATION if document["violations"] else EXIT_OK
