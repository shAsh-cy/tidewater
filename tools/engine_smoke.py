"""Bring the local stack up on free ports in a temporary directory and run the smoke checks.

Exit status 0 when every check holds, and also when the stack binaries are not installed
(with a "skipped: ..." line and no counts). Any other problem exits non-zero.
"""

from __future__ import annotations

import argparse
import json
import sys
import tempfile
from collections.abc import Sequence
from pathlib import Path

from tidewater.adapters.smoke import run_smoke
from tidewater.cli.common import add_summary_argument, write_summary
from tidewater.core.errors import TidewaterError
from tidewater.meter.meter import RequestMeter
from tidewater.stack.config import BinariesMissingError, StackConfig, find_binaries
from tidewater.stack.stack import Stack
from tidewater.store.clock import SystemClock


def main(argv: Sequence[str]) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    add_summary_argument(parser)
    args = parser.parse_args(argv)
    try:
        binaries = find_binaries()
    except BinariesMissingError as exc:
        print(f"skipped: {', '.join(exc.missing)} not installed")
        return 0
    meter = RequestMeter()
    with tempfile.TemporaryDirectory(prefix="tidewater-smoke-") as directory:
        config = StackConfig(state_root=Path(directory) / "stack", tie_to_parent=True)
        stack = Stack(config, meter, SystemClock(), binaries=binaries)
        try:
            stack.up()
            report = run_smoke(stack, meter)
        except TidewaterError as exc:
            print(f"engine smoke failed: {type(exc).__name__}: {exc}", file=sys.stderr)
            return 1
        finally:
            stack.down()
    write_summary(args.summary, {"rows": report.rows})
    print(json.dumps(report.to_dict(), indent=2, sort_keys=True))
    print("engine smoke: ok")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
