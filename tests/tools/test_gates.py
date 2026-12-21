"""Gate stamps, and the gate table of docs/STATUS.md that is made from them."""

from __future__ import annotations

import json
import shutil
import signal
import subprocess
import sys
from collections.abc import Callable
from pathlib import Path
from typing import Any

import pytest

from tests.tools.loading import REPOSITORY, load_tool

GATE = load_tool("run_gate")
STATUS = load_tool("gate_status")
TREES = {"src": "a" * 40, "web/src": "b" * 40, "harness": "c" * 40}
JUNIT = '<testsuites><testsuite tests="9" failures="1" errors="1" skipped="2"/></testsuites>'


def git(*arguments: str) -> None:
    identity = ["-c", "user.name=t", "-c", "user.email=t@example.invalid"]
    subprocess.run(["git", *identity, *arguments], check=True, capture_output=True)


@pytest.fixture
def repository(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    monkeypatch.chdir(tmp_path)
    git("init", "-q")
    for directory in GATE.CODE:
        (tmp_path / directory).mkdir(parents=True)
        (tmp_path / directory / "code.txt").write_text("one", encoding="utf-8")
    (tmp_path / ".gitignore").write_text("out/\n", encoding="utf-8")
    git("add", ".")
    git("commit", "-qm", "first")
    return tmp_path


def python(code: str) -> list[str]:
    return ["--", sys.executable, "-c", code]


def stamp_of(gate: str) -> dict[str, Any]:
    stamp: dict[str, Any] = json.loads((GATE.STAMPS / f"{gate}.json").read_text(encoding="utf-8"))
    return stamp


def test_a_passing_gate_is_stamped_with_what_ran_and_its_counts(repository: Path) -> None:
    old = repository / "out" / "harness-smoke.json"
    old.parent.mkdir()
    old.write_text('{"runs": 1, "violating_runs": 0}', encoding="utf-8")
    import_os = "import os, pathlib; os.utime('out/harness-smoke.json', (1, 1)); "
    write = f"p = pathlib.Path('out/junit'); p.mkdir(); (p / 'test-py.xml').write_text('{JUNIT}')"
    assert GATE.main(["test-py", *python(import_os + write)]) == 0
    stamp = stamp_of("test-py")
    assert (stamp["gate"], stamp["result"], stamp["clean"]) == ("test-py", "pass", True)
    assert stamp["commit"] == GATE.git("rev-parse", "HEAD")
    assert stamp["trees"] == GATE.code_trees()
    assert len(stamp["load_average"]) == 3
    assert stamp["duration_s"] >= 0
    assert stamp["started_at"].endswith("+00:00")
    assert stamp["numbers"] == {"test-py passed": 5, "test-py failed": 2, "test-py skipped": 2}


def test_a_failing_gate_replaces_a_passing_stamp_and_keeps_its_status(repository: Path) -> None:
    assert GATE.main(["lint", *python("")]) == 0
    assert GATE.main(["lint", *python("raise SystemExit(7)")]) == 7
    assert stamp_of("lint")["result"] == "fail"


@pytest.mark.parametrize("number", [signal.SIGKILL, signal.SIGTERM, signal.SIGINT])
def test_a_killed_gate_leaves_no_result(repository: Path, number: signal.Signals) -> None:
    assert GATE.main(["lint", *python("")]) == 0
    kill_the_wrapper = f"import os; os.kill(os.getppid(), {int(number)})"
    tool = REPOSITORY / "tools" / "run_gate.py"
    ended = subprocess.run([sys.executable, str(tool), "lint", *python(kill_the_wrapper)], check=False)
    assert ended.returncode == -number
    assert stamp_of("lint")["result"] == "interrupted"


def test_a_gate_whose_command_is_killed_failed(repository: Path) -> None:
    kill_the_command = "import os, signal; os.kill(os.getpid(), signal.SIGTERM)"
    assert GATE.main(["lint", *python(kill_the_command)]) == 128 + signal.SIGTERM
    assert stamp_of("lint")["result"] == "fail"


@pytest.mark.parametrize("path", ["src/code.txt", "notes.txt"])
def test_uncommitted_changes_are_recorded(repository: Path, path: str) -> None:
    (repository / path).write_text("two", encoding="utf-8")
    GATE.main(["lint", *python("")])
    assert stamp_of("lint")["clean"] is False


def test_code_edited_while_the_gate_runs_is_not_a_clean_run_but_evidence_is(repository: Path) -> None:
    GATE.main(["report", *python("open('evidence.json', 'w').close()")])
    assert stamp_of("report")["clean"] is True
    (repository / "evidence.json").unlink()
    GATE.main(["lint", *python("open('src/code.txt', 'w').close()")])
    assert stamp_of("lint")["clean"] is False


@pytest.mark.parametrize(("path", "clean"), [("src/code.txt", False), ("notes.txt", True)])
def test_a_commit_made_during_the_run_counts_only_when_it_changes_the_code(
    repository: Path, path: str, clean: bool
) -> None:
    started_on = GATE.git("rev-parse", "HEAD")
    commit = (
        f"import subprocess; open({path!r}, 'w').write('two'); subprocess.run(['git', 'add', '.'], check=True); "
        "subprocess.run(['git', '-c', 'user.name=t', '-c', 'user.email=t@example.invalid', 'commit', '-qm', 'x'], "
        "check=True)"
    )
    assert GATE.main(["lint", *python(commit)]) == 0
    assert GATE.git("rev-parse", "HEAD") != started_on
    assert (stamp_of("lint")["commit"], stamp_of("lint")["clean"]) == (started_on, clean)
    assert STATUS.current(stamp_of("lint"), GATE.code_trees()) is clean


def test_a_gate_needs_a_command(capsys: pytest.CaptureFixture[str]) -> None:
    assert GATE.main(["lint", "--"]) == 2
    assert "usage" in capsys.readouterr().err


@pytest.mark.parametrize(
    ("pattern", "content", "expected"),
    [
        ("out/coverage-py.json", {"totals": {"percent_covered": 94.9512}}, {"Python coverage %": 94.95}),
        (
            "out/vitest.json",
            {"numPassedTests": 6, "numFailedTests": 1},
            {"web tests passed": 6, "web tests failed": 1},
        ),
        (
            "web/coverage/coverage-summary.json",
            {"total": {name: {"pct": 99.5} for name in ("statements", "branches", "lines")}},
            {"web statements %": 99.5, "web branches %": 99.5, "web lines %": 99.5},
        ),
        (
            "out/jscpd/jscpd-report.json",
            {"statistics": {"total": {"percentage": 0.2006}}},
            {"duplicated lines %": 0.2},
        ),
        (
            "out/harness-smoke.json",
            {"runs": 32, "violating_runs": 0},
            {"harness runs": 32, "harness runs with a violation": 0},
        ),
        (
            "out/playwright.json",
            {"stats": {"expected": 9, "unexpected": 0, "flaky": 1, "skipped": 0}},
            {"browser tests passed": 9, "browser tests failed": 0, "browser tests flaky": 1},
        ),
    ],
)
def test_counts_come_from_what_each_tool_writes(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, pattern: str, content: object, expected: dict[str, float]
) -> None:
    monkeypatch.chdir(tmp_path)
    path = tmp_path / pattern
    path.parent.mkdir(parents=True)
    path.write_text(json.dumps(content), encoding="utf-8")
    assert GATE.numbers_since(0) == expected
    assert GATE.numbers_since(path.stat().st_mtime_ns + 1) == {}


def stamp(**changes: Any) -> dict[str, Any]:
    return {
        "result": "pass",
        "commit": "d" * 40,
        "trees": TREES,
        "clean": True,
        "duration_s": 131.4,
        "load_average": [1.5, 2.0, 3.0],
        "numbers": {"web tests passed": 1692},
        **changes,
    }


def test_the_table_reports_a_run_of_the_current_code() -> None:
    text = STATUS.render(["check-fast", "dup"], {"check-fast": stamp()}, TREES)
    rows = text.splitlines()
    assert rows[2] == (
        "| `make check-fast` | pass | 2 min 11 s | under 2 min, missed | 1.50, 2, 3 | `dddddddddddd` "
        "| web tests passed: 1,692 |"
    )
    assert rows[3] == "| `make dup` | not run on the current code |  | none |  |  |  |"
    assert all(tree in rows[-1] for tree in TREES.values())
    assert STATUS.stale_gates(text, TREES) == []
    failed = STATUS.render(["dup"], {"dup": stamp(result="fail", duration_s=3)}, TREES)
    assert "| `make dup` | fail | 3 s |" in failed


@pytest.mark.parametrize(
    "changes", [{"clean": False}, {"result": "interrupted"}, {"trees": {**TREES, "harness": "e" * 40}}]
)
def test_the_table_does_not_report_any_other_run(changes: dict[str, Any]) -> None:
    text = STATUS.render(["check"], {"check": stamp(**changes)}, TREES)
    assert "| `make check` | not run on the current code |" in text
    assert "tree" not in text


@pytest.mark.parametrize("directory", list(TREES))
def test_a_reported_gate_is_stale_once_the_code_changes(directory: str) -> None:
    text = STATUS.render(["check", "dup"], {"check": stamp(), "dup": stamp(result="fail")}, TREES)
    assert STATUS.stale_gates(text, {**TREES, directory: "e" * 40}) == ["check", "dup"]
    unreported = STATUS.render(["check"], {}, TREES)
    assert STATUS.stale_gates(unreported, {**TREES, directory: "e" * 40}) == []


def test_a_result_written_by_hand_or_cut_from_its_code_line_is_stale() -> None:
    text = STATUS.render(["check", "dup"], {"check": stamp()}, TREES)
    cut = text[: text.index("Code the reported gates")]
    assert STATUS.stale_gates(cut, TREES) == ["check"]
    by_hand = STATUS.render(["dup"], {}, TREES).replace(STATUS.NOT_RUN, "pass")
    assert STATUS.stale_gates(by_hand, TREES) == ["dup"]


def test_the_generator_fills_the_region_from_the_stamps(repository: Path) -> None:
    (repository / "docs").mkdir()
    regions = {"gates": "", "matrix": "x\n"}
    before = "".join(f"<!-- generated:{n} -->\n{body}<!-- /generated:{n} -->\n" for n, body in regions.items())
    STATUS.STATUS.write_text(before, encoding="utf-8")
    git("add", ".")
    git("commit", "-qm", "docs")
    GATE.main(["lint", *python("")])
    assert STATUS.main(["lint", "check"]) == 0
    text = STATUS.STATUS.read_text(encoding="utf-8")
    assert "| `make lint` | pass |" in text
    assert "\nx\n" in text
    git("commit", "-qam", "publish the table")
    assert STATUS.stale_gates(text, GATE.code_trees()) == []
    (repository / "src" / "code.txt").write_text("two", encoding="utf-8")
    git("commit", "-qam", "change the code")
    assert STATUS.stale_gates(text, GATE.code_trees()) == ["lint"]


@pytest.fixture
def make(repository: Path) -> Callable[..., subprocess.CompletedProcess[str]]:
    """The Makefile of this repository over a stand-in for uv, which runs the wrapper for real and
    any other command as ``commands.sh``."""
    shutil.copy(REPOSITORY / "Makefile", repository)
    shutil.copytree(REPOSITORY / "tools", repository / "tools", ignore=shutil.ignore_patterns("__pycache__"))
    uv = repository / "uv.sh"
    uv.write_text(
        f'#!/bin/sh\n[ "$3" = tools/run_gate.py ] || exec sh ./commands.sh "$@"\n'
        f'[ -f no-wrapper ] && exit 1\nshift 2\nexec {sys.executable} "$@"\n',
        encoding="utf-8",
    )
    uv.chmod(0o755)
    (repository / "commands.sh").write_text("exit 0\n", encoding="utf-8")
    git("add", ".")
    git("commit", "-qm", "gates")
    command = ["make", f"UV={uv}", "NPM=true"]
    return lambda *targets: subprocess.run([*command, *targets], check=False, capture_output=True, text=True)


def test_a_failing_part_fails_the_gate_made_of_it_and_the_later_parts_do_not_run(
    repository: Path, make: Callable[..., subprocess.CompletedProcess[str]]
) -> None:
    (repository / "commands.sh").write_text('case "$*" in *mypy*) exit 3;; esac\n', encoding="utf-8")
    assert make("check-fast").returncode != 0
    results = {path.stem: stamp_of(path.stem)["result"] for path in GATE.STAMPS.iterdir()}
    assert results == {"check-fast": "fail", "lint": "pass", "typecheck": "fail"}


def test_make_stamps_no_dry_run_and_leaves_no_older_pass(
    repository: Path, make: Callable[..., subprocess.CompletedProcess[str]]
) -> None:
    assert make("-n", "typecheck").returncode == 0
    assert not GATE.STAMPS.exists()
    assert make("typecheck").returncode == 0
    passed = stamp_of("typecheck")
    assert (passed["result"], passed["clean"]) == ("pass", True)
    (repository / "no-wrapper").touch()
    assert make("typecheck").returncode != 0
    assert not (GATE.STAMPS / "typecheck.json").exists()


def test_status_reports_no_gate_that_ran_on_other_code(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.chdir(REPOSITORY)
    text = STATUS.STATUS.read_text(encoding="utf-8")
    assert "<!-- generated:gates -->" in text
    stale = STATUS.stale_gates(text, GATE.code_trees())
    assert stale == [], "docs/STATUS.md reports runs of other code; run: make status"
