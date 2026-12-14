"""The guard that holds each package to its own coverage floor."""

from __future__ import annotations

import importlib.util
import json
import sys
from pathlib import Path
from types import ModuleType
from typing import Any

import pytest


def _load() -> ModuleType:
    path = Path(__file__).resolve().parents[2] / "tools" / "check_coverage.py"
    spec = importlib.util.spec_from_file_location("check_coverage", path)
    assert spec is not None
    assert spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module
    spec.loader.exec_module(module)
    return module


GUARD = _load()


def summary(statements: int, covered: int, branches: int = 0, covered_branches: int = 0) -> dict[str, Any]:
    return {
        "summary": {
            "num_statements": statements,
            "covered_lines": covered,
            "num_branches": branches,
            "covered_branches": covered_branches,
        }
    }


def report(**packages: dict[str, Any]) -> dict[str, Any]:
    """A report with one file per named package and every other expected package fully covered."""
    files = {f"src/tidewater/{name}/module.py": summary(10, 10) for name in GUARD.PACKAGES}
    files.update({f"src/tidewater/{name}/module.py": measured for name, measured in packages.items()})
    return {"files": files}


def test_a_file_belongs_to_the_first_directory_under_the_source_root() -> None:
    assert GUARD.package_of("src/tidewater/iceberg/scan.py") == "iceberg"
    assert GUARD.package_of("/abs/checkout/src/tidewater/harness/mutants/x.py") == "harness"
    assert GUARD.package_of("src\\tidewater\\core\\types.py") == "core"
    assert GUARD.package_of("src/tidewater/__init__.py") is None
    assert GUARD.package_of("bench/model.py") is None


def test_the_figure_combines_statements_and_branches_over_the_files_of_a_package() -> None:
    files = {
        "src/tidewater/core/a.py": summary(80, 70, 20, 10),
        "src/tidewater/core/b.py": summary(20, 20),
        "src/tidewater/__init__.py": summary(1, 0),
    }
    totals = GUARD.by_package({"files": files})
    assert set(totals) == {"core"}
    assert totals["core"] == GUARD.Coverage(100, 90, 20, 10)
    assert totals["core"].percent == pytest.approx(100 * 100 / 120)


def test_a_package_without_statements_counts_as_covered() -> None:
    assert GUARD.Coverage().percent == 100.0


@pytest.mark.parametrize(
    ("package", "covered", "passes"),
    [
        ("core", 90, True),
        ("core", 89, False),
        ("iceberg", 89, False),
        ("engine", 89, False),
        ("harness", 89, True),
        ("harness", 80, True),
        ("harness", 79, False),
        ("meter", 79, False),
    ],
)
def test_three_packages_have_a_floor_of_ninety_and_the_rest_of_eighty(package: str, covered: int, passes: bool) -> None:
    lines, passed = GUARD.judge(GUARD.by_package(report(**{package: summary(100, covered)})))
    assert passed is passes
    assert len(lines) == len(GUARD.PACKAGES)
    (line,) = [text for text in lines if f"tidewater.{package}:" in text]
    assert line.endswith("ok" if passes else "FAIL")
    assert f"{covered:.2f} percent" in line


def test_an_expected_package_missing_from_the_report_fails() -> None:
    full = report()
    del full["files"]["src/tidewater/store/module.py"]
    lines, passed = GUARD.judge(GUARD.by_package(full))
    assert not passed
    assert "coverage: tidewater.store: not measured (floor 80) FAIL" in lines


def test_a_package_the_list_does_not_name_is_held_to_eighty() -> None:
    lines, passed = GUARD.judge(GUARD.by_package(report(newcomer=summary(10, 7))))
    assert not passed
    assert "coverage: tidewater.newcomer: 70.00 percent (floor 80) FAIL" in lines


def test_the_expected_packages_are_the_directories_of_the_source_tree() -> None:
    root = Path(__file__).resolve().parents[2] / "src" / "tidewater"
    assert set(GUARD.PACKAGES) == {path.name for path in root.iterdir() if (path / "__init__.py").is_file()}


def test_main_reads_the_report_and_prints_one_line_per_package(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    path = tmp_path / "coverage.json"
    path.write_text(json.dumps(report(engine=summary(100, 95, 100, 80))), encoding="utf-8")
    assert GUARD.main(["check_coverage", str(path)]) == 1
    printed = capsys.readouterr().out.splitlines()
    assert len(printed) == len(GUARD.PACKAGES)
    assert "coverage: tidewater.engine: 87.50 percent (floor 90) FAIL" in printed
    path.write_text(json.dumps(report()), encoding="utf-8")
    assert GUARD.main(["check_coverage", str(path)]) == 0


def test_main_fails_without_a_report(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    assert GUARD.main(["check_coverage", str(tmp_path / "absent.json")]) == 1
    assert "does not exist" in capsys.readouterr().out
