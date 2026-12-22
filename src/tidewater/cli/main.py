"""Entry point of the ``tidewater`` command.

Each command is a module with ``register(subparsers)`` and ``run(args) -> int``. Adding a
command means adding its module to ``COMMANDS``.
"""

from __future__ import annotations

import argparse
import sys
from collections.abc import Sequence

from tidewater import __version__
from tidewater.cli import apply, bench, check, doctor, explain, inspect_table, live, mutants, plan, report, soak, stack
from tidewater.core.errors import TidewaterError, UsageError
from tidewater.core.outcome import EXIT_OK, EXIT_USAGE
from tidewater.core.types import OpKind
from tidewater.engine.outcomes import failed_outcome
from tidewater.harness.processes import unwound_by_sigterm

COMMANDS = (doctor, inspect_table, plan, explain, apply, check, live, mutants, soak, bench, stack, report)


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="tidewater", description="Iceberg maintenance conformance and cost harness.")
    parser.add_argument("--version", action="version", version=f"tidewater {__version__}")
    subparsers = parser.add_subparsers(dest="command", metavar="COMMAND")
    for command in COMMANDS:
        command.register(subparsers)
    return parser


def error_exit_code(error: TidewaterError) -> int:
    """Exit code for an error that ended a command: 2 usage, otherwise by outcome kind."""
    if isinstance(error, UsageError):
        return EXIT_USAGE
    return failed_outcome(OpKind.COMPACT, error).exit_code


def main(argv: Sequence[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    handler = getattr(args, "handler", None)
    if handler is None:
        parser.print_help()
        return EXIT_OK
    try:
        with unwound_by_sigterm():
            return int(handler(args))
    except TidewaterError as error:
        print(f"tidewater: {type(error).__name__}: {error}", file=sys.stderr)
        return error_exit_code(error)
