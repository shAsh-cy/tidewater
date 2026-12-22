"""What the evidence writer leaves out while the report of a violation is pending."""

from __future__ import annotations

import json
import re
from pathlib import Path
from typing import Any

import pytest

from tests.report import support
from tidewater.cli.main import main
from tidewater.core.deterministic import ManualClock
from tidewater.core.errors import UsageError
from tidewater.report import documents
from tidewater.report.build import build_bundle
from tidewater.report.disclosure import public_findings, withhold
from tidewater.report.documents import read_document, write_document
from tidewater.report.restore import restore
from tidewater.report.tables import refresh_docs

ENGINE = "engine-x"
SCENARIO = "late-delete"
KNOWN = (ENGINE, "9.9", SCENARIO)
FAULT = "invented-fault-711"
FILE = "s3://bucket/data/00000-0-invented.parquet"
STEP = "invented step text: the lane went home early"
DETAILS = (FAULT, "invented.parquet", "invented step text", "invented summary", "I7", "invented subject")


def cell(status: str = "finding", **changes: Any) -> dict[str, Any]:
    return {
        "engine": ENGINE,
        "scenario": SCENARIO,
        "tier": "engine",
        "status": status,
        "reason": f"invented summary; {FAULT}: 2 of 9",
        "invariant": "I7",
        "finding_status": "pending report",
        "seeds": 9,
        "playback": f"{ENGINE}-{SCENARIO}",
        "subject": "invented subject",
        "faults": [{"fault": FAULT, "meaning": "failure", "fired": True, "violated": 2, "invariant": "I7"}],
        **changes,
    }


def matrix(*cells: dict[str, Any]) -> dict[str, Any]:
    document = support.matrix()
    document["engines"].append({"name": ENGINE, "version": "9.9"})
    document["cells"] = list(cells)
    return document


def playback(**changes: Any) -> dict[str, Any]:
    step = {"index": 0, "lane": "maintainer", "op": "expire", "by": ENGINE, "outcome": "committed", "reason": STEP}
    violation = {"invariant": "I7", "step": 0, "summary": "invented summary", "rows": [], "paths": [FILE]}
    return {
        **support.playback(SCENARIO),
        "engine": ENGINE,
        "engine_version": "9.9",
        "steps": [step],
        "violation": violation,
        **changes,
    }


@pytest.mark.parametrize("status", ["finding", "observed"])
def test_a_pending_violation_leaks_nothing_into_evidence_the_bundle_or_docs(tmp_path: Path, status: str) -> None:
    root, records, doc = tmp_path / "evidence", tmp_path / "disclosures", tmp_path / "README.md"
    shown = root / "playbacks" / f"{ENGINE}-{SCENARIO}.json"
    support.write(shown, playback())  # as an earlier version published it
    # The caller claims the finding is public. The claim does not count.
    write_document(root / "matrix.json", matrix(cell(status, disclosure="public")), disclosures=records)
    build_bundle(root, ManualClock())
    assert "playbacks" not in read_document(root / "bundle.json", "bundle")
    assert write_document(shown, playback(disclosure="public"), disclosures=records) == shown
    assert not shown.exists()
    doc.write_text("<!-- generated:matrix -->\n<!-- /generated:matrix -->\n", encoding="utf-8")
    refresh_docs(root, [doc])
    assert f"{status}, report pending (engine)" in doc.read_text(encoding="utf-8")
    published = [doc, *(path for path in root.rglob("*") if path.is_file())]
    assert {path.name for path in published} == {"README.md", "matrix.json", "summary.json", "bundle.json"}
    for path in published:
        text = path.read_text(encoding="utf-8")
        assert [detail for detail in DETAILS if detail in text] == [], path
    kept = "".join(path.read_text(encoding="utf-8") for path in records.rglob("*.json"))
    assert [detail for detail in DETAILS if detail not in kept] == []


def test_a_rebuild_over_evidence_of_an_earlier_version_leaves_no_detail(tmp_path: Path) -> None:
    root, doc = tmp_path / "evidence", tmp_path / "README.md"
    support.write(root / "matrix.json", matrix(cell()))
    support.write(root / "playbacks" / f"{ENGINE}-{SCENARIO}.json", playback())
    doc.write_text("<!-- generated:matrix -->\n<!-- /generated:matrix -->\n", encoding="utf-8")
    build_bundle(root, ManualClock())
    refresh_docs(root, [doc])
    told = {
        path.name: [detail for detail in DETAILS if detail in path.read_text(encoding="utf-8")]
        for path in (doc, *root.rglob("*.json"))
    }
    assert {name: details for name, details in told.items() if details} == {}


def test_a_pending_cell_keeps_five_facts_and_is_stable(tmp_path: Path) -> None:
    path = write_document(tmp_path / "matrix.json", matrix(cell()), disclosures=tmp_path / "first")
    written = path.read_bytes()
    (only,) = json.loads(written)["cells"]
    assert only == {
        "engine": ENGINE,
        "scenario": SCENARIO,
        "tier": "engine",
        "status": "finding",
        "reason": "report pending",
        "disclosure": "pending",
    }
    again = write_document(path, json.loads(written), disclosures=tmp_path / "disclosures")
    assert again.read_bytes() == written
    assert not (tmp_path / "disclosures").exists()


def test_details_under_a_pending_label_are_withheld_too() -> None:
    published, withheld = withhold(matrix(cell(disclosure="pending")), ())
    assert published is not None
    assert "faults" not in published["cells"][0]
    assert len(withheld) == 1


def test_only_the_named_engine_version_and_scenario_is_public() -> None:
    published, withheld = withhold(matrix(cell()), {KNOWN})
    assert published is not None
    assert published["cells"] == [cell(disclosure="public", finding_status="reported")]
    assert withheld == ()
    run, _records = withhold(playback(), {KNOWN})
    assert run == playback(disclosure="public")
    for other in ((ENGINE, "10.0", SCENARIO), (ENGINE, "9.9", "fragment-and-heal")):
        assert withhold(playback(), {other})[0] is None


@pytest.mark.parametrize("engine", ["Tidewater", "ENGINE-X", "engine-unknown"])
def test_an_engine_that_is_not_named_exactly_is_pending(engine: str) -> None:
    published, withheld = withhold(matrix({**cell(), "engine": engine}), {KNOWN})
    assert published is not None
    assert published["cells"][0]["disclosure"] == "pending"
    assert "faults" not in published["cells"][0]
    assert len(withheld) == 1


def test_nothing_is_published_when_the_full_record_cannot_be_kept(tmp_path: Path) -> None:
    blocked = tmp_path / "disclosures"
    blocked.write_text("a file where the directory should be", encoding="utf-8")
    for name, document in (("matrix.json", matrix(cell())), ("run.json", playback())):
        with pytest.raises(OSError, match="disclosures"):
            write_document(tmp_path / "evidence" / name, document, disclosures=blocked)
    assert not (tmp_path / "evidence").exists()


def test_a_violation_is_withheld_whatever_the_status_of_its_cell_says() -> None:
    told_by_a_fault = cell("not_exercised", invariant=None)
    told_by_the_invariant = cell("pass", faults=[])
    published, withheld = withhold(matrix(told_by_a_fault, told_by_the_invariant), ())
    assert published is not None
    assert [(one["status"], one["reason"]) for one in published["cells"]] == [
        ("not_exercised", "report pending"),
        ("pass", "report pending"),
    ]
    assert len(withheld) == 2
    assert withhold(published, ()) == (published, ())


def test_a_rebuild_writes_a_playback_with_a_run_number_again(tmp_path: Path) -> None:
    steps = [{**playback()["steps"][0], "reason": "read s3://tw-cell0900/wh/a.parquet"}]
    path = tmp_path / "playbacks" / "a.json"
    path.parent.mkdir()
    path.write_text(json.dumps(playback(steps=steps, violation=None)), encoding="utf-8")
    documents.load_evidence(tmp_path)
    assert "cell0900" in path.read_text(encoding="utf-8")
    documents.load_evidence(tmp_path, tmp_path / "disclosures")
    assert "s3://tw-cell/wh/a.parquet" in path.read_text(encoding="utf-8")


def test_a_document_with_something_to_withhold_needs_a_place_for_its_record(tmp_path: Path) -> None:
    for name, document in (("matrix.json", matrix(cell())), ("run.json", playback())):
        with pytest.raises(UsageError, match="report is pending") as raised:
            write_document(tmp_path / name, document)
        assert [detail for detail in DETAILS if detail in str(raised.value)] == []
    assert list(tmp_path.iterdir()) == []


def saved(tmp_path: Path) -> tuple[Path, list[str]]:
    """Evidence written while the finding was pending, and its records, as docs/PUBLISHING.md has them moved."""
    root, moved = tmp_path / "evidence", tmp_path / "moved"
    support.write(root / "matrix.json", matrix(cell()))
    support.write(root / "playbacks" / f"{ENGINE}-{SCENARIO}.json", playback())
    build_bundle(root, ManualClock())
    (tmp_path / "local" / "disclosures" / f"{ENGINE}-{SCENARIO}").rename(moved)
    return root, [str(path) for path in sorted(moved.iterdir())]


def test_the_saved_records_are_published_once_the_finding_is_public(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    root, records = saved(tmp_path)
    command = ["report", "-o", str(root), "--no-docs", "--restore", *records]
    before = (root / "matrix.json").read_bytes()
    assert main(command) == 2
    assert "report is pending" in capsys.readouterr().err
    assert (root / "matrix.json").read_bytes() == before
    monkeypatch.setattr(documents, "public_findings", lambda: frozenset({KNOWN}))
    assert main(command) == 0
    public = cell(disclosure="public", finding_status="reported")
    assert read_document(root / "matrix.json", "matrix")["cells"] == [public]
    bundle = read_document(root / "bundle.json", "bundle")
    assert bundle["matrix"]["cells"] == [public]
    assert bundle["playbacks"] == [playback(disclosure="public")]


@pytest.mark.parametrize(
    ("change", "message"),
    [({"engine_version": "10.0"}, "recorded with engine-x 10.0"), ({"cells": [cell(tier="model")]}, "has no cell")],
)
def test_a_record_of_another_version_or_cell_is_not_restored(
    tmp_path: Path, change: dict[str, Any], message: str
) -> None:
    root, records = saved(tmp_path)
    record = Path(records[0])
    record.write_text(json.dumps({**json.loads(record.read_text(encoding="utf-8")), **change}), encoding="utf-8")
    with pytest.raises(UsageError, match=message):
        restore(root, [record])


def test_a_record_replaces_no_result_of_a_newer_run(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    root, records = saved(tmp_path)
    monkeypatch.setattr(documents, "public_findings", lambda: frozenset({KNOWN}))
    newer = matrix(cell("pass", invariant=None, faults=[], reason="no invariant violated"))
    support.write(root / "matrix.json", newer)
    with pytest.raises(UsageError):
        restore(root, [Path(records[0])])
    assert read_document(root / "matrix.json", "matrix") == newer


def test_a_playback_of_another_version_than_the_matrix_is_not_restored(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    root, records = saved(tmp_path)
    monkeypatch.setattr(documents, "public_findings", lambda: frozenset({(ENGINE, "10.0", SCENARIO)}))
    record = Path(records[1])
    record.write_text(json.dumps(playback(engine_version="10.0")), encoding="utf-8")
    with pytest.raises(UsageError):
        restore(root, [record])
    assert not (root / "playbacks" / f"{ENGINE}-{SCENARIO}.json").exists()


def test_a_damaged_record_is_a_usage_error_and_nothing_is_restored(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    root, records = saved(tmp_path)
    monkeypatch.setattr(documents, "public_findings", lambda: frozenset({KNOWN}))
    before = (root / "matrix.json").read_bytes()
    Path(records[1]).write_text('{"kind": "playb', encoding="utf-8")
    with pytest.raises(UsageError):
        restore(root, [Path(record) for record in records])
    assert (root / "matrix.json").read_bytes() == before


def test_a_record_of_another_run_is_refused_with_the_newer_one_named(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(documents, "public_findings", lambda: frozenset({KNOWN}))
    old, new = "2026-12-01T00:00:00Z", "2026-12-02T00:00:00Z"
    pending = withhold(matrix(cell()), ())[0]
    assert pending is not None
    record = tmp_path / "cell.json"
    for of_matrix, of_record, message in (
        (new, old, f"the matrix is of a newer run: the record is of {old}, the matrix of {new}"),
        (old, new, "the record is of a newer run"),
        (new, None, "nothing shows that they are of one run"),
    ):
        support.write(tmp_path / "evidence" / "matrix.json", {**pending, "generated_at": of_matrix})
        saved_cell = {"generated_at": of_record, "engine_version": "9.9", "cells": [cell()]}
        record.write_text(json.dumps(saved_cell), encoding="utf-8")
        with pytest.raises(UsageError, match=message) as raised:
            restore(tmp_path / "evidence", [record])
        assert "make engines" in str(raised.value)


def test_a_kept_record_says_which_run_it_is_of() -> None:
    _published, (record,) = withhold({**matrix(cell()), "generated_at": "2026-12-01T00:00:00Z"}, ())
    assert (record.record["generated_at"], record.record["engine_version"]) == ("2026-12-01T00:00:00Z", "9.9")


def test_records_that_do_not_fit_together_are_refused_before_anything_is_written(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    root, (cell_name, run_name) = saved(tmp_path)
    monkeypatch.setattr(documents, "public_findings", lambda: frozenset({KNOWN}))
    of_cell, of_run = Path(cell_name), Path(run_name)
    before = {path: path.read_bytes() for path in root.rglob("*.json")}
    kept = json.loads(of_cell.read_text(encoding="utf-8"))

    def changed(name: str, document: object) -> Path:
        path = tmp_path / name
        path.write_text(json.dumps(document), encoding="utf-8")
        return path

    other = playback()
    other["violation"]["invariant"] = "I2"
    unversioned = {key: value for key, value in kept.items() if key != "engine_version"}
    for records, message in (
        ([of_cell, changed("again.json", kept)], "a second record of engine-x / late-delete / engine; name one"),
        ([of_cell, of_run, changed("run.json", playback())], "a second playback"),
        ([changed("unversioned.json", unversioned)], "does not say its engine_version"),
        ([of_run], "name the cell record of the same run"),
        ([of_cell, changed("other.json", other)], "name the cell record of the same run"),
        ([of_cell, changed("list.json", [1])], "not a JSON object"),
        ([of_cell, changed("cells.json", {"cells": [{"engine": ENGINE}]})], "not a saved record"),
        ([of_cell, tmp_path / "absent.json"], "not a saved record"),
        ([changed("invalid.json", {**kept, "cells": [{**kept["cells"][0], "seeds": "nine"}]})], "seeds"),
    ):
        with pytest.raises(UsageError, match=message):
            restore(root, records)
        assert {path: path.read_bytes() for path in root.rglob("*.json")} == before
    assert len(restore(root, [of_run, of_cell])) == 2
    with pytest.raises(UsageError, match="already has the result finding"):
        restore(root, [of_cell])
    with pytest.raises(UsageError, match="is already there"):
        restore(root, [of_run])


def test_a_rebuild_that_cannot_keep_the_records_changes_nothing(tmp_path: Path) -> None:
    root = tmp_path / "evidence"
    support.write(root / "matrix.json", matrix(cell()))
    support.write(root / "playbacks" / f"{ENGINE}-{SCENARIO}.json", playback())
    before = {path: path.read_bytes() for path in root.rglob("*.json")}
    (tmp_path / "local").write_text("a file where the directory should be", encoding="utf-8")
    with pytest.raises(OSError, match="local"):
        build_bundle(root, ManualClock())
    assert {path: path.read_bytes() for path in root.rglob("*.json")} == before


def test_the_reference_engine_and_clean_runs_are_published_whole() -> None:
    own = {**cell(), "engine": "tidewater"}
    passed = cell("pass", invariant=None, faults=[])
    published, _records = withhold(matrix(own, passed), ())
    assert published is not None
    assert published["cells"] == [{**own, "disclosure": "public"}, passed]
    clean = playback(violation=None)
    assert withhold(clean, ()) == (clean, ())
    assert withhold(support.soak(), ()) == (support.soak(), ())


def test_a_published_run_does_not_tell_how_many_runs_came_before_it() -> None:
    step = {"index": 0, "lane": "maintainer", "op": "compact", "by": ENGINE, "outcome": "ok"}
    steps = [
        {**step, "reason": "read s3://tw-cell0900/wh/a.parquet", "sim_time_ms": 1_797_000_000_000},
        {**step, "index": 1, "reason": "in out/cell0900", "sim_time_ms": 1_797_000_000_250},
    ]
    run = playback(steps=steps, violation=None)
    for published in (withhold(run, ())[0], withhold({"kind": "bundle", "playbacks": [run]}, ())[0]["playbacks"][0]):  # type: ignore[index]
        assert published is not None
        assert [step["reason"] for step in published["steps"]] == ["read s3://tw-cell/wh/a.parquet", "in out/cell"]
        assert [step["sim_time_ms"] for step in published["steps"]] == [0, 250]
        assert withhold(published, ())[0] == published
    told = {**cell("pass", invariant=None, faults=[]), "reason": "kept in cell0901"}
    assert withhold(matrix(told), ())[0]["cells"][0]["reason"] == "kept in cell"  # type: ignore[index]


def test_a_time_lapse_with_a_violation_is_withheld() -> None:
    lapse = support.scenario(SCENARIO)
    lapse["engine"] = ENGINE
    assert withhold(lapse, ())[0] == lapse
    step = {**playback()["steps"][0], "violation": True}
    totals = dict.fromkeys(("data_files", "delete_files", "manifests", "bytes", "class_a", "class_b", "free_ops"), 0)
    lapse["frames"] = [{"step": step, "partitions": [], "totals": totals}]
    assert withhold(lapse, ())[0] is None


def test_the_switch_names_a_public_report_for_every_entry() -> None:
    path = Path(__file__).resolve().parents[2] / "src" / "tidewater" / "report" / "public_findings.json"
    entries = json.loads(path.read_text(encoding="utf-8"))
    assert all(set(entry) == {"engine", "version", "scenario", "report"} for entry in entries)
    assert all(entry["report"].startswith("https://") for entry in entries)
    assert len(public_findings()) == len(entries)


def test_a_published_id_does_not_tell_when_it_was_made() -> None:
    timed, other = "0198d0c4-1111-7abc-9def-0123456789ab", "5f0c1f5e-1111-4abc-9def-0123456789ab"
    step = {"index": 0, "lane": "maintainer", "op": "compact", "by": ENGINE, "outcome": "ok"}
    texts = [f"wrote data/{timed}.parquet", f"read data/{timed}.parquet and {other}"]
    run = playback(steps=[{**step, "index": index, "reason": text} for index, text in enumerate(texts)], violation=None)
    published = withhold(run, ())[0]
    assert published is not None
    wrote, read = (told["reason"] for told in published["steps"])
    neutral = wrote.removeprefix("wrote data/").removesuffix(".parquet")
    assert re.fullmatch(r"[0-9a-f]{8}-[0-9a-f]{4}-8[0-9a-f]{3}-9[0-9a-f]{3}-[0-9a-f]{12}", neutral)
    assert not neutral.startswith("0198d0c4")
    assert read == f"read data/{neutral}.parquet and {other}", "one file keeps one name"
    assert withhold(published, ())[0] == published


def test_a_clock_time_in_the_output_of_an_engine_is_not_published() -> None:
    said = 'at 2026/12/15 06:14:46 and {"timestamp":"2026-12-15T06:12:20.123Z"} of 2026-12-15'
    run = {**support.playback(SCENARIO), "engine": "tidewater"}
    run["steps"] = [{"index": 0, "lane": "maintainer", "op": "expire", "outcome": "noop", "reason": said}]
    published, _records = withhold(run, ())
    assert published is not None
    assert published["steps"][0]["reason"] == 'at <time> and {"timestamp":"<time>"} of 2026-12-15'
