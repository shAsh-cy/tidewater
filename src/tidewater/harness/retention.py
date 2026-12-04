"""What happens to a warehouse after its run: passing ones go, failing ones are kept, capped.

Kept warehouses are numbered in the order they were kept, so "most recent" does not depend
on file times.
"""

from __future__ import annotations

import shutil
from pathlib import Path

DEFAULT_CAP = 50
_WIDTH = 6


class Retention:
    """Deletes passing warehouses and keeps the ``cap`` most recent failing ones."""

    def __init__(self, failures_dir: Path, cap: int = DEFAULT_CAP) -> None:
        self._failures_dir = failures_dir
        self._cap = cap

    def passed(self, warehouse: Path) -> None:
        shutil.rmtree(warehouse, ignore_errors=True)

    def failed(self, warehouse: Path, label: str) -> Path:
        """Move ``warehouse`` under the failures directory and drop the oldest beyond the cap."""
        self._failures_dir.mkdir(parents=True, exist_ok=True)
        kept = self.kept()
        number = int(kept[-1].name[:_WIDTH]) + 1 if kept else 1
        safe = "".join(character if character.isalnum() or character in "-_." else "-" for character in label)
        target = self._failures_dir / f"{number:0{_WIDTH}d}-{safe}"
        shutil.move(str(warehouse), target)
        for old in self.kept()[: -self._cap]:
            shutil.rmtree(old, ignore_errors=True)
        return target

    def kept(self) -> list[Path]:
        """Kept warehouses, oldest first."""
        if not self._failures_dir.is_dir():
            return []
        numbered = [path for path in self._failures_dir.iterdir() if path.is_dir() and path.name[:_WIDTH].isdigit()]
        return sorted(numbered, key=lambda path: path.name)
