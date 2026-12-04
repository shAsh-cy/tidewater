"""``tidewater explain``: a plan file as readable lines."""

from __future__ import annotations

import argparse
from pathlib import Path

from tidewater.cli.common import Subparsers
from tidewater.core.errors import UsageError
from tidewater.core.outcome import EXIT_OK
from tidewater.core.plan import Plan
from tidewater.engine.explain import explain


def register(subparsers: Subparsers) -> None:
    parser = subparsers.add_parser("explain", help="show every decision of a plan file with its cost")
    parser.add_argument("plan", type=Path, help="plan file")
    parser.set_defaults(handler=run)


def read_plan(path: Path) -> Plan:
    try:
        return Plan.from_json(path.read_text(encoding="utf-8"))
    except OSError as err:
        raise UsageError(f"cannot read plan file {path}: {err}") from err
    except (ValueError, KeyError, TypeError, AttributeError) as err:
        raise UsageError(f"{path} is not a plan file: {type(err).__name__}: {err}") from err


def run(args: argparse.Namespace) -> int:
    print("\n".join(explain(read_plan(args.plan))))
    return EXIT_OK
