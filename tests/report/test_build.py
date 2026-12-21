from __future__ import annotations

import gzip
import json
from pathlib import Path

import pytest

from tests.report import support
from tidewater.core.deterministic import ManualClock
from tidewater.core.errors import UsageError
from tidewater.report.budget import measure_budget
from tidewater.report.build import build_bundle, timestamp
from tidewater.report.disclosure import withhold
from tidewater.report.documents import load_evidence, read_document, read_raw_header, write_document
from tidewater.report.types import Metric, Summary
from tidewater.report.validate import validate_document


def metrics(summary: Summary) -> dict[str, Metric]:
    return {metric["id"]: metric for metric in summary["metrics"]}


def test_empty_directory_gives_null_metrics_that_name_their_source(tmp_path: Path) -> None:
    result = build_bundle(tmp_path / "evidence", ManualClock(1_796_342_400_000))
    found = metrics(result.summary)
    assert list(found) == ["seeds_explored", "scenarios_run", "engines_tested", "mutants_caught", "compaction_vs_floor"]
    assert all(metric["value"] is None for metric in found.values())
    assert found["mutants_caught"]["of"] is None
    assert found["seeds_explored"]["source"] == "soak.json"
    assert found["compaction_vs_floor"]["source"] == "benchmarks.json"
    assert result.missing == ("matrix.json", "mutants.json", "soak.json", "cost.json", "benchmarks.json")
    assert result.bundle == {"schema_version": "1.0", "kind": "bundle", "summary": result.summary}
    assert json.loads(result.summary_path.read_text()) == result.summary
    assert json.loads(result.bundle_path.read_text()) == result.bundle


def test_full_directory_fills_every_metric_from_its_document(tmp_path: Path) -> None:
    root = support.full_evidence(tmp_path / "evidence")
    result = build_bundle(root, ManualClock(1_796_342_400_000))
    found = metrics(result.summary)
    assert found["seeds_explored"]["value"] == 40
    assert found["scenarios_run"]["value"] == 2
    assert found["engines_tested"]["value"] == 2
    assert (found["mutants_caught"]["value"], found["mutants_caught"]["of"]) == (1, 2)
    assert found["compaction_vs_floor"]["value"] == 1.42
    assert result.missing == ()
    assert result.summary["generated_at"] == "2026-12-04T00:00:00Z"
    bundle = result.bundle
    validate_document(bundle)
    assert [scenario["name"] for scenario in bundle["scenarios"]] == ["first", "second"]
    assert len(bundle["playbacks"]) == 1
    assert bundle["matrix"] == withhold(support.matrix(), ())[0]
    assert bundle["cost"] == support.cost()
    assert bundle["soak"]["seeds"] == 40


def test_output_is_deterministic_except_for_the_clock(tmp_path: Path) -> None:
    root = support.full_evidence(tmp_path / "evidence")
    first = build_bundle(root, ManualClock(5_000))
    first_bytes = (first.summary_path.read_bytes(), first.bundle_path.read_bytes())
    second = build_bundle(root, ManualClock(5_000))
    assert (second.summary_path.read_bytes(), second.bundle_path.read_bytes()) == first_bytes
    third = build_bundle(root, ManualClock(65_000))
    assert third.summary["generated_at"] != first.summary["generated_at"]
    without_time = {key: value for key, value in third.summary.items() if key != "generated_at"}
    assert without_time == {key: value for key, value in first.summary.items() if key != "generated_at"}


def test_headline_ratio_is_null_when_the_result_is_absent(tmp_path: Path) -> None:
    root = tmp_path / "evidence"
    document = support.benchmarks()
    document["results"] = [result for result in document["results"] if result["id"] != "rewrite.no_deletes"]
    support.write(root / "benchmarks.json", document)
    found = metrics(build_bundle(root, ManualClock()).summary)
    assert found["compaction_vs_floor"]["value"] is None


def test_an_invalid_input_is_an_error_that_names_the_file(tmp_path: Path) -> None:
    root = tmp_path / "evidence"
    broken = support.soak()
    del broken["seeds"]
    support.write(root / "soak.json", broken)
    with pytest.raises(UsageError, match=r"soak\.json.*seeds"):
        build_bundle(root, ManualClock())
    assert not (root / "bundle.json").exists()


@pytest.mark.parametrize(
    ("content", "message"),
    [("{not json", "cannot read as JSON"), ("[1, 2]", "not a JSON object"), ('{"kind": "soak"}', "expected kind")],
)
def test_unreadable_documents_are_refused(tmp_path: Path, content: str, message: str) -> None:
    root = tmp_path / "evidence"
    root.mkdir()
    (root / "matrix.json").write_text(content)
    with pytest.raises(UsageError, match=message):
        load_evidence(root)


def test_raw_headers_are_read_and_bad_raw_files_refused(tmp_path: Path) -> None:
    root = support.full_evidence(tmp_path / "evidence")
    assert load_evidence(root).raw_headers[0]["suite"] == "rewrite"
    bad = root / "raw" / "bad.jsonl.gz"
    bad.write_bytes(b"not gzip")
    with pytest.raises(UsageError, match="cannot read the raw header"):
        read_raw_header(bad)
    support.write_raw(bad, {})
    bad.write_bytes(bad.read_bytes()[:0])
    with pytest.raises(UsageError, match="cannot read the raw header"):
        read_raw_header(bad)


def test_raw_header_must_be_an_object(tmp_path: Path) -> None:
    path = tmp_path / "list.jsonl.gz"
    with gzip.open(path, "wt") as stream:
        stream.write("[1]\n")
    with pytest.raises(UsageError, match="not a JSON object"):
        read_raw_header(path)


def test_a_written_document_has_sorted_keys_and_keeps_non_ascii_text(tmp_path: Path) -> None:
    document = support.soak()
    document["workloads"] = ["caf\u00e9"]
    reordered = dict(reversed(list(document.items())))
    path = write_document(tmp_path / "deep" / "soak.json", reordered)
    text = path.read_text(encoding="utf-8")
    assert text == json.dumps(document, sort_keys=True, indent=1, ensure_ascii=False) + "\n"
    assert "caf\u00e9" in text
    assert "\\u00e9" not in text
    assert read_document(path, "soak") == document
    compact = write_document(tmp_path / "compact.json", reordered, compact=True).read_text(encoding="utf-8")
    assert compact == json.dumps(document, sort_keys=True, separators=(",", ":"), ensure_ascii=False) + "\n"


def test_an_invalid_document_is_refused_and_nothing_is_written(tmp_path: Path) -> None:
    broken = support.soak()
    del broken["steps"]
    with pytest.raises(UsageError, match="invalid soak document"):
        write_document(tmp_path / "soak.json", broken)
    assert not (tmp_path / "soak.json").exists()


def test_timestamp_is_utc_to_the_second() -> None:
    assert timestamp(0) == "1970-01-01T00:00:00Z"
    assert timestamp(1_796_342_400_999) == "2026-12-04T00:00:00Z"


def test_budget_reports_totals_and_files_over_the_limit(tmp_path: Path) -> None:
    assert measure_budget(tmp_path / "absent").ok
    assert measure_budget(tmp_path / "absent").total_bytes == 0
    root = tmp_path / "evidence"
    (root / "raw").mkdir(parents=True)
    (root / "small.json").write_bytes(b"x" * 10)
    (root / "raw" / "big.jsonl.gz").write_bytes(b"x" * 100)
    report = measure_budget(root, total_budget_bytes=1000, file_budget_bytes=50)
    assert report.total_bytes == 110
    assert report.files == (("raw/big.jsonl.gz", 100), ("small.json", 10))
    assert report.over_file_budget == ("raw/big.jsonl.gz",)
    assert not report.ok
    assert report.problems() == ["raw/big.jsonl.gz is 100 bytes; the limit per file is 50"]
    tight = measure_budget(root, total_budget_bytes=100, file_budget_bytes=500)
    assert not tight.ok
    assert tight.problems() == ["evidence holds 110 bytes; the budget is 100"]
    assert measure_budget(root).ok
    assert measure_budget(root).problems() == []
