"""``tidewater report``: build the evidence bundle and refresh generated regions of the docs."""

from __future__ import annotations

import argparse
from pathlib import Path

from tidewater.cli.common import Subparsers, add_summary_argument, write_summary
from tidewater.core.outcome import EXIT_OK
from tidewater.report.build import build_bundle
from tidewater.report.documents import SINGLE_DOCUMENTS
from tidewater.report.restore import restore
from tidewater.report.tables import refresh_docs
from tidewater.store.clock import SystemClock


def register(subparsers: Subparsers) -> None:
    parser = subparsers.add_parser("report", help="build the evidence bundle from generated evidence files")
    parser.add_argument("-o", "--output", type=Path, default=Path("evidence"), help="evidence directory")
    parser.add_argument("--no-docs", action="store_true", help="do not refresh README.md and docs/")
    parser.add_argument(
        "--restore",
        type=Path,
        nargs="+",
        default=(),
        metavar="RECORD",
        help="first put these saved records of a finding that is public now back into the evidence",
    )
    add_summary_argument(parser)
    parser.set_defaults(handler=run)


def doc_paths(root: Path) -> list[Path]:
    readme = root / "README.md"
    return [*([readme] if readme.is_file() else []), *sorted((root / "docs").glob("*.md"))]


def run(args: argparse.Namespace) -> int:
    for path in restore(args.output, args.restore):
        print(f"restored {path}")
    result = build_bundle(args.output, SystemClock())
    print(f"wrote {result.summary_path} and {result.bundle_path}")
    for name in result.missing:
        print(f"not generated: {name}")
    missing = len(result.missing)
    write_summary(args.summary, {"documents": len(SINGLE_DOCUMENTS) - missing, "documents missing": missing})
    if not args.no_docs:
        for path in refresh_docs(args.output, doc_paths(Path.cwd())):
            print(f"refreshed {path}")
    return EXIT_OK
