"""Fail when a PyIceberg private name is imported outside ``iceberg/compat.py``.

CONTRIBUTING.md: ``compat.py`` is the only module allowed to touch PyIceberg private APIs.
A private name is one whose module path or imported name has a part starting with an
underscore.
"""

from __future__ import annotations

import ast
import sys
from pathlib import Path

ALLOWED = Path("src/tidewater/iceberg/compat.py")
ROOTS = (Path("src"), Path("bench"))


def _is_private(dotted: str) -> bool:
    return any(part.startswith("_") and not part.startswith("__") for part in dotted.split("."))


def private_imports(source: str) -> list[tuple[int, str]]:
    """Return (line, name) for every private PyIceberg import in ``source``."""
    found: list[tuple[int, str]] = []
    for node in ast.walk(ast.parse(source)):
        if isinstance(node, ast.ImportFrom) and node.module and node.module.split(".")[0] == "pyiceberg":
            names = [f"{node.module}.{alias.name}" for alias in node.names]
        elif isinstance(node, ast.Import):
            names = [alias.name for alias in node.names if alias.name.split(".")[0] == "pyiceberg"]
        else:
            continue
        found.extend((node.lineno, name) for name in names if _is_private(name))
    return found


def main() -> int:
    failures = 0
    for root in ROOTS:
        for path in sorted(root.rglob("*.py")):
            if path == ALLOWED:
                continue
            for line, name in private_imports(path.read_text(encoding="utf-8")):
                print(f"{path}:{line}: private PyIceberg import {name}; route it through {ALLOWED}")
                failures += 1
    return 1 if failures else 0


if __name__ == "__main__":
    sys.exit(main())
