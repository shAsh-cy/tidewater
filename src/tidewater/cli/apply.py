"""``tidewater apply``: execute a plan file."""

from __future__ import annotations

import argparse
from pathlib import Path

from tidewater.cli.common import Subparsers, add_catalog_argument, exit_code, outcome_line
from tidewater.cli.explain import read_plan
from tidewater.cli.wiring import open_context
from tidewater.core.errors import UsageError
from tidewater.engine.apply import apply


def register(subparsers: Subparsers) -> None:
    parser = subparsers.add_parser("apply", help="apply a plan file to the table")
    parser.add_argument("plan", type=Path, help="plan file")
    parser.add_argument("--yes", action="store_true", help="confirm that the table may be changed")
    parser.add_argument("--allow-delete", action="store_true", help="allow deleting files from storage")
    add_catalog_argument(parser)
    parser.set_defaults(handler=run)


def run(args: argparse.Namespace) -> int:
    planned = read_plan(args.plan)
    if not args.yes:
        raise UsageError("apply changes the table; pass --yes to confirm")
    with open_context(args.catalog) as ctx:
        outcomes = apply(ctx, planned, allow_delete=args.allow_delete)
    if not outcomes:
        print("the plan holds no actions; nothing to do")
    for outcome in outcomes:
        print(outcome_line(outcome))
    return exit_code(outcomes)
