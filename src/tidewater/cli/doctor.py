"""``tidewater doctor``: environment versions, PyIceberg private-API probes, audit chains."""

from __future__ import annotations

import argparse
import platform
from importlib import metadata
from pathlib import Path

import tidewater
from tidewater.cli.common import Subparsers
from tidewater.cli.wiring import audit_directory
from tidewater.core.outcome import EXIT_ENVIRONMENT, EXIT_OK
from tidewater.engine.audit import tables_in, verify
from tidewater.iceberg import compat

_PACKAGES = ("pyiceberg", "duckdb", "pyarrow")


def register(subparsers: Subparsers) -> None:
    parser = subparsers.add_parser("doctor", help="check the environment and the PyIceberg private-API probes")
    parser.add_argument("--verify-audit", action="store_true", help="also verify every audit log chain")
    parser.add_argument("--audit-dir", type=Path, default=None, help="audit directory (default: the state directory)")
    parser.set_defaults(handler=run)


def audit_problems(directory: Path) -> list[str]:
    return [problem for table in tables_in(directory) for problem in verify(directory, table)]


def run(args: argparse.Namespace) -> int:
    print(f"tidewater {tidewater.__version__}")
    print(f"python {platform.python_version()}")
    for package in _PACKAGES:
        print(f"{package} {metadata.version(package)}")
    failed = 0
    for probe in compat.run_probes():
        print(f"probe {probe.name}: {'ok' if probe.ok else 'FAILED'}: {probe.detail}")
        failed += 0 if probe.ok else 1
    if args.verify_audit:
        directory = args.audit_dir if args.audit_dir is not None else audit_directory()
        problems = audit_problems(directory)
        print(f"audit {directory}: {len(tables_in(directory))} log(s), {len(problems)} problem(s)")
        for problem in problems:
            print(f"audit problem: {problem}")
        failed += len(problems)
    return EXIT_ENVIRONMENT if failed else EXIT_OK
