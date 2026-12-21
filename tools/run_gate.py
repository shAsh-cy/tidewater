"""Run the command of a gate and stamp what ran: ``run_gate.py <gate> -- <command>``.

The stamp is ``out/gates/<gate>.json``: the commit, the git tree ids of the code, whether the
tree was clean, the start time, the load average, the duration, the result and the counts the
tools of the gate wrote (docs/adr/0124). It says ``interrupted`` from the start of the run to
its end, so a run that is killed leaves no result, neither its own nor an older one.
"""

from __future__ import annotations

import datetime as dt
import json
import os
import subprocess
import sys
import time
from collections.abc import Callable, Mapping
from pathlib import Path
from typing import Any
from xml.etree import ElementTree

STAMPS = Path("out/gates")
CODE = ("src", "web/src", "harness")
"""Two runs whose git trees of these directories are the same ran the same code."""

Numbers = dict[str, float]


def git(*arguments: str) -> str:
    return subprocess.run(["git", *arguments], check=True, capture_output=True, text=True).stdout.strip()


def code_trees() -> dict[str, str]:
    """The tree id of each code directory in the current commit."""
    return dict(zip(CODE, git("rev-parse", *(f"HEAD:{path}" for path in CODE)).splitlines(), strict=True))


def _junit(path: Path) -> Numbers:
    suites = ElementTree.parse(path).getroot().iter("testsuite")
    totals = dict.fromkeys(("tests", "failures", "errors", "skipped"), 0)
    for suite in suites:
        for name in totals:
            totals[name] += int(suite.get(name, "0"))
    failed = totals["failures"] + totals["errors"]
    gate = path.stem
    return {
        f"{gate} passed": totals["tests"] - failed - totals["skipped"],
        f"{gate} failed": failed,
        f"{gate} skipped": totals["skipped"],
    }


def _json(read: Callable[[Any], Numbers]) -> Callable[[Path], Numbers]:
    return lambda path: read(json.loads(path.read_text(encoding="utf-8")))


SOURCES: Mapping[str, Callable[[Path], Numbers]] = {
    "out/junit/*.xml": _junit,
    "out/coverage-py.json": _json(lambda report: {"Python coverage %": round(report["totals"]["percent_covered"], 2)}),
    "out/vitest.json": _json(
        lambda report: {"web tests passed": report["numPassedTests"], "web tests failed": report["numFailedTests"]}
    ),
    "web/coverage/coverage-summary.json": _json(
        lambda report: {f"web {name} %": report["total"][name]["pct"] for name in ("statements", "branches", "lines")}
    ),
    "out/jscpd/jscpd-report.json": _json(
        lambda report: {"duplicated lines %": round(report["statistics"]["total"]["percentage"], 2)}
    ),
    "out/harness-smoke.json": _json(
        lambda summary: {"harness runs": summary["runs"], "harness runs with a violation": summary["violating_runs"]}
    ),
    "out/playwright.json": _json(
        lambda report: {
            "browser tests passed": report["stats"]["expected"],
            "browser tests failed": report["stats"]["unexpected"],
            "browser tests flaky": report["stats"]["flaky"],
        }
    ),
}
"""The files the tools of the gates write, and the counts read from each."""


def numbers_since(started_ns: int) -> Numbers:
    """The counts of every tool that wrote its file during this run, whichever gate ran it."""
    found: Numbers = {}
    for pattern, read in SOURCES.items():
        for path in sorted(Path().glob(pattern)):
            if path.stat().st_mtime_ns >= started_ns:
                found.update(read(path))
    return found


def run(gate: str, command: list[str]) -> int:
    path = STAMPS / f"{gate}.json"
    path.parent.mkdir(parents=True, exist_ok=True)
    started_ns = time.time_ns()
    stamp: dict[str, Any] = {
        "gate": gate,
        "result": "interrupted",
        "commit": git("rev-parse", "HEAD"),
        "trees": code_trees(),
        "clean": not git("status", "--porcelain"),
        "started_at": dt.datetime.fromtimestamp(started_ns // 10**9, tz=dt.UTC).isoformat(),
        "load_average": [round(value, 2) for value in os.getloadavg()],
    }

    def write() -> None:
        path.write_text(json.dumps(stamp, indent=1) + "\n", encoding="utf-8")

    write()
    clock = time.monotonic()
    status = subprocess.run(command, check=False).returncode
    stamp["duration_s"] = round(time.monotonic() - clock, 1)
    # Code that was edited or committed while the gate ran is not the code of one commit. A gate
    # may write evidence/ and docs/, so only the code is compared again.
    stamp["clean"] = stamp["clean"] and code_trees() == stamp["trees"] and not git("status", "--porcelain", "--", *CODE)
    stamp["result"] = "pass" if status == 0 else "fail"
    write()
    stamp["numbers"] = numbers_since(started_ns)
    write()
    return status if status >= 0 else 128 - status


def main(argv: list[str]) -> int:
    if len(argv) < 3 or argv[1] != "--":
        print("usage: run_gate.py <gate> -- <command>", file=sys.stderr)
        return 2
    return run(argv[0], argv[2:])


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
