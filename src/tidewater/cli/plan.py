"""``tidewater plan``: a dry run written to a plan file."""

from __future__ import annotations

import argparse
from pathlib import Path

from tidewater.cli.common import Subparsers, add_catalog_argument, parse_ops, parse_settings
from tidewater.cli.wiring import open_context, table_identifier
from tidewater.core.outcome import EXIT_OK
from tidewater.engine.config import EngineConfig
from tidewater.engine.planner import plan

DEFAULT_OPS = "compact,expire,orphans,dangling"


def register(subparsers: Subparsers) -> None:
    parser = subparsers.add_parser("plan", help="plan maintenance without changing anything")
    parser.add_argument("table", help="namespace.table")
    parser.add_argument("--ops", default=DEFAULT_OPS, help=f"comma-separated operations (default: {DEFAULT_OPS})")
    parser.add_argument("-o", "--output", type=Path, required=True, help="plan file to write")
    parser.add_argument("--partition", action="append", default=None, help="limit compaction to this partition path")
    parser.add_argument(
        "--set", action="append", default=[], metavar="KEY=VALUE", dest="settings", help="set an engine option"
    )
    add_catalog_argument(parser)
    parser.set_defaults(handler=run)


def run(args: argparse.Namespace) -> int:
    ops = parse_ops(args.ops)
    config = EngineConfig.from_options(parse_settings(args.settings))
    with open_context(args.catalog, config) as ctx:
        result = plan(ctx, table_identifier(args.table), ops, args.partition)
    args.output.write_text(result.to_json() + "\n", encoding="utf-8")
    print(f"wrote plan {result.sha256} with {len(result.actions)} action(s) to {args.output}")
    return EXIT_OK
