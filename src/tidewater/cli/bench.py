"""``tidewater bench``: run the benchmark suites that live in ``bench/`` of the repository."""

from __future__ import annotations

import argparse
import subprocess
import sys
from pathlib import Path

from tidewater.cli.common import Subparsers, add_summary_argument
from tidewater.core.errors import EnvironmentProblemError


def register(subparsers: Subparsers) -> None:
    parser = subparsers.add_parser("bench", help="run a benchmark suite (needs a repository checkout)")
    parser.add_argument("suite", help="suite name, or all")
    parser.add_argument("--runs", type=int, default=5, help="runs per benchmark (default 5)")
    parser.add_argument("--quick", action="store_true", help="one run on small tables; not for publishing")
    parser.add_argument("--evidence", type=Path, default=Path("evidence"), help="evidence directory")
    add_summary_argument(parser)
    parser.set_defaults(handler=run)


def bench_command(args: argparse.Namespace) -> list[str]:
    command = [sys.executable, "-m", "bench", str(args.suite), "--runs", str(args.runs)]
    command += ["--evidence", str(args.evidence)]
    if args.summary is not None:
        command += ["--summary", str(args.summary)]
    return [*command, "--quick"] if args.quick else command


def run(args: argparse.Namespace) -> int:
    if not Path("bench", "__main__.py").is_file():
        raise EnvironmentProblemError("bench/ not found: run this command from the root of a repository checkout")
    return subprocess.run(bench_command(args), check=False).returncode
