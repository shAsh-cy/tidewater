"""The parts of the engine tier that need no stack: the gate, the readers' guard, the matrix cells."""

from __future__ import annotations

import json
from pathlib import Path
from types import SimpleNamespace
from typing import Any, cast

import pyarrow as pa
import pytest

from tests.harness.test_invariants import _Fixed, rows
from tidewater.core.deterministic import ManualClock
from tidewater.core.errors import ReaderUnsupportedError, ReadFailedError, UsageError
from tidewater.core.protocols import MaintenanceRequest
from tidewater.core.types import OpKind
from tidewater.harness import documents, engine_check
from tidewater.harness.engine_check import (
    EngineCell,
    EngineCheckOptions,
    EngineCheckResult,
    FaultRuns,
    judge,
    judge_fault,
    maintenance_outcomes,
    run_engine_check,
    supported_needs,
    unsupported_operations,
)
from tidewater.harness.engine_world import (
    ENGINES,
    FACT_CRASH_AS_CONFLICT,
    EngineWorld,
    GuardedReader,
    first_write,
)
from tidewater.harness.invariants import Violation
from tidewater.harness.run import RunResult
from tidewater.harness.scenarios import COMMIT_FAULTS, SCENARIOS, scenario_named
from tidewater.harness.world import World
from tidewater.report.validate import validate_document
from tidewater.stack.config import BinariesMissingError
from tidewater.stack.forward import ProxiedRequest


def request(method: str, path: str, query: dict[str, tuple[str, ...]] | None = None) -> ProxiedRequest:
    return ProxiedRequest(client="engine", method=method, target=path, path=path, query=query or {}, headers={})


def step(lane: str, op: str, outcome: str, reason: str = "") -> dict[str, Any]:
    return {"index": 0, "lane": lane, "op": op, "by": "x", "outcome": outcome, "reason": reason}


def result_with(
    steps: list[dict[str, Any]], violations: tuple[Violation, ...] = (), facts: dict[str, int] | None = None
) -> RunResult:
    return RunResult(
        root=Path("unused"),
        seed=1,
        engine="engine-x",
        engine_version="0.8.1",
        ops=(),
        steps=tuple(steps),
        frames=(),
        violations=violations,
        evidence=None,
        facts=facts or {},
    )


class TestFirstWrite:
    def test_first_write_of_a_compaction_is_a_data_file_put(self) -> None:
        parks = first_write(OpKind.COMPACT)
        assert parks(request("PUT", "/bucket/wh/t/data/day=1/a.parquet"))
        assert not parks(request("PUT", "/bucket/wh/t/metadata/v2.json"))
        assert not parks(request("GET", "/bucket/wh/t/data/day=1/a.parquet"))

    def test_first_write_of_cleanup_is_a_delete(self) -> None:
        parks = first_write(OpKind.ORPHANS)
        assert parks(request("DELETE", "/bucket/wh/t/data/a.parquet"))
        assert parks(request("POST", "/bucket", {"delete": ("",)}))
        assert not parks(request("PUT", "/bucket/wh/t/data/a.parquet"))


class TestGuardedReader:
    def test_passes_rows_and_unsupported_through(self) -> None:
        table = rows([1, 2])
        assert GuardedReader(_Fixed("a", table)).read(object()) is table  # type: ignore[arg-type]  # the fixed reader ignores the state
        with pytest.raises(ReaderUnsupportedError):
            GuardedReader(_Fixed("a", ReaderUnsupportedError("no"))).read(object())  # type: ignore[arg-type]  # the fixed reader ignores the state

    def test_any_other_error_is_a_failed_read(self) -> None:
        reader = GuardedReader(_Fixed("duck", pa.ArrowInvalid("broken file")))
        assert reader.name == "duck"
        with pytest.raises(ReadFailedError, match="duck: ArrowInvalid: broken file"):
            reader.read(object())  # type: ignore[arg-type]  # the fixed reader ignores the state


class TestWorldArguments:
    def test_unknown_engine_is_refused_before_anything_is_created(self, tmp_path: Path) -> None:
        with pytest.raises(UsageError, match="unknown engine"):
            EngineWorld(None, "w", ["nope"], sandbox=tmp_path)  # type: ignore[arg-type]  # refused before the stack is used
        assert set(ENGINES) == {"tidewater", "zamboni", "pyiceberg", "iceberg-go"}


class TestMatrix:
    def test_outcomes_are_tallied_from_the_maintainer_lane(self) -> None:
        result = result_with(
            [
                step("writer", "append", "committed"),
                step("maintainer", "compact", "ok", "started"),
                step("maintainer", "compact", "committed"),
                step("maintainer", "orphans", "unsupported"),
                step("maintainer", "dangling", "unsupported"),
            ]
        )
        assert maintenance_outcomes(result) == {"committed": 1, "unsupported": 2}
        assert unsupported_operations(result) == ["dangling", "orphans"]

    def test_cells_and_matrix_document(self, tmp_path: Path) -> None:
        scenario = scenario_named("race-the-merge")
        violation = Violation("I1", 4, "rows came back")
        failing = result_with([step("maintainer", "compact", "committed")], (violation,))
        cells = [
            EngineCell(
                "engine-x", scenario, documents.CellStatus.FINDING, "I1 in 3 of 3 runs", failing, 3, 3, invariant="I1"
            ),
            EngineCell("pyiceberg", scenario, documents.CellStatus.NOT_RUN, "the engine could not be run: missing"),
        ]
        result = EngineCheckResult(
            EngineCheckOptions(engines=("engine-x", "pyiceberg")),
            cells,
            versions={"engine-x": "9.9"},
            notes={"pyiceberg": "the engine could not be run: missing"},
        )
        document = result.matrix_document("2026-12-05T00:00:00Z")
        validate_document(document)
        finding, missing = document["cells"]
        assert [engine["version"] for engine in document["engines"]] == ["9.9", "unknown"]
        assert "Tidewater's overwrite recipe" in document["engines"][1]["note"]
        assert "the engine could not be run" in document["engines"][1]["note"]
        assert "note" not in document["engines"][0]
        assert finding["subject"] == scenario.subject
        assert (finding["status"], finding["invariant"], finding["seeds"]) == ("finding", "I1", 3)
        assert finding["finding_status"] == "pending report"
        assert finding["playback"] == "engine-x-race-the-merge"
        assert (missing["status"], missing["playback"], missing["invariant"]) == ("not_run", None, None)
        assert result.exit_code == 10
        target = result.publish(tmp_path / "evidence", tmp_path / "disclosures")
        assert target.name == "matrix.json"
        published = json.loads(target.read_text(encoding="utf-8"))["cells"][0]
        assert published == {
            "engine": "engine-x",
            "scenario": "race-the-merge",
            "tier": "engine",
            "status": "finding",
            "reason": "report pending",
            "disclosure": "pending",
        }
        assert not (tmp_path / "evidence" / "playbacks" / "engine-x-race-the-merge.json").exists()
        records = sorted((tmp_path / "disclosures" / "engine-x-race-the-merge").iterdir())
        assert [path.name.partition("-")[0] for path in records] == ["cell", "playback"]
        result.keep_withheld(tmp_path / "unpublished")
        assert len(list((tmp_path / "unpublished").rglob("*.json"))) == 2

    def test_without_the_stack_every_cell_is_not_run(self, monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
        def missing() -> None:
            raise BinariesMissingError("postgres is not installed", ("postgres",))

        monkeypatch.setattr(engine_check, "find_binaries", missing)
        options = EngineCheckOptions(engines=("tidewater", "zamboni"), scenarios=("race-the-merge",), work_dir=tmp_path)
        result = run_engine_check(options)
        assert [cell.status for cell in result.cells] == [documents.CellStatus.NOT_RUN] * 2
        assert all("postgres is not installed" in cell.reason for cell in result.cells)
        assert result.exit_code == 0
        validate_document(result.matrix_document())
        assert len(SCENARIOS) == 7


COMMITTED = [step("maintainer", "compact", "committed"), step("maintainer", "expire", "unsupported")]
BROKEN = (Violation("I1", 4, "rows came back"),)


class TestJudgement:
    """A pass needs the scenario's subject; a finding needs the same violation every time."""

    def test_a_clean_run_whose_subject_occurred_passes(self) -> None:
        clean = result_with(COMMITTED, facts={"compact:committed": 1})
        judgement = judge([clean], ["compact:committed"], 3)
        assert (judgement.status, judgement.missing) == (documents.CellStatus.PASS, ())
        assert "not offered: expire" in judgement.reason

    def test_a_clean_run_without_its_subject_is_not_a_pass(self) -> None:
        idle = result_with([step("maintainer", "compact", "nothing-to-do")])
        judgement = judge([idle], ["compact:committed", "expire:removed-snapshot"], 3)
        assert judgement.status == documents.CellStatus.NOT_EXERCISED
        assert judgement.missing == ("compact:committed", "expire:removed-snapshot")
        assert "a compaction committed a snapshot" in judgement.reason

    def test_needs_of_operations_the_engine_does_not_offer_are_dropped(self) -> None:
        scenario = scenario_named("fragment-and-heal")
        partial = result_with([*COMMITTED, step("maintainer", "orphans", "unsupported")])
        assert supported_needs(scenario, partial) == ["compact:committed"]

    def test_only_unsupported_outcomes_make_the_cell_unsupported(self) -> None:
        none = result_with([step("maintainer", "dangling", "unsupported")])
        assert judge([none], ["dangling:committed"], 3).status == documents.CellStatus.UNSUPPORTED

    def test_three_violations_in_a_row_are_a_finding(self) -> None:
        bad = result_with(COMMITTED, BROKEN)
        judgement = judge([bad, bad, bad], [], 3)
        assert (judgement.status, judgement.invariant) == (documents.CellStatus.FINDING, "I1")
        assert judgement.shown is bad

    def test_a_violation_that_did_not_repeat_is_observed_and_keeps_its_run(self) -> None:
        bad = result_with(COMMITTED, BROKEN)
        clean = result_with(COMMITTED, facts={"compact:committed": 1})
        judgement = judge([bad, clean], ["compact:committed"], 3)
        assert (judgement.status, judgement.invariant) == (documents.CellStatus.OBSERVED, "I1")
        assert judgement.shown is bad
        assert "did not repeat" in judgement.reason
        other = result_with(COMMITTED, (Violation("I3", 2, "file gone"),))
        assert judge([bad, other], [], 3).status == documents.CellStatus.OBSERVED

    def test_the_crash_replacement_is_named_in_the_reason(self) -> None:
        facts = {FACT_CRASH_AS_CONFLICT: 1, "fault:crash-after-data": 1}
        judgement = judge([result_with(COMMITTED, facts=facts)], ["fault:crash-after-data"], 3)
        assert judgement.status == documents.CellStatus.PASS
        assert "definite conflict" in judgement.reason


def fault_runs(name: str, results: list[RunResult], *, fired: bool = True) -> FaultRuns:
    fault = next(fault for fault in COMMIT_FAULTS if fault.name == name)
    violated = sum(1 for result in results if result.violation is not None)
    return FaultRuns(fault, fired, len(results), violated, judge(results, (), 3))


class TestFaultsAlone:
    """Only an answer that leaves the commit state unknown can make a third-party finding."""

    def test_meanings_follow_the_rest_specification(self) -> None:
        meanings = {fault.name: (fault.status, fault.meaning) for fault in COMMIT_FAULTS}
        assert meanings == {
            "applied-500": (500, "unknown"),
            "applied-504": (504, "unknown"),
            "applied-dropped": (None, "unknown"),
            "applied-503": (503, "failure"),
        }

    def test_a_loss_after_500_three_times_is_a_finding(self) -> None:
        bad = result_with(COMMITTED, BROKEN)
        status, line = judge_fault(fault_runs("applied-500", [bad, bad, bad]))
        assert status == documents.CellStatus.FINDING
        assert line == "applied-500: I1 in 3 of 3 run(s)"

    def test_a_loss_only_after_503_is_an_observation(self) -> None:
        bad = result_with(COMMITTED, BROKEN)
        status, line = judge_fault(fault_runs("applied-503", [bad, bad, bad]))
        assert status == documents.CellStatus.OBSERVED
        assert "lets a client treat this answer as a failed commit" in line

    def test_a_fault_that_never_fired_is_not_exercised(self) -> None:
        clean = result_with(COMMITTED)
        runs = fault_runs("applied-504", [clean], fired=False)
        assert judge_fault(runs) == (documents.CellStatus.NOT_EXERCISED, "applied-504: the fault did not fire")
        assert runs.document() == {
            "fault": "applied-504",
            "meaning": "unknown",
            "fired": False,
            "violated": 0,
            "runs": 1,
            "invariant": None,
        }

    def test_a_fault_that_never_fired_never_makes_a_pass(self) -> None:
        """Also when the engine offers nothing the fault could have met."""
        idle = result_with([step("maintainer", "compact", "unsupported")])
        fault = fault_runs("applied-500", [idle], fired=False)
        assert judge_fault(fault)[0] == documents.CellStatus.NOT_EXERCISED
        whole = judge([result_with(COMMITTED)], (), 3)
        assert engine_check._combined(whole, [fault])[0] == documents.CellStatus.NOT_EXERCISED

    def test_a_violation_without_the_fault_is_told(self) -> None:
        bad = result_with(COMMITTED, BROKEN)
        line = judge_fault(fault_runs("applied-500", [bad, bad, bad], fired=False))[1]
        assert line == "applied-500: I1 in 3 of 3 run(s), the fault did not fire"

    def test_the_cell_takes_the_most_serious_status_and_shows_that_run(self) -> None:
        clean = result_with(COMMITTED, facts={"compact:committed": 1})
        bad = result_with(COMMITTED, BROKEN)
        whole = judge([clean], [], 3)
        faults = [fault_runs("applied-500", [clean]), fault_runs("applied-503", [bad, bad, bad])]
        status, reason, shown, invariant = engine_check._combined(whole, faults)
        assert (status, invariant) == (documents.CellStatus.OBSERVED, "I1")
        assert shown is bad
        assert "each fault alone: applied-500: no violation; applied-503: I1 in 3 of 3 run(s)" in reason
        scenario = scenario_named("ambiguous-commit")
        cell = EngineCell("engine-x", scenario, status, reason, shown, 5, 3, invariant=invariant, faults=tuple(faults))
        document = EngineCheckResult(EngineCheckOptions(engines=("engine-x",)), [cell]).matrix_document()
        validate_document(document)
        assert [entry["violated"] for entry in document["cells"][0]["faults"]] == [0, 3]
        assert document["cells"][0]["finding_status"] is None

    def test_intermediate_snapshots_are_told_once_in_the_engine_note(self) -> None:
        scenario = scenario_named("merge-pressure")
        seen = result_with(COMMITTED, facts={engine_check.FACT_INTERMEDIATE: 2})
        cells = [EngineCell("pyiceberg", scenario, documents.CellStatus.PASS, "ok", seen, 1)] * 2
        document = EngineCheckResult(EngineCheckOptions(engines=("pyiceberg",)), cells).matrix_document()
        note = document["engines"][0]["note"]
        assert note.count("observation:") == 1
        assert "4 snapshot(s)" in note
        assert "First seen in merge-pressure" in note


class NamedEngine:
    def __init__(self, name: str) -> None:
        self.name = name


def bare_world(offset_ms: int, now_ms: int) -> EngineWorld:
    """An engine world with only what ``_for_engine`` reads: no stack is started."""
    world = object.__new__(EngineWorld)
    world._opened = cast(Any, SimpleNamespace(offset_ms=offset_ms))
    world._real = cast(Any, ManualClock(now_ms))
    return world


class TestThresholdsHandedToEngines:
    """Ages go to engines as ages and never through a timestamp and back (review H5)."""

    NOW = 1_800_000_000_000
    DAY = 86_400_000

    def translated(self, engine: str, options: dict[str, Any], offset_ms: int = 0) -> dict[str, Any]:
        world = bare_world(offset_ms, self.NOW)
        request = MaintenanceRequest("db.t", OpKind.EXPIRE, options=options)
        return dict(world._for_engine(cast(Any, NamedEngine(engine)), request).options)

    @pytest.mark.parametrize("engine", ["tidewater", "zamboni", "iceberg-go"])
    def test_an_age_of_zero_arrives_as_zero(self, engine: str) -> None:
        options = self.translated(engine, {"older_than_age_ms": 0, "retain_last": 1})
        assert options["older_than_age_ms"] == 0
        assert "older_than_timestamp_ms" not in options
        assert "older_than_ms" not in options

    def test_an_age_is_shortened_by_the_time_advanced_and_never_negative(self) -> None:
        two_days = {"older_than_age_ms": 2 * self.DAY}
        assert self.translated("zamboni", two_days, offset_ms=self.DAY)["older_than_age_ms"] == self.DAY
        assert self.translated("zamboni", two_days, offset_ms=5 * self.DAY)["older_than_age_ms"] == 0

    def test_the_engine_that_takes_only_a_time_gets_a_time(self) -> None:
        options = self.translated("pyiceberg", {"older_than_age_ms": 2 * self.DAY}, offset_ms=self.DAY)
        assert options == {"older_than_timestamp_ms": self.NOW - self.DAY}

    def test_grace_is_shortened_and_only_tidewater_gets_its_own_limits(self) -> None:
        asked = {"grace_ms": 3 * self.DAY, "max_delete_fraction": 1.0}
        own = self.translated("tidewater", asked, offset_ms=4 * self.DAY)
        assert own == {"grace_ms": 0, "max_delete_fraction": 1.0, "unsafe_short_grace": True}
        assert self.translated("tidewater", asked, offset_ms=self.DAY) == {**asked, "grace_ms": 2 * self.DAY}
        assert self.translated("zamboni", asked, offset_ms=4 * self.DAY) == {"grace_ms": 0}


def test_the_engine_tier_overrides_only_the_declared_extension_points() -> None:
    """A rename inside ``World`` cannot silently cut the engine tier off (docs/adr/0095)."""
    inherited = {name for name in vars(World) if not name.startswith("__")}
    overridden = {name for name in vars(EngineWorld) if name in inherited}
    assert overridden <= World.EXTENSION_POINTS
    assert inherited >= World.EXTENSION_POINTS
    assert {"_append", "_delete", "_upsert", "_arm", "_check"}.isdisjoint(vars(EngineWorld))
