"""``tidewater inspect``: table health from metadata."""

from __future__ import annotations

import argparse
import json

from tidewater.cli.common import Subparsers, add_catalog_argument
from tidewater.cli.wiring import open_context, table_identifier
from tidewater.core.outcome import EXIT_OK
from tidewater.engine.inspect import TableHealth, inspect_table


def register(subparsers: Subparsers) -> None:
    parser = subparsers.add_parser("inspect", help="file sizes, delete pressure, snapshots and manifests")
    parser.add_argument("table", help="namespace.table")
    parser.add_argument("--json", action="store_true", help="print JSON")
    add_catalog_argument(parser)
    parser.set_defaults(handler=run)


def text_lines(health: TableHealth) -> list[str]:
    lines = [
        f"{health.table} (format v{health.format_version}) at {health.location}",
        f"snapshots: {health.snapshot_count}; oldest {health.oldest_snapshot_age_ms} ms, "
        f"newest {health.newest_snapshot_age_ms} ms old",
        f"current snapshot: {health.current_snapshot_id}; manifests: {health.manifest_count}",
        f"data files: {health.data_files} ({health.data_bytes} bytes); delete files: {health.delete_files}",
    ]
    for partition in health.partitions:
        name = partition.partition_path or "(unpartitioned)"
        sizes = ", ".join(f"{label}: {count}" for label, count in sorted(partition.size_histogram.items()))
        lines.append(
            f"  {name}: {partition.data_files} file(s), {partition.data_bytes} bytes, {partition.rows} rows; "
            f"{partition.delete_files} delete file(s), "
            f"about {partition.estimated_deleted_row_ratio:.1%} of rows deleted"
        )
        lines.append(f"    sizes: {sizes}")
    return lines


def run(args: argparse.Namespace) -> int:
    with open_context(args.catalog) as ctx:
        health = inspect_table(ctx, table_identifier(args.table))
    if args.json:
        print(json.dumps(health.to_dict(), indent=2, sort_keys=True))
    else:
        print("\n".join(text_lines(health)))
    return EXIT_OK
