"""The mutant runner: the catalog, the patches, one real search and the published documents."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import pytest

from tidewater.core.errors import EnvironmentProblemError, UsageError
from tidewater.core.invariants import InvariantId
from tidewater.core.types import OpKind
from tidewater.harness import ops
from tidewater.harness.mutants import (
    EXIT_MISSED_DETECTION,
    MUTANTS,
    NOT_APPLICABLE,
    STATUS_NOT_APPLICABLE,
    STATUS_RAN,
    MutantOptions,
    MutantOutcome,
    MutantsResult,
    chosen_mutants,
    default_patch_dir,
    main,
    package_copy,
    run_mutants,
    work_counts,
)
from tidewater.report.validate import validate_document


class TestMutants:
    def test_catalog_is_complete_and_every_patch_applies(self, tmp_path: Path) -> None:
        numbered = [spec.id for spec in MUTANTS if spec.id.startswith("B") and "+" not in spec.id]
        assert [spec.id for spec in MUTANTS if spec.id[0] in "PS"] == ["S01", "P01"]
        assert numbered == [f"B{number:02d}" for number in range(1, 23)]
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

    @pytest.mark.model
    def test_one_mutant_is_found_and_the_control_is_clean(self, tmp_path: Path) -> None:
        options = MutantOptions(
            searches=1, budget_steps=10, first_seed=2, only=("B09", "B13"), workers=3, minimize_tests=6
        )
        result = run_mutants(options)
        assert result.control_violations == []
        assert result.exit_code == 0
        assert result.missed == []
        document = result.document("2026-12-05T00:00:00Z")
        validate_document(document)
        found, skipped = document["mutants"]
        assert (found["id"], found["detected"], found["searches"]) == ("B09", 1, 1)
        assert "I1" in found["fired"]
        assert (found["other"], found["required"]) == (0, 1)
        assert [(entry["counted"], entry["lane"]) for entry in found["results"]] == [("detected", "maintainer")]
        assert document["control"]["searches"] == 1
        assert document["control"]["violations"] == 0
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
        assert "[1] B13: Not applicable" in table

    def test_search_and_minimize_entry_points(self, tmp_path: Path) -> None:
        out = tmp_path / "search.json"
        assert main(["search", "--seed", "2", "--steps", "6", "--work", str(tmp_path / "w"), "--out", str(out)]) == 0
        record = json.loads(out.read_text())
        assert (record["seed"], record["detected"], record["invariant"]) == (2, False, None)
        assert record["steps"] >= 6
        assert record["package"].endswith("tidewater/__init__.py")
        with pytest.raises(UsageError):
            main(["minimize", "--work", str(tmp_path / "m"), "--out", str(out)])


def record(
    seed: int, invariants: list[str], lane: str | None = "maintainer", op: str | None = "compact"
) -> dict[str, Any]:
    """A search record as the subprocess writes it."""
    return {
        "seed": seed,
        "detected": bool(invariants),
        "invariant": invariants[0] if invariants else None,
        "invariants": invariants,
        "lane": lane if invariants else None,
        "op": op if invariants else None,
        "work": {"compact": {"runs": 3, "with_work": 2}, "orphans": {"runs": 2, "with_work": 0}},
        "excused_refs": 1,
        "not_judged": 2,
        "summary": "x" if invariants else None,
        "steps": 12,
        "seconds": 1.5,
        "ops": [],
    }


def spec(identifier: str) -> Any:
    return chosen_mutants([identifier])[0]


class TestCounting:
    """What counts as a detection, and when the run fails."""

    def test_only_an_expected_invariant_at_a_maintenance_step_is_a_detection(self) -> None:
        b08 = spec("B08")
        assert b08.expected == ("I1",)
        assert b08.count(record(1, ["I5", "I1"])) == "detected"
        assert b08.count(record(2, ["I5"])) == "other"
        assert b08.count(record(3, ["I1"], lane="writer", op="append")) == "other"
        assert b08.count(record(4, [])) == "clean"

    @pytest.mark.parametrize("identifier", ["B04", "B05", "B06", "B05+P01", "B06+P01"])
    def test_naming_a_file_in_use_is_a_detection_where_the_planner_is_wrong(self, identifier: str) -> None:
        assert spec(identifier).count(record(1, ["I8"])) == "detected"

    def test_other_violations_are_published_apart_with_the_list_per_search(self) -> None:
        outcome = MutantOutcome(spec("B08"), STATUS_RAN, [record(1, ["I5", "I1"]), record(2, ["I5"]), record(3, [])])
        document = outcome.document(None)
        assert (document["detected"], document["other"], document["searches"]) == (1, 1, 3)
        assert document["fired"] == ["I1", "I5"]
        assert document["other_fired"] == ["I5"]
        assert [entry["counted"] for entry in document["results"]] == ["detected", "other", "clean"]
        assert [entry["invariants"] for entry in document["results"]] == [["I5", "I1"], ["I5"], []]

    def test_no_detection_at_all_fails_the_run(self) -> None:
        clean = [record(seed, []) for seed in (1, 2, 3)]
        outcomes = [MutantOutcome(item, STATUS_RAN, list(clean)) for item in MUTANTS if item.id not in NOT_APPLICABLE]
        result = MutantsResult(MutantOptions(searches=3), outcomes, list(clean), 1.0)
        assert result.control_violations == []
        assert result.exit_code == EXIT_MISSED_DETECTION
        with_decision = {"B21", "S01"}
        assert {outcome.spec.id for outcome in result.below_minimum} == {
            item.id for item in MUTANTS if item.id not in NOT_APPLICABLE | with_decision
        }

    def test_a_violation_that_is_not_a_detection_does_not_satisfy_the_minimum(self) -> None:
        outcome = MutantOutcome(spec("B08"), STATUS_RAN, [record(1, ["I5"])])
        assert MutantsResult(MutantOptions(searches=1), [outcome], [record(1, [])], 1.0).exit_code == 1

    def test_a_mutant_with_a_decision_may_go_undetected_and_the_table_says_why(self) -> None:
        masked = MutantOutcome(spec("B21"), STATUS_RAN, [record(1, [])])
        found = MutantOutcome(spec("B09"), STATUS_RAN, [record(1, ["I1"])])
        result = MutantsResult(MutantOptions(searches=1), [masked, found], [record(1, [])], 1.0)
        assert result.exit_code == 0
        validate_document(result.document())
        table = result.markdown()
        assert "| 0 of 1 [1] |" in table
        assert "[1] B21: Masked by the local store (docs/adr/0071)" in table
        assert "| compact | 3 | 2 |" in table
        assert "| orphans | 2 | 0 |" in table
        assert "(in all searches): 1 (3) ref losses excused, 2 (6) times a rule was not applied" in table

    def test_a_control_violation_takes_precedence(self) -> None:
        found = MutantOutcome(spec("B09"), STATUS_RAN, [record(1, ["I1"])])
        assert MutantsResult(MutantOptions(searches=1), [found], [record(1, ["I3"])], 1.0).exit_code == 10

    def test_pinned_seeds_replace_the_range(self) -> None:
        options = MutantOptions(searches=2, first_seed=5, pinned=(("B09", (11, 3)),))
        assert options.seeds_for("B09") == (11, 3)
        assert options.seeds_for("B01") == (5, 6)
        assert options.seeds_for("control") == (5, 6)

    def test_work_is_counted_per_run(self) -> None:
        step = dict.fromkeys(("added_data_files", "added_delete_files", "removed_data_files"), 0)
        step.update(removed_delete_files=0, deleted_objects=0)
        base: dict[str, Any] = {**step, "lane": "maintainer", "op": "compact", "snapshot_id": None, "outcome": "ok"}
        steps = [
            {**base},
            {**base, "added_data_files": 1},
            {**base, "outcome": "committed"},
            {**base},
            {**base, "outcome": "nothing-to-do"},
            {**base, "lane": "writer", "op": "append", "outcome": "committed", "snapshot_id": "7"},
        ]
        script = [ops.start(1, OpKind.COMPACT), ops.step(1), ops.finish(1), ops.start(2, OpKind.COMPACT), ops.finish(2)]
        script.append(ops.append(1, 2, days=[0]))
        assert work_counts(script, steps) == {"compact": {"runs": 2, "with_work": 1}}
