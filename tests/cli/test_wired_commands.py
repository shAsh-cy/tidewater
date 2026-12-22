import argparse
import json
from pathlib import Path

import pytest
from bench.__main__ import counts as bench_counts
from bench.runner import SuiteRun
from bench.suite import SuiteOutput

from tidewater.cli import bench, report, stack
from tidewater.cli.main import main
from tidewater.core.errors import EnvironmentProblemError
from tidewater.stack.stack import Stack, StackStatus


def test_bench_command_line() -> None:
    args = argparse.Namespace(suite="plan", runs=1, quick=True, evidence=Path("ev"), summary=None)
    assert bench.bench_command(args)[1:] == ["-m", "bench", "plan", "--runs", "1", "--evidence", "ev", "--quick"]
    args.quick = False
    args.summary = Path("counts.json")
    assert bench.bench_command(args)[-2:] == ["--summary", "counts.json"]


def test_bench_needs_a_checkout(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.chdir(tmp_path)
    with pytest.raises(EnvironmentProblemError, match="bench/ not found"):
        bench.run(argparse.Namespace(suite="plan", runs=1, quick=True, evidence=Path("ev"), summary=None))
    assert main(["bench", "plan"]) == 6


def test_bench_runs_the_module(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    (tmp_path / "bench").mkdir()
    (tmp_path / "bench" / "__main__.py").write_text("import sys\nsys.exit(7)\n", encoding="utf-8")
    monkeypatch.chdir(tmp_path)
    assert main(["bench", "plan", "--quick"]) == 7


def test_report_builds_a_summary_with_nulls_for_missing_evidence(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    monkeypatch.chdir(tmp_path)
    (tmp_path / "docs").mkdir()
    (tmp_path / "README.md").write_text("# x\n", encoding="utf-8")
    assert report.doc_paths(tmp_path) == [tmp_path / "README.md"]
    assert main(["report", "-o", str(tmp_path / "evidence")]) == 0
    summary = json.loads((tmp_path / "evidence" / "summary.json").read_text(encoding="utf-8"))
    assert all(metric["value"] is None for metric in summary["metrics"])
    assert "not generated" in capsys.readouterr().out
    counts = tmp_path / "counts.json"
    assert main(["report", "-o", str(tmp_path / "evidence"), "--no-docs", "--summary", str(counts)]) == 0
    assert json.loads(counts.read_text(encoding="utf-8")) == {"documents": 0, "documents missing": 5}


def test_bench_counts_an_engine_that_is_not_installed_as_not_run(tmp_path: Path) -> None:
    rows = [{"engine": "a", "status": "ran"}, {"engine": "b", "status": "failed"}, {"engine": "c", "status": "not_run"}]
    done = [
        SuiteRun("plan", 1.0, SuiteOutput(results=[{}, {}]), tmp_path),
        SuiteRun("engines", 1.0, SuiteOutput(engines=rows), tmp_path),
    ]
    assert bench_counts(done) == {"results": 2, "engine rows run": 2, "engine rows not run": 1}


@pytest.mark.parametrize(("action", "running", "code"), [("up", True, 0), ("up", False, 6), ("down", False, 0)])
def test_stack_actions(
    action: str, running: bool, code: int, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    calls: list[str] = []
    monkeypatch.setattr(Stack, "up", lambda self: calls.append("up"))
    monkeypatch.setattr(Stack, "down", lambda self: calls.append("down"))
    monkeypatch.setattr(
        Stack, "status", lambda self: StackStatus(services={"postgres": running}, proxies=False, ports=None)
    )
    assert stack.run(argparse.Namespace(action=action)) == code
    assert calls == [action]
    assert ("running" if running else "stopped") in capsys.readouterr().out
