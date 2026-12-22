"""Fail when evidence/ exceeds its total size budget (section 9 retention)."""

from __future__ import annotations

import argparse
import sys
from collections.abc import Sequence
from pathlib import Path

from tidewater.cli.common import add_summary_argument, write_summary

BUDGET_BYTES = 25 * 1024 * 1024


def main(argv: Sequence[str]) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    add_summary_argument(parser)
    args = parser.parse_args(argv)
    sizes = [path.stat().st_size for path in Path("evidence").rglob("*") if path.is_file()]
    write_summary(args.summary, {"files": len(sizes)})
    print(f"evidence size: {sum(sizes)} bytes of {BUDGET_BYTES} allowed")
    return 0 if sum(sizes) <= BUDGET_BYTES else 1


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
