"""Entry point of the ``tidewater`` command."""

from __future__ import annotations

import argparse
from collections.abc import Sequence

from tidewater import __version__
from tidewater.core.outcome import EXIT_OK


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="tidewater", description="Iceberg maintenance conformance and cost harness.")
    parser.add_argument("--version", action="version", version=f"tidewater {__version__}")
    return parser


def main(argv: Sequence[str] | None = None) -> int:
    build_parser().parse_args(argv)
    return EXIT_OK
