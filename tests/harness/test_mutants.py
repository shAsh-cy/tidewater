"""The mutant runner: the catalog, the patches, one real search and the published documents."""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from tidewater.core.errors import EnvironmentProblemError, UsageError
from tidewater.core.invariants import InvariantId
from tidewater.harness.mutants import (
    MUTANTS,
    NOT_APPLICABLE,
    STATUS_NOT_APPLICABLE,
    MutantOptions,
    chosen_mutants,
    default_patch_dir,
    main,
    package_copy,
    run_mutants,
)
from tidewater.report.validate import validate_document


class TestMutants:
    def test_catalog_is_complete_and_every_patch_applies(self, tmp_path: Path) -> None:
        numbered = [spec.id for spec in MUTANTS if "+" not in spec.id]
        assert numbered == [f"B{number:02d}" for number in range(1, 17)]
        known = {invariant.value for invariant in InvariantId}
        for index, spec in enumerate(MUTANTS):
            assert set(spec.expected) <= known
            if spec.id in NOT_APPLICABLE:
                assert spec.decision
                continue
            copy = package_copy(tmp_path / f"copy-{index}", [default_patch_dir() / name for name in spec.patch_names])
            assert (copy / "tidewater" / "__init__.py").is_file()

    def test_patch_that_does_not_apply_is_an_error(self, tmp_path: Path) -> None:
        bad = tmp_path / "bad.patch"
        header = "--- a/src/tidewater/engine/proof.py\n+++ b/src/tidewater/engine/proof.py\n"
        bad.write_text(header + "@@ -1,1 +1,1 @@\n-nothing like this\n+x\n")
        with pytest.raises(EnvironmentProblemError):
            package_copy(tmp_path / "copy", [bad])
        with pytest.raises(EnvironmentProblemError):
            package_copy(tmp_path / "other", [tmp_path / "missing.patch"])

    def test_unknown_mutant_is_refused(self) -> None:
        with pytest.raises(UsageError):
            chosen_mutants(["B99"])
        assert [spec.id for spec in chosen_mutants(["B03", "B01"])] == ["B03", "B01"]

    def test_one_mutant_is_found_and_the_control_is_clean(self, tmp_path: Path) -> None:
        options = MutantOptions(searches=1, budget_steps=10, only=("B09", "B13"), workers=3, minimize_tests=6)
        result = run_mutants(options)
        assert result.control_violations == []
        assert result.exit_code == 0
        assert result.missed == []
        document = result.document("2026-12-05T00:00:00Z")
        validate_document(document)
        found, skipped = document["mutants"]
        assert (found["id"], found["detected"], found["searches"]) == ("B09", 1, 1)
        assert found["fired"] == ["I1"]
        assert found["counterexample"] == "mutants/B09.json"
        assert (skipped["status"], skipped["searches"]) == (STATUS_NOT_APPLICABLE, 0)
        assert "docs/adr/0005" in skipped["decision"]
        target = result.publish(tmp_path / "evidence")
        assert target.is_file()
        assert (tmp_path / "evidence" / "mutants" / "B09.json").is_file()
        assert (tmp_path / "evidence" / "mutants.md").read_text() == result.markdown()
        table = result.markdown()
        assert "| B09 |" in table
        assert "not applicable" in table
        assert "Control: 1 of 1" in table

    def test_search_and_minimize_entry_points(self, tmp_path: Path) -> None:
        out = tmp_path / "search.json"
        assert main(["search", "--seed", "2", "--steps", "6", "--work", str(tmp_path / "w"), "--out", str(out)]) == 0
        record = json.loads(out.read_text())
        assert (record["seed"], record["detected"], record["invariant"]) == (2, False, None)
        assert record["steps"] >= 6
        assert record["package"].endswith("tidewater/__init__.py")
        with pytest.raises(UsageError):
            main(["minimize", "--work", str(tmp_path / "m"), "--out", str(out)])
