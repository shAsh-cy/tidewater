"""Fail when a test takes more CPU time than its tier allows.

Reads the junit file of a pytest run. ``tests/conftest.py`` writes the tier and the CPU seconds
of each test there. CPU time and not wall time: on a machine shared with other work the wall
time of one test varies by a factor of five, its CPU time by much less.
"""

from __future__ import annotations

import sys
from collections.abc import Iterator, Mapping
from pathlib import Path
from typing import NamedTuple
from xml.etree import ElementTree

LIMITS: Mapping[str, float] = {"fast": 8.0, "model": 40.0, "slow": 600.0, "engine": 600.0}
"""CPU seconds a test may take, by tier: about three times what the slowest one takes under coverage."""
SHOWN = 5


class Timed(NamedTuple):
    cpu_s: float
    tier: str
    name: str


def timed_tests(report: Path) -> Iterator[Timed]:
    for case in ElementTree.parse(report).getroot().iter("testcase"):
        found = {entry.get("name"): entry.get("value", "") for entry in case.iter("property")}
        # A test whose worker crashed has no properties, and has failed the run already.
        if "tier" in found:
            yield Timed(float(found["cpu_s"]), found["tier"], f"{case.get('classname')}::{case.get('name')}")


def judge(tests: list[Timed]) -> tuple[list[str], bool]:
    """The lines to print, and whether every test is within its limit."""
    lines = []
    for tier in dict.fromkeys(test.tier for test in tests):
        own = [test.cpu_s for test in tests if test.tier == tier]
        lines.append(f"test times: {tier}: {len(own)} tests, {sum(own):.0f} s of CPU")
    slowest = sorted(tests, reverse=True)
    lines += [f"test times: {test.cpu_s:.1f} s {test.name}" for test in slowest[:SHOWN]]
    over = [test for test in slowest if test.cpu_s > LIMITS[test.tier]]
    for test in over:
        limit = f"a {test.tier} test may take {LIMITS[test.tier]:.0f}"
        lines.append(f"test times: FAIL {test.name} took {test.cpu_s:.1f} s of CPU, {limit}")
    return lines, bool(tests) and not over


def main(argv: list[str]) -> int:
    report = Path(argv[1])
    lines, passed = judge(list(timed_tests(report)))
    print("\n".join(lines) or f"test times: {report} holds no test with a time")
    return 0 if passed else 1


if __name__ == "__main__":
    sys.exit(main(sys.argv))
