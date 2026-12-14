"""Fail when a package of ``src/tidewater`` is under its coverage floor.

CONTRIBUTING.md: ``core``, ``iceberg`` and ``engine`` at least 90 percent, every other
package at least 80. The figure is the one ``coverage report`` prints with branch coverage
on: covered statements plus covered branches over all statements plus all branches.

Reads the JSON report the gate's pytest run writes (``--cov-report=json:out/coverage-py.json``).
"""

from __future__ import annotations

import json
import sys
from collections.abc import Mapping
from dataclasses import dataclass
from pathlib import Path
from typing import Any

REPORT = Path("out/coverage-py.json")
SOURCE_ROOT = "src/tidewater/"
DEFAULT_FLOOR = 80.0
FLOORS: Mapping[str, float] = {"core": 90.0, "iceberg": 90.0, "engine": 90.0}
PACKAGES = ("adapters", "cli", "core", "engine", "harness", "iceberg", "meter", "report", "stack", "store")
"""Every package the gate expects in the report. One that is missing fails the check, so a
run that measured only part of the tree cannot pass."""


@dataclass(frozen=True, slots=True)
class Coverage:
    """Statements and branches of one package, and how many of each a test reached."""

    statements: int = 0
    covered_statements: int = 0
    branches: int = 0
    covered_branches: int = 0

    def plus(self, summary: Mapping[str, Any]) -> Coverage:
        return Coverage(
            self.statements + int(summary["num_statements"]),
            self.covered_statements + int(summary["covered_lines"]),
            self.branches + int(summary.get("num_branches", 0)),
            self.covered_branches + int(summary.get("covered_branches", 0)),
        )

    @property
    def percent(self) -> float:
        total = self.statements + self.branches
        return 100.0 * (self.covered_statements + self.covered_branches) / total if total else 100.0


def package_of(path: str) -> str | None:
    """The package under ``src/tidewater`` a measured file belongs to, or None for a file
    outside it or directly in it."""
    normal = path.replace("\\", "/")
    _before, found, inside = normal.rpartition(SOURCE_ROOT)
    if not found or "/" not in inside:
        return None
    return inside.split("/", 1)[0]


def by_package(report: Mapping[str, Any]) -> dict[str, Coverage]:
    """Sum the per-file summaries of a coverage JSON report by package."""
    totals: dict[str, Coverage] = {}
    for path, measured in report["files"].items():
        package = package_of(path)
        if package is not None:
            totals[package] = totals.get(package, Coverage()).plus(measured["summary"])
    return totals


def judge(totals: Mapping[str, Coverage]) -> tuple[list[str], bool]:
    """One line per package, and whether every expected package is at or above its floor."""
    lines: list[str] = []
    passed = True
    for package in sorted({*PACKAGES, *totals}):
        floor = FLOORS.get(package, DEFAULT_FLOOR)
        measured = totals.get(package)
        if measured is None:
            lines.append(f"coverage: tidewater.{package}: not measured (floor {floor:.0f}) FAIL")
            passed = False
            continue
        verdict = "ok" if measured.percent >= floor else "FAIL"
        passed = passed and verdict == "ok"
        lines.append(f"coverage: tidewater.{package}: {measured.percent:.2f} percent (floor {floor:.0f}) {verdict}")
    return lines, passed


def main(argv: list[str]) -> int:
    report_path = Path(argv[1]) if len(argv) > 1 else REPORT
    if not report_path.is_file():
        print(f"coverage: {report_path} does not exist; run the tests with --cov-report=json:{report_path}")
        return 1
    lines, passed = judge(by_package(json.loads(report_path.read_text(encoding="utf-8"))))
    print("\n".join(lines))
    return 0 if passed else 1


if __name__ == "__main__":
    sys.exit(main(sys.argv))
