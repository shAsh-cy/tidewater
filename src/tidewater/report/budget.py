"""Size budget for the evidence directory: a total and a limit per file."""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path

from tidewater.core.units import MIB

TOTAL_BUDGET_BYTES = 25 * MIB
FILE_BUDGET_BYTES = 8 * MIB
RAW_FILE_BUDGET_BYTES = 1 * MIB
"""Cap for one ``raw/*.jsonl.gz`` file; the benchmark suites truncate their raw output to it."""


@dataclass(frozen=True, slots=True)
class BudgetReport:
    """Sizes found under the evidence directory, largest file first."""

    total_bytes: int
    total_budget_bytes: int
    file_budget_bytes: int
    files: tuple[tuple[str, int], ...]

    @property
    def over_file_budget(self) -> tuple[str, ...]:
        return tuple(name for name, size in self.files if size > self.file_budget_bytes)

    @property
    def ok(self) -> bool:
        return self.total_bytes <= self.total_budget_bytes and not self.over_file_budget

    def problems(self) -> list[str]:
        found: list[str] = []
        if self.total_bytes > self.total_budget_bytes:
            found.append(f"evidence holds {self.total_bytes} bytes; the budget is {self.total_budget_bytes}")
        sizes = dict(self.files)
        found.extend(
            f"{name} is {sizes[name]} bytes; the limit per file is {self.file_budget_bytes}"
            for name in self.over_file_budget
        )
        return found


def measure_budget(
    evidence_dir: Path,
    *,
    total_budget_bytes: int = TOTAL_BUDGET_BYTES,
    file_budget_bytes: int = FILE_BUDGET_BYTES,
) -> BudgetReport:
    """Sizes of every file under ``evidence_dir``. A directory that does not exist is empty."""
    paths = sorted(evidence_dir.rglob("*")) if evidence_dir.is_dir() else []
    sizes = [(path.relative_to(evidence_dir).as_posix(), path.stat().st_size) for path in paths if path.is_file()]
    files = tuple(sorted(sizes, key=lambda item: (-item[1], item[0])))
    return BudgetReport(sum(size for _name, size in files), total_budget_bytes, file_budget_bytes, files)
