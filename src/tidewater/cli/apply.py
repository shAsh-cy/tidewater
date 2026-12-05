"""``tidewater apply``: execute a plan file."""

from __future__ import annotations

import argparse
from pathlib import Path

from tidewater.cli.common import Subparsers, add_catalog_argument, exit_code, outcome_line, parse_settings
from tidewater.cli.doctor import audit_head_line
from tidewater.cli.explain import read_plan
from tidewater.cli.wiring import audit_directory, open_context
from tidewater.core.errors import UsageError
from tidewater.engine.apply import apply
from tidewater.engine.config import EngineConfig

LIMIT_SETTINGS = ("grace_ms", "max_delete_fraction", "plan_max_age_ms")


def register(subparsers: Subparsers) -> None:
    parser = subparsers.add_parser("apply", help="apply a plan file to the table")
    parser.add_argument("plan", type=Path, help="plan file")
    parser.add_argument("--yes", action="store_true", help="confirm that the table may be changed")
    parser.add_argument("--allow-delete", action="store_true", help="allow deleting files from storage")
    parser.add_argument(
        "--set",
        action="append",
        default=[],
        metavar="KEY=VALUE",
        dest="settings",
        help=f"set a safety limit of this run ({', '.join(LIMIT_SETTINGS)}); the plan file cannot",
    )
    parser.add_argument(
        "--accept-weaker-plan-limits",
        action="store_true",
        help="apply a plan that records weaker safety limits than this run (this run's limits still apply)",
    )
    add_catalog_argument(parser)
    parser.set_defaults(handler=run)


def run(args: argparse.Namespace) -> int:
    planned = read_plan(args.plan)
    if not args.yes:
        raise UsageError("apply changes the table; pass --yes to confirm")
    config = EngineConfig.from_options(parse_settings(args.settings, only=LIMIT_SETTINGS))
    print(
        f"safety limits of this run: grace_ms={config.grace_ms}, "
        f"max_delete_fraction={config.max_delete_fraction}, allow_delete={args.allow_delete}"
    )
    with open_context(args.catalog, config) as ctx:
        outcomes = apply(
            ctx, planned, allow_delete=args.allow_delete, accept_weaker_plan_limits=args.accept_weaker_plan_limits
        )
    if not outcomes:
        print("the plan holds no actions; nothing to do")
    for outcome in outcomes:
        print(outcome_line(outcome))
    if outcomes:
        # Keep this line somewhere else than the audit directory: it is what shows a later rewrite.
        print(audit_head_line(audit_directory(), planned.table))
    return exit_code(outcomes)
