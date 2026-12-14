"""The seven scenarios pass on the correct engine and fail as expected on wrong ones."""

from __future__ import annotations

import pytest

from tests.harness.conftest import Runner
from tests.harness.engines import flawed, second_engine
from tidewater.core.errors import UsageError
from tidewater.harness import documents
from tidewater.harness.run import invariants_of
from tidewater.harness.scenarios import SCENARIOS, scenario_named
from tidewater.harness.world import WorldConfig

SCALE = 2
NAMES = [scenario.name for scenario in SCENARIOS]

# (scenario, flaw, the invariant reported first, other invariants that must also fire)
EXPECTED_FAILURES = [
    ("race-the-merge", "skip_validation", "I5", ("I1",)),
    ("race-the-merge", "fresh_sequence", "I5", ("I1",)),
    ("race-the-merge", "report_success_always", "I8", ()),
    ("crash-mid-rewrite", "ignore_grace", "I4", ()),
    ("crash-mid-rewrite", "leave_half_the_orphans", "I9", ()),
    ("ambiguous-commit", "delete_after_ambiguous", "I3", ("I1",)),
    ("branch-and-tag", "reachable_from_main_only", "I3", ("I2",)),
    ("fragment-and-heal", "drop_last_row", "I1", ()),
    ("fragment-and-heal", "misfile_output", "I7", ()),
    ("fragment-and-heal", "report_phantom", "I8", ()),
    ("crash-mid-rewrite", "claim_deletes", "I8", ("I9",)),
    ("merge-pressure", "drop_applicable_deletes", "I5", ("I1",)),
    ("two-maintainers", "deny_commit", "I8", ()),
]


def test_there_are_seven_named_scenarios() -> None:
    assert NAMES == [
        "fragment-and-heal",
        "merge-pressure",
        "race-the-merge",
        "crash-mid-rewrite",
        "ambiguous-commit",
        "two-maintainers",
        "branch-and-tag",
    ]
    assert all(scenario.description and scenario.title for scenario in SCENARIOS)
    with pytest.raises(UsageError):
        scenario_named("no-such-scenario")


@pytest.mark.parametrize("name", NAMES)
def test_correct_engine_passes(run: Runner, name: str) -> None:
    scenario = scenario_named(name)
    result = run(scenario.script(SCALE), config=WorldConfig(seed=1, record_frames=True))
    assert result.violations == ()
    assert result.passed
    maintainer_steps = [step for step in result.steps if step["lane"] == "maintainer"]
    assert maintainer_steps
    playback = documents.playback_document(result, scenario.name)
    assert playback["violation"] is None
    assert len(playback["steps"]) == len(result.ops)
    document = documents.scenario_document(
        result,
        name=scenario.name,
        title=scenario.title,
        description=scenario.description,
        focus_partition=scenario.focus_partition,
    )
    assert document["frames"]


def test_race_the_merge_is_refused_by_validation(run: Runner) -> None:
    result = run(scenario_named("race-the-merge").script(SCALE))
    outcomes = [step["outcome"] for step in result.steps if step["lane"] == "maintainer"]
    assert "validation" in outcomes
    assert result.passed


def test_crash_and_ambiguity_show_in_the_timeline(run: Runner) -> None:
    crash = run(scenario_named("crash-mid-rewrite").script(SCALE))
    assert "crashed" in [step["outcome"] for step in crash.steps]
    deleted = [step for step in crash.steps if step["op"] == "orphans" and step.get("deleted_objects")]
    assert len(deleted) == 1
    ambiguous = run(scenario_named("ambiguous-commit").script(SCALE))
    outcomes = [step["outcome"] for step in ambiguous.steps if step["lane"] == "maintainer"]
    assert "committed" in outcomes
    assert "failed" in outcomes


@pytest.mark.parametrize(("name", "flaw", "first", "also"), EXPECTED_FAILURES)
def test_wrong_engine_fails_as_expected(
    run: Runner, name: str, flaw: str, first: str | None, also: tuple[str, ...]
) -> None:
    result = run(scenario_named(name).script(SCALE), engines=(flawed(**{flaw: True}), second_engine))
    fired = invariants_of(result.violations)
    assert not result.passed
    assert result.violation is not None
    if first is not None:
        assert result.violation.invariant == first
    assert set(also) <= set(fired)
    playback = documents.playback_document(result, name)
    assert playback["violation"]["invariant"] == result.violation.invariant
    assert playback["steps"][-1]["violation"] is True
    assert playback["engine"].startswith("flawed-")
