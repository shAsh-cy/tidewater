"""Run the command of a gate and stamp what ran: ``run_gate.py <gate> -- <command>``.

The stamp is ``out/gates/<gate>.json``: the commit, the git tree ids of the code, whether the
tree was clean, the start time, the load average, the duration, the make variables that were
overridden, the result and the counts the tools of the gate wrote (docs/adr/0124). It says
``interrupted`` from the start of the run to its end, so a run that is killed leaves no result,
neither its own nor an older one.

The tools write under a directory of the run, ``out/runs/<id>/``. The outermost gate makes it
and the gates it is made of get it in the environment, so runs side by side share nothing but
the stamps, and a stamp belongs to the run that started last.
"""

from __future__ import annotations

import datetime as dt
import fcntl
import json
import os
import shutil
import subprocess
import sys
import time
from collections.abc import Callable, Iterator, Mapping
from contextlib import contextmanager
from pathlib import Path
from typing import Any
from xml.etree import ElementTree

STAMPS = Path("out/gates")
RUNS = Path("out/runs")
KEPT_RUNS = 10
RUN_DIR = "RUN_DIR"
"""The environment variable, and the variable of the Makefile, with the directory of the run."""
OVERRIDES = "GATE_OVERRIDES"
"""The environment variable in which the Makefile names the variables that are not its own."""
CODE = ("src", "web/src", "harness")
"""Two runs whose git trees of these directories are the same ran the same code."""
INPUTS = ("src", "web", "harness", "tests", "tools", "bench", "Makefile", "pyproject.toml", "uv.lock")
"""What decides the result of a gate. A run during which it changed is not a run of one commit."""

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
    "junit/*.xml": _junit,
    "coverage-py.json": _json(lambda report: {"Python coverage %": round(report["totals"]["percent_covered"], 2)}),
    "vitest.json": _json(
        lambda report: {"web tests passed": report["numPassedTests"], "web tests failed": report["numFailedTests"]}
    ),
    "web-coverage/coverage-summary.json": _json(
        lambda report: {f"web {name} %": report["total"][name]["pct"] for name in ("statements", "branches", "lines")}
    ),
    "jscpd/jscpd-report.json": _json(
        lambda report: {"duplicated lines %": round(report["statistics"]["total"]["percentage"], 2)}
    ),
    "harness-smoke.json": _json(
        lambda summary: {"harness runs": summary["runs"], "harness runs with a violation": summary["violating_runs"]}
    ),
    "playwright.json": _json(
        lambda report: {
            "browser tests passed": report["stats"]["expected"],
            "browser tests failed": report["stats"]["unexpected"],
            "browser tests flaky": report["stats"]["flaky"],
        }
    ),
}
"""The files the tools of the gates write into the directory of the run, and the counts in each."""


def _since(directory: Path, pattern: str, started_ns: int) -> list[Path]:
    return [path for path in sorted(directory.glob(pattern)) if path.stat().st_mtime_ns >= started_ns]


def numbers_since(directory: Path, started_ns: int) -> tuple[Numbers, list[str]]:
    """The counts of every tool that wrote its file since then, and the files that cannot be read."""
    found: Numbers = {}
    unreadable = []
    for pattern, read in SOURCES.items():
        for path in _since(directory, pattern, started_ns):
            try:
                found.update(read(path))
            except (OSError, ValueError, LookupError, TypeError, AttributeError, ElementTree.ParseError):
                unreadable.append(path.name)
    return found, unreadable


def skipped_since(directory: Path, started_ns: int) -> list[str]:
    """The gates that said ``skipped:`` in the output they keep as ``<gate>.txt``."""
    return [
        path.stem
        for path in _since(directory, "*.txt", started_ns)
        if any(line.startswith("skipped:") for line in path.read_text(encoding="utf-8", errors="replace").splitlines())
    ]


@contextmanager
def _exclusive() -> Iterator[None]:
    """One wrapper at a time makes and removes run directories, or writes a stamp."""
    RUNS.mkdir(parents=True, exist_ok=True)
    with (RUNS / ".lock").open("w") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        yield


def _remove_ended_runs() -> None:
    """Remove all but the newest run directories, and never one whose run is alive."""
    for old in sorted(path for path in RUNS.iterdir() if path.is_dir())[:-KEPT_RUNS]:
        with (old / "live").open("w") as live:
            try:
                fcntl.flock(live, fcntl.LOCK_EX | fcntl.LOCK_NB)
            except BlockingIOError:
                continue
            shutil.rmtree(old, ignore_errors=True)


def _run_directory(run_id: str) -> tuple[Path, tuple[int, ...]]:
    """The directory of this run and the descriptors that keep it, which the command inherits.

    A gate inside another gate of this checkout uses the directory of that gate. The lock on
    ``live`` ends with the last process that holds it, however the run ends.
    """
    inherited = os.environ.get(RUN_DIR)
    if inherited and Path(inherited).parent == RUNS.absolute():
        return Path(inherited), ()
    directory = RUNS.absolute() / run_id
    with _exclusive():
        directory.mkdir()
        live = os.open(directory / "live", os.O_CREAT | os.O_WRONLY)
        fcntl.flock(live, fcntl.LOCK_EX)
        _remove_ended_runs()
    return directory, (live,)


def _unchanged_since(commit: str) -> bool:
    """Whether what decides the result is that of ``commit``, in the working tree too."""
    return not git("diff", "--name-only", commit, "--", *INPUTS) and not git("status", "--porcelain", "--", *INPUTS)


def _write(path: Path, stamp: Mapping[str, Any], directory: Path) -> None:
    """Replace the stamp in one step, so that no reader meets half of one."""
    draft = directory / f"stamp-{stamp['run']}.json"
    draft.write_text(json.dumps(stamp, indent=1) + "\n", encoding="utf-8")
    draft.replace(path)


def _owns(path: Path, run_id: str) -> bool:
    try:
        return bool(json.loads(path.read_text(encoding="utf-8"))["run"] == run_id)
    except (OSError, ValueError, LookupError, TypeError):
        return False


def _finish(path: Path, stamp: dict[str, Any], status: int, directory: Path, started_ns: int) -> None:
    """Write the result, unless a later run of the same gate has taken the stamp."""
    # A gate may write evidence/ and docs/, so only what decides the result is compared again.
    stamp["clean"] = stamp["clean"] and _unchanged_since(stamp["commit"])
    skipped = skipped_since(directory, started_ns)
    stamp["result"] = "fail" if status else "skipped" if stamp["gate"] in skipped else "pass"
    stamp["skipped"] = [gate for gate in skipped if gate != stamp["gate"]]
    stamp["numbers"], stamp["unreadable"] = numbers_since(directory, started_ns)
    with _exclusive():
        if _owns(path, stamp["run"]):
            _write(path, stamp, directory)


def run(gate: str, command: list[str]) -> int:
    path = STAMPS / f"{gate}.json"
    path.parent.mkdir(parents=True, exist_ok=True)
    started_ns = time.time_ns()
    run_id = f"{started_ns}-{os.getpid()}"
    directory, live = _run_directory(run_id)
    stamp: dict[str, Any] = {
        "gate": gate,
        "run": run_id,
        "result": "interrupted",
        "commit": git("rev-parse", "HEAD"),
        "trees": code_trees(),
        "clean": not git("status", "--porcelain"),
        "started_at": dt.datetime.fromtimestamp(started_ns // 10**9, tz=dt.UTC).isoformat(),
        "load_average": [round(value, 2) for value in os.getloadavg()],
        "overrides": os.environ.get(OVERRIDES, ""),
    }
    with _exclusive():
        _write(path, stamp, directory)
    clock = time.monotonic()
    # The Makefile names the overrides again for each gate, so no other program inherits them.
    environment = {name: value for name, value in os.environ.items() if name != OVERRIDES}
    environment[RUN_DIR] = str(directory)
    status = subprocess.run(command, check=False, env=environment, pass_fds=live).returncode
    stamp["duration_s"] = round(time.monotonic() - clock, 1)
    try:
        _finish(path, stamp, status, directory, started_ns)
    except (OSError, subprocess.CalledProcessError) as error:
        print(f"run_gate: {gate} has no result, its stamp could not be written: {error}", file=sys.stderr)
    return status if status >= 0 else 128 - status


def main(argv: list[str]) -> int:
    if len(argv) < 3 or argv[1] != "--":
        print("usage: run_gate.py <gate> -- <command>", file=sys.stderr)
        return 2
    return run(argv[0], argv[2:])


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
