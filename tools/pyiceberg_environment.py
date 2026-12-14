"""Create the dedicated PyIceberg environment the PyIceberg engine adapter drives.

Runs ``uv venv`` and ``uv pip install`` with the exact pin of the adapter, which downloads
packages. Does nothing when the environment exists. Prints the interpreter's path.
"""

from __future__ import annotations

import sys

from tidewater.adapters.pyiceberg_engine import default_environment_dir, ensure_environment
from tidewater.core.errors import TidewaterError


def main() -> int:
    try:
        python = ensure_environment(default_environment_dir())
    except TidewaterError as exc:
        print(f"pyiceberg environment: {type(exc).__name__}: {exc}", file=sys.stderr)
        return 1
    print(python)
    return 0


if __name__ == "__main__":
    sys.exit(main())
