from __future__ import annotations

from pathlib import Path

import pytest

from tests.report import support
from tidewater.core.deterministic import ManualClock
from tidewater.core.errors import UsageError
from tidewater.report import documents, tables
from tidewater.report.build import build_bundle
from tidewater.report.documents import Evidence, load_evidence


@pytest.fixture
def evidence(tmp_path: Path) -> Evidence:
    root = support.full_evidence(tmp_path / "evidence")
    build_bundle(root, ManualClock())
    return load_evidence(root)


@pytest.fixture
def empty(tmp_path: Path) -> Evidence:
    return load_evidence(tmp_path / "nothing")


def test_number_formats_by_magnitude() -> None:
    assert tables.number(None) == "n/a"
    assert tables.number(1234567) == "1,234,567"
    assert tables.number(3.0) == "3"
    assert tables.number(1234.56) == "1,235"
    assert tables.number(12.345) == "12.3"
    assert tables.number(1.2345) == "1.23"
    assert tables.number(0.012345) == "0.0123"


def test_markdown_table_escapes_bars_and_newlines() -> None:
    text = tables.markdown_table(["A", "B"], [["x|y", "two\nlines"]])
    assert text.splitlines() == ["| A | B |", "|---|---|", "| x\\|y | two lines |"]


def test_every_region_says_not_generated_without_evidence(empty: Evidence) -> None:
    for name in tables.RENDERERS:
        text = tables.render_region(name, empty)
        assert text.startswith("Not generated: `evidence/"), name


def test_matrix_shows_each_tier_and_the_invariant_of_a_public_finding(
    evidence: Evidence, monkeypatch: pytest.MonkeyPatch
) -> None:
    pending = tables.render_matrix(evidence).splitlines()
    assert pending[3] == "| Late delete | not_run | finding, report pending (engine) |"
    monkeypatch.setattr(documents, "public_findings", lambda: frozenset({("engine-x", "9.9", "late-delete")}))
    support.write(evidence.root / "matrix.json", support.matrix())
    evidence = load_evidence(evidence.root)
    lines = tables.render_matrix(evidence).splitlines()
    assert lines[0] == "| Scenario | tidewater | engine-x |"
    assert lines[2] == "| Fragment and heal | pass (model), pass (engine) | not_run |"
    assert lines[3] == "| Late delete | not_run | finding I5 (engine) |"


def test_mutants_table_lists_detection_counts(evidence: Evidence) -> None:
    text = tables.render_mutants(evidence)
    assert "| B01 | mistake of B01 \\| with a bar | I1, I3 | ran | 3 of 3 | 0 | 12.5 |  |" in text
    assert "| B03 | mistake of B03 \\| with a bar | I1, I3 | not_applicable | 0 of 3 | 0 | n/a |  |" in text


def test_the_cells_that_are_not_a_pass_are_listed(evidence: Evidence, tmp_path: Path) -> None:
    text = tables.render_matrix_exceptions(evidence)
    assert text.splitlines()[2:] == [
        "| late-delete | engine-x | engine | finding | report pending |",
        "",
        "Cells that pass: tidewater 2 of 2, engine-x 0 of 1.",
    ]
    document = support.matrix()
    del document["cells"][2]
    support.write(tmp_path / "clean" / "matrix.json", document)
    clean = load_evidence(tmp_path / "clean")
    assert tables.render_matrix_exceptions(clean) == "Cells that pass: tidewater 2 of 2, engine-x 0 of 0."


def test_soak_and_mutant_counts_are_sentences_from_the_evidence(evidence: Evidence, tmp_path: Path) -> None:
    assert tables.render_soak(evidence) == (
        "The published soak (`evidence/soak.json`): 5,000 steps on 40 seeds in 12.5 s, 400 steps per second, "
        "0 violations."
    )
    counts = (
        "3 are defined and 2 ran (not B03). Of these, 1 were detected in at least one search by an invariant they "
        "were expected to violate, and 1 in none. The lowest rate above zero is 3 of 3."
    )
    assert tables.render_mutant_counts(evidence) == counts
    assert tables.render_control_work(evidence) == "The mutant run counted no control work."
    document = support.mutants()
    work = [{"op": "compact", "runs": 9, "with_work": 7}, {"op": "dangling", "runs": 4, "with_work": 1}]
    document["control"] = {"searches": 3, "violations": 0, "work": work}
    support.write(tmp_path / "control" / "mutants.json", document)
    control = load_evidence(tmp_path / "control")
    assert tables.render_mutant_counts(control) == (
        f"{counts} The unmodified engine violated an invariant in 0 of 3 control searches."
    )
    lines = tables.render_control_work(control).splitlines()
    assert lines[0] == "Measured in the 3 control searches of the published run (200 steps each):"
    assert lines[4:6] == ["| compact | 9 | 7 |", "| dangling | 4 | 1 |"]
    assert lines[-1] == "The operation that had work least often is `dangling`: 1 runs in 3 searches."


def test_summary_table_shows_counts_out_of_totals(evidence: Evidence, tmp_path: Path) -> None:
    text = tables.render_summary(evidence)
    assert "| Injected mistakes caught | 1 of 2 | mutants | `evidence/mutants.json` |" in text
    assert "| Rewrite time over the measured floor | 1.42 | x floor | `evidence/benchmarks.json` |" in text
    root = tmp_path / "partial"
    build_bundle(root, ManualClock())
    assert "| Seeds explored | not generated | seeds | `evidence/soak.json` |" in tables.render_summary(
        load_evidence(root)
    )


def test_benchmark_table_states_misses_and_absent_targets(evidence: Evidence) -> None:
    lines = tables.render_benchmarks(evidence).splitlines()
    assert lines[2] == (
        "| `rewrite.no_deletes` | Rewrite time per group, no deletes | s | 1.42 (1.30 to 1.60) "
        "| 1 (0.9 to 1.20) | 1.42x | at most 1.30 | no |"
    )
    assert lines[3].endswith("| 1.20x | at most 1.50 | yes |")
    assert lines[5].endswith("| n/a | n/a | none | no target |")


def test_missed_targets_are_listed_plainly(evidence: Evidence, tmp_path: Path) -> None:
    lines = tables.render_missed_targets(evidence).splitlines()
    assert lines == [
        "- `rewrite.no_deletes` (Rewrite time per group, no deletes): measured 1.42x the floor; "
        "the target is at most 1.30. Missed.",
        "- `memory.rewrite` (Rewrite peak memory over baseline): measured 3.50 x target file size; "
        "the target is at most 3. Missed.",
    ]
    document = support.benchmarks()
    document["results"] = document["results"][1:2]
    root = tmp_path / "met"
    support.write(root / "benchmarks.json", document)
    met = load_evidence(root)
    assert tables.render_missed_targets(met) == "No target was missed in this run."
    assert tables.render_stages(met) == "No result carries a stage breakdown."


def test_stage_table_orders_known_stages_first(evidence: Evidence) -> None:
    lines = tables.render_stages(evidence).splitlines()
    assert lines[0] == "| Id | plan (s) | read (s) | upload (s) | extra (s) |"
    assert lines[2] == "| `rewrite.no_deletes` | 0.01 | 0.2 | 0.05 | 0.5 |"


def test_machine_and_runs_tables(evidence: Evidence) -> None:
    machine = tables.render_machine(evidence)
    assert "| CPU | Test CPU |" in machine
    assert "| Runs per benchmark | 5 |" in machine
    runs = tables.render_runs(evidence)
    assert "| rewrite | 5 | 1.50, 2.25, 3 | 61.5 | 10 | no | 2026-12-04T10:00:00Z |" in runs
    assert runs.splitlines()[-1] == "| all suites |  |  | 61.5 |  |  |  |"


def test_engine_table_reports_each_status_with_the_engines_message(evidence: Evidence, tmp_path: Path) -> None:
    lines = tables.render_engines(evidence).splitlines()
    assert lines[2].startswith("| none | ran | n/a | 300 to 300 | n/a |")
    assert lines[3] == (
        "| tidewater | ran | 2.50 (2 to 3) | 300 to 4 | 4 to 0 | 2 | 12 | 310 | 0.000166 | 1,234,567 "
        "| 80 (70 to 90) | 20 (18 to 25) |  |"
    )
    assert lines[4].endswith("| Spark is not installed |")
    document = support.benchmarks()
    document["engines"] = []
    root = tmp_path / "no-engines"
    support.write(root / "benchmarks.json", document)
    assert tables.render_engines(load_evidence(root)) == "The engine comparison was not part of this run."


def test_cost_tables(evidence: Evidence, tmp_path: Path) -> None:
    lines = tables.render_cost_operations(evidence).splitlines()
    assert lines[2] == (
        "| `model.compact` | Compaction | model | 4 / 5 / 3 | 20 / 30 / 12 | 0 / 0 | 1,000 / 1,100 | 2.33x | 2.50 |"
    )
    assert lines[3] == "| `model.expire` | Expiry | n/a | 0 / 0 / n/a | 4 / 4 / n/a | 3 / 3 | 0 / 0 | n/a | n/a |"
    coefficients = tables.render_cost_coefficients(evidence)
    assert "| Time to open one data file (ms) | 0.75 |" in coefficients
    assert "| Median absolute prediction error, bytes written (percent) | n/a |" in coefficients
    assert coefficients.endswith("Note recorded with the fit: fit on this machine")
    assert "| Cloudflare R2 Standard | 4.50 | 0.36 | 0.015 | 2026-12-04 | no |" in tables.render_price_tables(evidence)
    document = support.cost()
    document["operations"] = []
    del document["coefficients"]["note"]
    root = tmp_path / "bare"
    support.write(root / "cost.json", document)
    bare = load_evidence(root)
    assert tables.render_cost_operations(bare) == "No operation was measured in this run."
    assert "Note recorded" not in tables.render_cost_coefficients(bare)


def test_charged_over_minimum_handles_a_zero_minimum() -> None:
    operation = {"measured": support.requests(1, 1), "minimum": support.requests(0, 0)}
    assert tables.charged_over_minimum(operation) is None


def test_regions_are_replaced_and_everything_else_is_kept(evidence: Evidence, tmp_path: Path) -> None:
    path = tmp_path / "doc.md"
    path.write_text(
        "# Title\n\nIntro.\n\n<!-- generated:benchmark-missed-targets -->\nstale\n"
        "<!-- /generated:benchmark-missed-targets -->\n\nMiddle.\n\n"
        "<!-- generated:price-tables -->\n<!-- /generated:price-tables -->\nEnd.\n"
    )
    assert tables.refresh_markdown(path, evidence)
    text = path.read_text()
    assert text.startswith("# Title\n\nIntro.\n\n<!-- generated:benchmark-missed-targets -->\n- `rewrite.no_deletes`")
    assert "stale" not in text
    assert "\n\nMiddle.\n\n<!-- generated:price-tables -->\n| Price table |" in text
    assert text.endswith("<!-- /generated:price-tables -->\nEnd.\n")
    assert not tables.refresh_markdown(path, evidence)
    assert tables.refresh_docs(evidence.root, [path]) == []
    assert tables.region_names(text) == ["benchmark-missed-targets", "price-tables"]


def test_refresh_docs_returns_the_files_it_changed(evidence: Evidence, tmp_path: Path) -> None:
    changed = tmp_path / "a.md"
    changed.write_text("<!-- generated:summary -->\n<!-- /generated:summary -->\n")
    plain = tmp_path / "b.md"
    plain.write_text("no regions\n")
    assert tables.refresh_docs(evidence.root, [changed, plain]) == [changed]


def test_unknown_and_unclosed_regions_are_errors(evidence: Evidence) -> None:
    with pytest.raises(UsageError, match="unknown generated region 'nope'"):
        tables.replace_regions(
            "<!-- generated:nope -->\n<!-- /generated:nope -->", lambda name: tables.render_region(name, evidence)
        )
    with pytest.raises(UsageError, match="without a closing marker: summary"):
        tables.replace_regions("<!-- generated:summary -->\ntext", lambda _name: "x")
    with pytest.raises(UsageError, match="without a closing marker"):
        tables.replace_regions(
            "<!-- generated:summary -->\n<!-- /generated:summary -->\n<!-- generated:summary -->", lambda _name: "x"
        )


def test_every_region_of_the_documents_has_something_that_fills_it() -> None:
    """One unknown name ends ``make report`` after all the runs before it."""
    root = Path(__file__).resolve().parents[2]
    names = {
        name
        for path in [root / "README.md", *root.glob("docs/**/*.md")]
        for name in tables.region_names(path.read_text("utf-8"))
    }
    assert names - set(tables.RENDERERS) == set(tables.OTHER_TOOLS)
