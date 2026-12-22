"""The tiers of the tests, the time a test of each may take, and where a run keeps its files."""

from __future__ import annotations

import os
import subprocess
import sys
from collections.abc import Sequence
from pathlib import Path

import pytest

from tests import conftest
from tests.tools.loading import REPOSITORY, load_tool

TIMES = load_tool("check_test_times")
PASSES = "def test_it():\n    pass\n"


def run_pytest(directory: Path, code: str, *arguments: str) -> subprocess.CompletedProcess[str]:
    """Pytest over one file with the settings and the conftest of this repository."""
    (directory / "conftest.py").write_text((REPOSITORY / "tests" / "conftest.py").read_text(encoding="utf-8"))
    (directory / "test_one.py").write_text(code, encoding="utf-8")
    command = [sys.executable, "-m", "pytest", "-c", str(REPOSITORY / "pyproject.toml"), "--rootdir", str(directory)]
    return subprocess.run(
        [*command, "--no-cov", *arguments, str(directory)], check=False, capture_output=True, text=True, cwd=directory
    )


def test_every_test_is_in_exactly_one_tier(request: pytest.FixtureRequest) -> None:
    items = request.session.items
    assert items
    for item in items:
        assert len([tier for tier in conftest.TIERS if item.get_closest_marker(tier)]) == 1, item.nodeid


class Item:
    """What the conftest sees of a test: its fixtures and the names of its markers."""

    def __init__(self, *markers: str, fixtures: Sequence[str] = ()) -> None:
        self.nodeid = "test_one.py::test_it"
        self.fixturenames = fixtures
        self.markers = list(markers)

    def get_closest_marker(self, name: str) -> str | None:
        return name if name in self.markers else None

    def add_marker(self, name: str) -> None:
        self.markers.append(name)


def test_a_test_without_a_tier_is_fast_unless_it_runs_worlds_of_the_harness() -> None:
    items = [Item(), Item(fixtures=("tmp_path", conftest.OF_THE_MODEL)), Item("slow", fixtures=[conftest.OF_THE_MODEL])]
    conftest.pytest_collection_modifyitems(items)  # type: ignore[arg-type]  # stands in for pytest's items
    assert [item.markers for item in items] == [["fast"], ["model"], ["slow"]]


def test_a_test_in_two_tiers_is_refused() -> None:
    with pytest.raises(pytest.UsageError, match="is in more than one tier: model, slow"):
        conftest.pytest_collection_modifyitems([Item("slow", "model")])  # type: ignore[list-item]  # as above


@pytest.mark.model
def test_a_worker_that_crashes_fails_the_run(tmp_path: Path) -> None:
    ended = run_pytest(tmp_path, f"import os\n\ndef test_crash():\n    os._exit(0)\n\n{PASSES}", "-n", "2")
    assert ended.returncode == pytest.ExitCode.TESTS_FAILED
    assert "crashed while running" in ended.stdout


def test_a_test_over_the_limit_of_its_tier_fails_the_check(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    report = tmp_path / "junit.xml"
    # Starting pytest takes CPU time as well, so the test counts from its own beginning.
    busy = (
        "import time\n\ndef test_busy():\n    end = time.process_time() + 0.5\n    while time.process_time() < end:\n"
    )
    busy += "        pass\n"
    assert run_pytest(tmp_path, busy, f"--junitxml={report}").returncode == 0
    assert TIMES.main(["check", str(report)]) == 0
    assert "test times: fast: 1 tests" in capsys.readouterr().out
    monkeypatch.setattr(TIMES, "LIMITS", {"fast": 0.4})
    assert TIMES.main(["check", str(report)]) == 1
    assert "FAIL test_one::test_busy took" in capsys.readouterr().out


def test_a_report_without_times_is_not_a_pass(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    report = tmp_path / "junit.xml"
    report.write_text('<testsuites><testsuite><testcase name="t"/></testsuite></testsuites>', encoding="utf-8")
    assert TIMES.main(["check", str(report)]) == 1
    assert "holds no test with a time" in capsys.readouterr().out


def test_every_tier_has_a_limit() -> None:
    assert set(TIMES.LIMITS) == set(conftest.TIERS)


def test_a_run_keeps_its_files_in_memory_and_clears_those_of_runs_that_ended(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.delenv("TMPDIR", raising=False)
    monkeypatch.setattr("tempfile.tempdir", None)
    ended = subprocess.Popen(["true"])
    ended.wait()
    left, alive = (tmp_path / f"tidewater-tests-{pid}" for pid in (ended.pid, os.getppid()))
    left.mkdir()
    alive.mkdir()
    conftest.keep_temporary_files_in_memory(tmp_path)
    own = tmp_path / f"tidewater-tests-{os.getpid()}"
    assert sorted(tmp_path.iterdir()) == sorted([alive, own])
    assert os.environ["TMPDIR"].startswith(str(own))


def test_a_directory_that_was_chosen_stays(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("TMPDIR", "/chosen")
    conftest.keep_temporary_files_in_memory(tmp_path)
    assert os.environ["TMPDIR"] == "/chosen"
    assert list(tmp_path.iterdir()) == []
