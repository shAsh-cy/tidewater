"""``tidewater doctor``: versions, PyIceberg private-API probes, Spark, download checksums, audit chains."""

from __future__ import annotations

import argparse
import platform
from importlib import metadata
from pathlib import Path

import tidewater
from tidewater.adapters.spark import SparkInstallation
from tidewater.cli.common import Subparsers
from tidewater.cli.wiring import audit_directory
from tidewater.core.errors import EnvironmentProblemError
from tidewater.core.outcome import EXIT_ENVIRONMENT, EXIT_OK
from tidewater.engine.audit import head, tables_in, verify
from tidewater.iceberg import compat
from tidewater.stack.checksums import Status, check_all, default_checksums_file, default_download_directories

_PACKAGES = ("pyiceberg", "duckdb", "pyarrow")


def register(subparsers: Subparsers) -> None:
    parser = subparsers.add_parser("doctor", help="check the environment and the PyIceberg private-API probes")
    parser.add_argument("--verify-audit", action="store_true", help="also verify every audit log chain")
    parser.add_argument("--audit-dir", type=Path, default=None, help="audit directory (default: the state directory)")
    parser.add_argument(
        "--checksums", type=Path, default=None, help="checksums file (default: tools/checksums.txt of the checkout)"
    )
    parser.add_argument(
        "--downloads",
        type=Path,
        action="append",
        default=None,
        metavar="DIR",
        help="directory that holds downloaded archives (repeatable; default: ~/.local/opt and the download caches)",
    )
    parser.set_defaults(handler=run)


def audit_problems(directory: Path) -> list[str]:
    return [problem for table in tables_in(directory) for problem in verify(directory, table)]


def audit_head_line(directory: Path, table: str) -> str:
    """The head of a table's audit chain, in the form ``tidewater apply`` prints after a run.

    The chain has no key, so a rewritten or shortened log verifies. It differs from the log
    the run left exactly when this line differs from the one printed then.
    """
    newest = head(directory, table)
    return f"audit head {table}: line {newest.seq}, sha256 {newest.sha256}"


def spark_line() -> str:
    """Whether the optional Spark reader and baseline can be used. Its absence is no failure."""
    try:
        return f"spark (optional): installed in {SparkInstallation.find().opt}"
    except EnvironmentProblemError as err:
        return f"spark (optional): not used: {err}"


def run(args: argparse.Namespace) -> int:
    print(f"tidewater {tidewater.__version__}")
    print(f"python {platform.python_version()}")
    for package in _PACKAGES:
        print(f"{package} {metadata.version(package)}")
    print(spark_line())
    failed = 0
    for probe in compat.run_probes():
        print(f"probe {probe.name}: {'ok' if probe.ok else 'FAILED'}: {probe.detail}")
        failed += 0 if probe.ok else 1
    checksums_file = args.checksums if args.checksums is not None else default_checksums_file()
    directories = args.downloads if args.downloads is not None else default_download_directories()
    for checked in check_all(checksums_file, directories):
        print(checked.line())
        failed += 1 if checked.status is Status.MISMATCH else 0
    if args.verify_audit:
        directory = args.audit_dir if args.audit_dir is not None else audit_directory()
        problems = audit_problems(directory)
        print(f"audit {directory}: {len(tables_in(directory))} log(s), {len(problems)} problem(s)")
        for table in tables_in(directory):
            print(audit_head_line(directory, table))
        for problem in problems:
            print(f"audit problem: {problem}")
        failed += len(problems)
    return EXIT_ENVIRONMENT if failed else EXIT_OK
