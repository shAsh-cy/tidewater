"""Fail when evidence/ exceeds its total size budget (section 9 retention)."""

from __future__ import annotations

import sys
from pathlib import Path

BUDGET_BYTES = 25 * 1024 * 1024


def main() -> int:
    root = Path("evidence")
    total = sum(p.stat().st_size for p in root.rglob("*") if p.is_file()) if root.exists() else 0
    print(f"evidence size: {total} bytes of {BUDGET_BYTES} allowed")
    return 0 if total <= BUDGET_BYTES else 1


if __name__ == "__main__":
    sys.exit(main())
