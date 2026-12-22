"""Gate stamps, and the gate table of docs/STATUS.md that is made from them."""

from __future__ import annotations

import fcntl
import json
import os
import re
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


@pytest.fixture(scope="module")
def first_commit(tmp_path_factory: pytest.TempPathFactory) -> Path:
    root = tmp_path_factory.mktemp("first-commit")
    for directory in GATE.CODE:
        (root / directory).mkdir(parents=True)
        (root / directory / "code.txt").write_text("one", encoding="utf-8")
    (root / ".gitignore").write_text("out/\n", encoding="utf-8")
    with pytest.MonkeyPatch.context() as patch:
        patch.chdir(root)
        git("init", "-q")
        git("add", ".")
        git("commit", "-qm", "first")
    return root


@pytest.fixture
def repository(first_commit: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    shutil.copytree(first_commit, tmp_path, dirs_exist_ok=True)
    monkeypatch.chdir(tmp_path)
    return tmp_path


def python(code: str) -> list[str]:
    return ["--", sys.executable, "-c", code]


def stamp_of(gate: str) -> dict[str, Any]:
    stamp: dict[str, Any] = json.loads((GATE.STAMPS / f"{gate}.json").read_text(encoding="utf-8"))
    return stamp


IN_THE_RUN = "import os, pathlib; run = pathlib.Path(os.environ['RUN_DIR']); "


def test_a_passing_gate_is_stamped_with_what_ran_and_its_counts(repository: Path) -> None:
    old = (
        "(run / 'counts').mkdir(); old = run / 'counts' / 'harness-smoke.json'; "
        'old.write_text(\'{"runs": 1, "runs with a violation": 0}\'); '
        "os.utime(old, (1, 1)); "
    )
    write = f"(run / 'junit').mkdir(); (run / 'junit' / 'test-py.xml').write_text('{JUNIT}')"
    assert GATE.main(["test-py", *python(IN_THE_RUN + old + write)]) == 0
    stamp = stamp_of("test-py")
    assert (stamp["gate"], stamp["result"], stamp["clean"]) == ("test-py", "pass", True)
    assert stamp["commit"] == GATE.git("rev-parse", "HEAD")
    assert stamp["trees"] == GATE.code_trees()
    assert len(stamp["load_average"]) == 3
    assert stamp["duration_s"] >= 0
    assert stamp["started_at"].endswith("+00:00")
    assert stamp["numbers"] == {"test-py passed": 5, "test-py failed": 2, "test-py skipped": 2}


@pytest.mark.parametrize(("reports", "result"), [(("e2e", "water"), "pass"), (("e2e",), "skipped")])
def test_a_browser_gate_passes_when_both_of_its_suites_ran(
    repository: Path, reports: tuple[str, ...], result: str
) -> None:
    stats = {"stats": {"expected": 3, "unexpected": 0, "flaky": 0, "skipped": 0}}
    write = "(run / 'playwright').mkdir(); "
    write += "; ".join(f"(run / 'playwright' / '{name}.json').write_text('{json.dumps(stats)}')" for name in reports)
    assert GATE.main(["e2e", *python(IN_THE_RUN + write)]) == 0
    assert stamp_of("e2e")["result"] == result
    assert {f"{name} passed" for name in reports} <= stamp_of("e2e")["numbers"].keys()


def test_a_failing_gate_replaces_a_passing_stamp_and_keeps_its_status(repository: Path) -> None:
    assert GATE.main(["lint", *python("")]) == 0
    assert GATE.main(["lint", *python("raise SystemExit(7)")]) == 7
    assert stamp_of("lint")["result"] == "fail"


@pytest.mark.parametrize("number", [signal.SIGKILL, signal.SIGTERM, signal.SIGINT])
def test_a_killed_gate_leaves_no_result(repository: Path, number: signal.Signals) -> None:
    assert GATE.main(["lint", *python("")]) == 0
    kill_the_wrapper = f"import os; os.kill(os.getppid(), {int(number)})"
    tool = REPOSITORY / "tools" / "run_gate.py"
    wrapped = [sys.executable, str(tool), "lint", *python(kill_the_wrapper)]
    # A script that starts the tests in the background makes them ignore SIGINT, and children inherit that.
    ended = subprocess.run(wrapped, check=False, preexec_fn=lambda: signal.signal(signal.SIGINT, signal.SIG_DFL))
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
        ("coverage-py.json", {"totals": {"percent_covered": 94.9512}}, {"Python coverage %": 94.95}),
        (
            "vitest.json",
            {"numPassedTests": 6, "numFailedTests": 1, "numPendingTests": 2, "numTodoTests": 1},
            {"web tests passed": 6, "web tests failed": 1, "web tests skipped": 3},
        ),
        (
            "web-coverage/coverage-summary.json",
            {"total": {name: {"pct": 99.5} for name in ("statements", "branches", "lines")}},
            {"web statements %": 99.5, "web branches %": 99.5, "web lines %": 99.5},
        ),
        (
            "jscpd/jscpd-report.json",
            {"statistics": {"total": {"percentage": 0.2006, "sources": 304}}},
            {"files compared": 304, "duplicated lines %": 0.2},
        ),
        (
            "counts/harness-smoke.json",
            {"runs": 32, "runs with a violation": 0},
            {"harness-smoke runs": 32, "harness-smoke runs with a violation": 0},
        ),
        (
            "playwright/e2e.json",
            {"stats": {"expected": 9, "unexpected": 0, "flaky": 1, "skipped": 0}},
            {"e2e passed": 9, "e2e failed": 0, "e2e flaky": 1, "e2e skipped": 0},
        ),
    ],
)
def test_counts_come_from_what_each_tool_writes(
    tmp_path: Path, pattern: str, content: object, expected: dict[str, float]
) -> None:
    path = tmp_path / pattern
    path.parent.mkdir(exist_ok=True)
    path.write_text(json.dumps(content), encoding="utf-8")
    assert GATE.numbers_since("check", tmp_path, 0) == (expected, [])
    assert GATE.numbers_since("check", tmp_path, path.stat().st_mtime_ns + 1) == ({}, [])
    owner = GATE.WRITERS.get(pattern, path.stem)
    assert GATE.numbers_since(owner, tmp_path, 0) == (expected, [])
    assert GATE.numbers_since("lint", tmp_path, 0) == ({}, []), "a gate beside it takes no counts from it"


@pytest.mark.parametrize("status", [0, 7])
def test_a_damaged_count_file_does_not_change_the_status_of_the_gate(repository: Path, status: int) -> None:
    damage = f"{IN_THE_RUN}(run / 'vitest.json').write_text('{{\"numPassed')"
    assert GATE.main(["test-web", *python(f"{damage}; raise SystemExit({status})")]) == status
    assert (stamp_of("test-web")["numbers"], stamp_of("test-web")["unreadable"]) == ({}, ["vitest.json"])


@pytest.mark.parametrize("damage", ['{"numPassed', "{}", "[]", '"text"'])
def test_a_count_file_that_cannot_be_read_is_named_in_the_stamp_and_the_table(repository: Path, damage: str) -> None:
    write = f"(run / 'vitest.json').write_text({damage!r}); (run / 'junit').mkdir(); "
    more = f"(run / 'junit' / 'test-web.xml').write_text('{JUNIT}'); raise SystemExit(7)"
    assert GATE.main(["test-web", *python(IN_THE_RUN + write + more)]) == 7
    written = stamp_of("test-web")
    assert (written["result"], written["unreadable"]) == ("fail", ["vitest.json"])
    assert written["numbers"]["test-web passed"] == 5
    assert "unreadable: vitest.json |" in STATUS.render(["test-web"], {"test-web": written}, GATE.code_trees())


def test_a_gate_inside_another_shares_its_directory_and_two_runs_do_not(repository: Path) -> None:
    tool = REPOSITORY / "tools" / "run_gate.py"
    show = f"{IN_THE_RUN}print(run)"
    part = [sys.executable, str(tool), "lint", *python(show)]
    inner = f"import subprocess, sys; {show}; sys.stdout.flush(); subprocess.run({part!r})"
    command = [sys.executable, str(tool), "check-fast", *python(inner)]
    first, second = (
        subprocess.run(command, check=True, capture_output=True, text=True).stdout.splitlines() for _ in range(2)
    )
    assert first[0] == first[1]
    assert second[0] == second[1]
    assert first[0] != second[0]
    assert Path(first[0]).parent == repository / GATE.RUNS


def test_a_run_directory_of_another_checkout_is_not_used(repository: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    other = repository.parent / "other"
    monkeypatch.setenv("RUN_DIR", str(other))
    assert GATE.main(["lint", *python(f"{IN_THE_RUN}(run / 'vitest.json').write_text('')")]) == 0
    assert not other.exists()


def test_old_run_directories_are_removed_but_never_a_live_one(repository: Path) -> None:
    ended = [repository / GATE.RUNS / f"{number:019}-1" for number in range(GATE.KEPT_RUNS + 5)]
    for directory in ended:
        directory.mkdir(parents=True)
        (directory / "vitest.json").write_text("{}", encoding="utf-8")
    alive = ended[0]
    with (alive / "live").open("w") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        assert GATE.main(["lint", *python("")]) == 0
    left = sorted(path.name for path in (repository / GATE.RUNS).iterdir() if path.is_dir())
    assert left[0] == alive.name
    assert len(left) == GATE.KEPT_RUNS + 1
    assert GATE.main(["lint", *python("")]) == 0
    assert not alive.exists()


def test_a_run_lives_as_long_as_its_command_even_without_the_wrapper(repository: Path) -> None:
    wait = f"{IN_THE_RUN}os.kill(os.getppid(), 9); print(run, flush=True); input()"
    tool = REPOSITORY / "tools" / "run_gate.py"
    wrapper = subprocess.Popen(
        [sys.executable, str(tool), "lint", *python(wait)], stdin=subprocess.PIPE, stdout=subprocess.PIPE, text=True
    )
    assert wrapper.stdout is not None
    directory = Path(wrapper.stdout.readline().strip())
    assert wrapper.wait() == -signal.SIGKILL
    with (directory / "live").open("w") as lock:
        with pytest.raises(BlockingIOError):
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        wrapper.communicate("\n")
        fcntl.flock(lock, fcntl.LOCK_EX)


def test_the_run_that_started_last_owns_the_stamp(repository: Path) -> None:
    tool = REPOSITORY / "tools" / "run_gate.py"
    later = [sys.executable, str(tool), "lint", *python("raise SystemExit(3)")]
    # The later run starts and ends inside the earlier one, which then passes.
    assert GATE.main(["lint", *python(f"import subprocess; subprocess.run({later!r})")]) == 0
    assert stamp_of("lint")["result"] == "fail"
    taken = f"import pathlib; pathlib.Path({str(GATE.STAMPS / 'lint.json')!r}).unlink()"
    assert GATE.main(["lint", *python(taken)]) == 0
    assert not (GATE.STAMPS / "lint.json").exists()


@pytest.mark.parametrize("path", ["tests/a.py", "tools/a.py", "bench/a.py", "Makefile", "uv.lock", "web/e2e/a.ts"])
@pytest.mark.parametrize("commit", [False, True])
def test_a_run_during_which_its_other_inputs_changed_is_not_clean(repository: Path, path: str, commit: bool) -> None:
    change = f"import pathlib, subprocess; p = pathlib.Path({path!r}); p.parent.mkdir(exist_ok=True); p.touch(); "
    save = (
        "subprocess.run(['git', 'add', '.'], check=True); subprocess.run(['git', '-c', 'user.name=t', '-c', "
        "'user.email=t@example.invalid', 'commit', '-qm', 'x'], check=True)"
    )
    assert GATE.main(["lint", *python(change + (save if commit else ""))]) == 0
    assert stamp_of("lint")["clean"] is False
    assert stamp_of("lint")["trees"] == GATE.code_trees()


MAKEFILE = (REPOSITORY / "Makefile").read_text(encoding="utf-8")
GATES = re.sub(r"\\\n", " ", re.findall(r"^GATES := ((?:.*\\\n)*.*)", MAKEFILE, re.MULTILINE)[0]).split()


@pytest.mark.parametrize("gate", GATES)
def test_a_gate_that_ran_nothing_of_what_it_exists_to_run_is_not_a_pass(gate: str, repository: Path) -> None:
    """A new gate needs a statement in WORK of the counts, or parts, without which it proves nothing."""
    work = GATE.WORK[gate]
    if work == GATE.PARTS:
        assert GATE.result_of(gate, {}, {}) == "skipped"
        assert GATE.result_of(gate, {}, {"a": "skipped", "b": "interrupted"}) == "skipped"
        assert GATE.result_of(gate, {}, {"a": "skipped", "b": "pass"}) == "pass"
        return
    full = dict.fromkeys(work, 1)
    assert GATE.result_of(gate, full, {}) == "pass"
    recipe = MAKEFILE.partition(f"\n{gate}.run:")[2].partition("\n\n")[0]
    for name in work:
        assert GATE.result_of(gate, {**full, name: 0}, {}) == "skipped"
        # The recipe has the tool write the file that the count is read from.
        files = {"web tests passed": "vitest.json", "files compared": "jscpd"}
        assert files.get(name, f"/{name.split()[0]}.") in recipe
    assert GATE.main([gate, *python("")]) == 0
    assert stamp_of(gate)["result"] == ("skipped" if work else "pass")


def test_the_statements_are_of_the_gates_of_the_makefile(capsys: pytest.CaptureFixture[str]) -> None:
    assert list(GATE.WORK) == GATES
    assert GATE.main(["new-gate", *python("")]) == 2
    assert "what the gate new-gate must have run" in capsys.readouterr().err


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


def test_a_failed_gate_did_not_meet_its_time_target() -> None:
    text = STATUS.render(["check"], {"check": stamp(result="fail", duration_s=3)}, TREES)
    assert "| `make check` | fail | 3 s |" in text
    assert ", met |" not in text


def test_a_run_with_overrides_or_a_skip_is_not_shown_as_the_plain_gate() -> None:
    changed = STATUS.render(["check"], {"check": stamp(overrides="SEEDS=1", duration_s=3)}, TREES)
    assert "| `make check SEEDS=1` | pass | 3 s | under 12 min |" in changed
    assert "`make check`" not in changed
    skipped = {"engine-smoke": stamp(result="skipped"), "check": stamp(skipped=["engine-smoke"])}
    text = STATUS.render(["check", "engine-smoke"], skipped, TREES)
    assert "| `make check` | pass, without engine-smoke (skipped) |" in text
    assert "| `make engine-smoke` | skipped |" in text
    for reported, gates in ((changed, ["check"]), (text, ["check", "engine-smoke"])):
        assert STATUS.stale_gates(reported, {**TREES, "src": "e" * 40}) == gates


def test_an_unknown_result_is_an_error() -> None:
    with pytest.raises(ValueError, match="unknown gate result 'passed'"):
        STATUS.render(["check"], {"check": stamp(result="passed")}, TREES)


def test_a_table_edited_by_hand_is_not_what_its_stamps_give() -> None:
    for stamps in ({}, {"check": stamp()}):
        table = STATUS.render(["check", "dup"], stamps, TREES)
        text = f"before\n<!-- generated:gates -->\n{table}\n<!-- /generated:gates -->\nafter"
        assert not STATUS.edited(text)
        for old, new in (("not run on the current code", "pass"), ("| none |", "| met |"), ('"gates"', '"gate"')):
            assert STATUS.edited(text.replace(old, new)), (old, new)
    for old, new in (("| pass |", "| passed |"), ("1,692", "1,693"), ('"pass"', '"passed"'), ("<!-- stamps", "<!-- ")):
        assert STATUS.edited(text.replace(old, new)), (old, new)


def test_what_a_passed_gate_left_out_is_named_beside_its_result() -> None:
    counts = {"bench results": 9, "bench engine rows not run": 1, "e2e skipped": 0, "web tests failed": 0}
    text = STATUS.render(["bench"], {"bench": stamp(numbers=counts)}, TREES)
    assert "| `make bench` | pass, bench engine rows not run: 1 |" in text
    assert STATUS.stale_gates(text, {**TREES, "src": "e" * 40}) == ["bench"]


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
def make(repository: Path, monkeypatch: pytest.MonkeyPatch) -> Callable[..., subprocess.CompletedProcess[str]]:
    """The Makefile of this repository over a stand-in for uv, which runs the wrapper for real and
    any other command as ``commands.sh``."""
    # The gate that runs these tests hands its own variables down: `make test-fast SEEDS=3`, CACHE=no.
    for name in (
        "MAKEFLAGS",
        "MFLAGS",
        "RUN_DIR",
        "SEEDS",
        "MACHINE",
        "SOAK_SECONDS",
        "SOAK_STEPS",
        "SOAK_WORKERS",
        "CACHE",
    ):
        monkeypatch.delenv(name, raising=False)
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


def test_an_engine_smoke_that_was_skipped_is_not_stamped_as_a_pass(
    repository: Path, make: Callable[..., subprocess.CompletedProcess[str]]
) -> None:
    (repository / "commands.sh").write_text('echo "skipped: a binary is not installed"\n', encoding="utf-8")
    git("commit", "-qam", "skip")
    make("engine-smoke")
    assert stamp_of("engine-smoke")["result"] != "pass"


def test_gates_started_side_by_side_do_not_look_for_the_job_slots_of_their_make(
    repository: Path, make: Callable[..., subprocess.CompletedProcess[str]]
) -> None:
    ended = make("-j2", "typecheck", "date-shift", "SEEDS=3")
    assert (ended.returncode, ended.stderr) == (0, "")
    assert "SEEDS=3" in stamp_of("typecheck")["overrides"].split()


def test_only_the_options_of_make_lose_their_job_slots() -> None:
    kept = r"NOTE=a\ -j2\ b DIR=/x-j2/y"
    assert GATE.without_job_slots(f"w -j2 --jobserver-auth=3,4 -- {kept}") == f"w -- {kept}"
    assert GATE.without_job_slots(" -j --jobserver-auth=fifo:/tmp/GMfifo1") == ""
    assert GATE.without_job_slots("k --include-dir=/x-j2") == "k --include-dir=/x-j2"


def path_with_npx(repository: Path) -> str:
    """The PATH, as make takes it, with a stand-in for npx that does nothing."""
    (repository / "web").mkdir(exist_ok=True)
    npx = repository / "npx"
    npx.write_text("#!/bin/sh\n", encoding="utf-8")
    npx.chmod(0o755)
    return f"PATH={repository}:/usr/bin:/bin"


def test_the_types_are_checked_after_the_files_they_come_from_are_generated(
    repository: Path, make: Callable[..., subprocess.CompletedProcess[str]]
) -> None:
    """``npm run gen`` writes web/src/generated, which tsc reads: a check beside it judges the files
    of the schema before. The stand-in for ``gen`` gives tsc every chance to start too early."""
    (repository / "web").mkdir(exist_ok=True)
    os.mkfifo(repository / "types-started")
    npm = repository / "npm.sh"
    npm.write_text(
        f"""#!/bin/bash
cd {repository}
case "$*" in
  "run gen") read -r -t 2 <> types-started; touch out/generated;;
  *tsc*) [ -e out/generated ]; early=$?; echo started 1<> types-started; exit $early;;
esac
""",
        encoding="utf-8",
    )
    npm.chmod(0o755)
    for gate in ("check-fast", "check"):
        (repository / "out" / "generated").unlink(missing_ok=True)
        make(gate, f"NPM={npm}", path_with_npx(repository))
        assert stamp_of("typecheck")["result"] == "pass", gate


def test_the_evidence_that_full_writes_is_judged_after_it_is_written(
    make: Callable[..., subprocess.CompletedProcess[str]],
) -> None:
    """``check`` comes first in ``full`` and saw only the evidence that was there before."""
    lines = make("-n", "full.run").stdout.splitlines()
    written = next(index for index, line in enumerate(lines) if "out/gates/report.json" in line)
    for judge in ("out/gates/evidence-budget.json", "check_disclosure.py"):
        assert any(judge in line for line in lines[written:]), judge


def test_overrides_of_make_are_recorded_for_the_gate_and_its_parts(
    repository: Path, make: Callable[..., subprocess.CompletedProcess[str]], monkeypatch: pytest.MonkeyPatch
) -> None:
    assert make("check-fast", "SEEDS=3", path_with_npx(repository)).returncode == 0
    for gate in ("check-fast", "lint"):
        assert "SEEDS=3" in stamp_of(gate)["overrides"].split()
    monkeypatch.setenv("SOAK_SECONDS", "5")
    assert make("soak").returncode == 0
    assert "SOAK_SECONDS=5" in stamp_of("soak")["overrides"].split()
    monkeypatch.delenv("SOAK_SECONDS")
    (repository / "commands.sh").write_text('[ -z "${GATE_OVERRIDES+set}" ]\n', encoding="utf-8")
    assert make("soak").returncode == 0
    # The stand-ins of this test are the only overrides left.
    assert [word.partition("=")[0] for word in sorted(stamp_of("soak")["overrides"].split())] == ["NPM", "UV"]


def test_a_check_rests_on_no_cache_and_a_check_fast_may(
    repository: Path, make: Callable[..., subprocess.CompletedProcess[str]]
) -> None:
    (repository / "commands.sh").write_text('echo "$*" >> "$RUN_DIR/calls"\n', encoding="utf-8")
    for gate, told in (("check-fast", ["mypy"]), ("check", ["mypy --cache-dir=/dev/null"])):
        assert make(gate, path_with_npx(repository)).returncode == 0
        calls = (GATE.RUNS / stamp_of(gate)["run"] / "calls").read_text(encoding="utf-8").splitlines()
        assert [call.partition("run ")[2] for call in calls if "mypy" in call] == told
    assert "CACHE=no" in stamp_of("lint")["overrides"].split()


def test_a_check_runs_the_code_and_not_the_bytecode_of_an_earlier_state(
    repository: Path, make: Callable[..., subprocess.CompletedProcess[str]]
) -> None:
    """Python takes bytecode for current when the size and the second of its source are the same."""
    module = repository / "src" / "judged.py"
    module.write_text("CODE = 0\n", encoding="utf-8")
    judge = "import sys; sys.path.insert(0, 'src'); import judged; sys.exit(judged.CODE)"
    commands = f'case "$*" in *"run pytest"*"fast or model"*) exec {sys.executable} -c "{judge}";; esac\n'
    (repository / "commands.sh").write_text(commands, encoding="utf-8")
    assert make("check", path_with_npx(repository)).returncode == 0
    before = module.stat()
    module.write_text("CODE = 1\n", encoding="utf-8")
    os.utime(module, ns=(before.st_atime_ns, before.st_mtime_ns))
    assert make("check", path_with_npx(repository)).returncode != 0


@pytest.mark.parametrize(("settings", "cached"), [((), True), (("CACHE=no",), False), (("CACHE=of",), False)])
def test_no_part_of_lint_and_typecheck_takes_a_cache_when_told_so(
    make: Callable[..., subprocess.CompletedProcess[str]], settings: tuple[str, ...], cached: bool
) -> None:
    lines = make("-n", "NPM=npm", "lint-py", "lint-web", "typecheck.run", *settings).stdout.splitlines()
    commands = {tool: next(line for line in lines if tool in line) for tool in ("eslint", "prettier", "tsc", "mypy")}
    assert [" --cache " in commands[tool] for tool in ("eslint", "prettier")] == [cached, cached]
    assert ("--incremental" in commands["tsc"], "/dev/null" in commands["mypy"]) == (cached, not cached)
    # These go by the time of a file, so a file put back with its old time would pass unread.
    assert all("--no-cache" in line for line in lines if "ruff" in line or "lint-imports" in line)


def test_a_check_says_which_part_was_skipped_and_still_passes(
    repository: Path, make: Callable[..., subprocess.CompletedProcess[str]]
) -> None:
    skip = 'case "$*" in *engine_smoke*) echo "skipped: a binary is not installed";; esac\n'
    (repository / "commands.sh").write_text(skip, encoding="utf-8")
    ended = make("check", path_with_npx(repository))
    assert ended.returncode == 0, ended.stderr
    assert stamp_of("engine-smoke")["result"] == "skipped"
    assert stamp_of("check")["result"] == "pass"
    assert "engine-smoke" in stamp_of("check")["skipped"]
    assert not {"lint", "typecheck", "check-fast"} & set(stamp_of("check")["skipped"])
    assert make("engine-required").returncode != 0
    assert stamp_of("engine-required")["result"] == "fail"


def test_a_skipped_engine_smoke_fails_the_full_gate_before_any_other_part(
    repository: Path, make: Callable[..., subprocess.CompletedProcess[str]]
) -> None:
    skip = 'case "$*" in *engine_smoke*) echo "skipped: a binary is not installed";; esac\n'
    (repository / "commands.sh").write_text(skip, encoding="utf-8")
    assert make("full", path_with_npx(repository)).returncode != 0
    results = {path.stem: stamp_of(path.stem)["result"] for path in GATE.STAMPS.iterdir()}
    assert results == {"full": "fail", "engine-required": "fail"}


def test_engine_tests_that_were_all_skipped_are_not_stamped_as_a_pass(
    repository: Path, make: Callable[..., subprocess.CompletedProcess[str]]
) -> None:
    """What pytest does without the stack: it exits 0 and reports every test as skipped."""
    report = '<testsuites><testsuite tests="16" failures="0" errors="0" skipped="16"/></testsuites>'
    write = f'mkdir -p "$RUN_DIR/junit"\necho \'{report}\' > "$RUN_DIR/junit/test-engine.xml"\n'
    (repository / "commands.sh").write_text(write, encoding="utf-8")
    make("test-engine")
    assert stamp_of("test-engine")["numbers"]["test-engine skipped"] == 16
    assert stamp_of("test-engine")["result"] != "pass"


def test_a_run_that_ignores_errors_is_not_stamped_as_a_plain_pass(
    repository: Path, make: Callable[..., subprocess.CompletedProcess[str]]
) -> None:
    (repository / "commands.sh").write_text("exit 3\n", encoding="utf-8")
    make("-i", "typecheck")
    assert stamp_of("typecheck")["result"] != "pass"


def test_each_soak_has_its_progress_in_the_directory_of_its_run(
    repository: Path, make: Callable[..., subprocess.CompletedProcess[str]]
) -> None:
    """Progress that an earlier soak left can neither be added to nor end the gate at once."""
    (repository / "commands.sh").write_text('echo "$@" >> out/commands.txt\n', encoding="utf-8")
    for _ in range(2):
        assert make("soak").returncode == 0
    lines = (repository / "out" / "commands.txt").read_text(encoding="utf-8").splitlines()
    progress = [Path(line.partition(" --out ")[2].split()[0]) for line in lines]
    assert len(set(progress)) == 2
    assert {path.parent.parent for path in progress} == {repository / GATE.RUNS}


def test_a_damaged_stamp_is_a_gate_that_has_not_run(repository: Path) -> None:
    (repository / "docs").mkdir()
    STATUS.STATUS.write_text("<!-- generated:gates -->\n<!-- /generated:gates -->\n", encoding="utf-8")
    GATE.STAMPS.mkdir(parents=True)
    (GATE.STAMPS / "lint.json").write_text('{"gate": "lint", "resu', encoding="utf-8")
    assert STATUS.main(["lint"]) == 0
    assert f"| `make lint` | {STATUS.NOT_RUN} |" in STATUS.STATUS.read_text(encoding="utf-8")


def test_status_reports_no_gate_that_ran_on_other_code(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.chdir(REPOSITORY)
    text = STATUS.STATUS.read_text(encoding="utf-8")
    assert "<!-- generated:gates -->" in text
    stale = STATUS.stale_gates(text, GATE.code_trees())
    assert stale == [], "docs/STATUS.md reports runs of other code; run: make status"
    assert not STATUS.edited(text), "the gate table of docs/STATUS.md is not what make status wrote"
