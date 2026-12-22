"""The search of the repository for details of a pending finding. Every record here is invented."""

from __future__ import annotations

import json
import re
import subprocess
from pathlib import Path
from typing import Any

import pytest

from tests.tools.loading import REPOSITORY, load_tool

CHECK = load_tool("check_disclosure")
FILE_ID = "0a1b2c3d-1111-2222-3333-444455556666"
SNAPSHOT = "1234567890123456789"
RECORD: dict[str, Any] = {
    "reason": "invented loss in 3 of 3 runs; an invented fault on its own did it",
    "steps": [{"reason": "armed: the harness says this in every run"}, {"reason": "started"}],
    "violation": {"summary": "eleven invented rows are swapped", "paths": [f"s3://bucket/{FILE_ID}.parquet"]},
    "snapshot_id": SNAPSHOT,
}


@pytest.fixture
def records(tmp_path: Path) -> dict[str, tuple[set[str], set[str]]]:
    directory = tmp_path / "engine-x-late-delete"
    directory.mkdir()
    (directory / "playback.json").write_text(json.dumps(RECORD), encoding="utf-8")
    loaded: dict[str, tuple[set[str], set[str]]] = CHECK.load_records(tmp_path)
    return loaded


@pytest.mark.parametrize(
    "text",
    [
        "| Invented loss in 3 of 3\nruns |",
        "an invented fault on its own did it",
        "Eleven invented  rows are swapped.",
        f"snapshot {SNAPSHOT}",
        f"data/{FILE_ID.upper()}",
        "> Eleven invented\n>  rows are\n> > swapped.",
    ],
)
def test_a_text_of_the_record_is_found_and_not_repeated(
    records: dict[str, tuple[set[str], set[str]]], text: str
) -> None:
    assert CHECK.leaks([("a.md", text)], records, "salt", set()) == ["a.md: withheld text of engine-x-late-delete"]


def test_a_step_text_with_quotes_is_found_inside_a_json_file(tmp_path: Path) -> None:
    told = 'exit 7; stderr: File "invented.py", line 7, in invented_function'
    (tmp_path / "engine-x-late-delete").mkdir()
    record = json.dumps({"steps": [{"reason": told}]})
    (tmp_path / "engine-x-late-delete" / "playback.json").write_text(record, encoding="utf-8")
    loaded = CHECK.load_records(tmp_path)
    assert CHECK.leaks([("a.md", told)], loaded, "salt", set()) != []
    assert CHECK.leaks([("evidence/a.json", record)], loaded, "salt", set()) != []


def test_the_name_of_a_file_is_searched(records: dict[str, tuple[set[str], set[str]]]) -> None:
    for name in (f"shots/{FILE_ID}.png", "Eleven invented rows are swapped.png"):
        assert CHECK.leaks([(name, "")], records, "salt", set()) == [f"{name}: withheld text of engine-x-late-delete"]
    digests = {CHECK.digest("salt", FILE_ID)}
    assert CHECK.leaks([(f"{FILE_ID}.png", "")], {}, "salt", digests) != []


def test_a_playback_or_bundle_the_writer_would_withhold_is_found_without_the_records() -> None:
    run = {"kind": "playback", "engine": "engine-x", "scenario": "late-delete", "steps": [], "violation": RECORD}
    bundle = {"kind": "bundle", "playbacks": [run]}
    for name, document in (("evidence/playbacks/a.json", run), ("web/dist/evidence/bundle.json", bundle)):
        assert CHECK.told_in_documents([(name, json.dumps(document))]) == [
            f"{name}: withheld playback of engine-x-late-delete"
        ]
    clean = {**run, "violation": None}
    own = {**run, "engine": "tidewater", "disclosure": "public"}
    files = [("evidence/a.json", clean), ("evidence/b.json", own), ("src/a.json", run), ("evidence/c.json", {})]
    assert CHECK.told_in_documents([(name, json.dumps(document)) for name, document in files]) == []
    numbered = {**clean, "seed": "cell0900"}
    assert CHECK.told_in_documents([("evidence/a.json", json.dumps(numbered))]) == [
        "evidence/a.json: not as the writer publishes it; run tidewater report and build the site again"
    ]


@pytest.mark.parametrize(("gate", "sites"), [("e2e", 2), ("screenshots", 1)])
def test_the_site_the_browser_gate_builds_is_searched(
    gate: str, sites: int, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    told = subprocess.run(
        ["make", "-n", f"{gate}.run", f"RUN_DIR={tmp_path}"], check=True, capture_output=True, text=True, cwd=REPOSITORY
    ).stdout
    built = list(re.finditer(r'(?:--outDir |TIDEWATER_WATER_DIR=)"([^"]+)"', told))
    assert len(built) == sites
    stored = tmp_path / "digests.json"
    stored.write_text(json.dumps({"salt": "s", "digests": [CHECK.digest("s", FILE_ID)]}), encoding="utf-8")
    monkeypatch.setattr(CHECK, "DIGESTS", stored)
    for build in built:
        site = Path(build[1])
        assert f'check_disclosure.py --site "{site}"\n' in told[build.end() :]
        assert CHECK.main(["--site", str(site)]) == 1, "nothing was built"
        (site / "assets").mkdir(parents=True)
        assert CHECK.main(["--site", str(site)]) == 1, "no page was built"
        (site / "index.html").write_text("<title>A clean page</title>", encoding="utf-8")
        assert CHECK.main(["--site", str(site)]) == 0
        (site / "assets" / "index.css").write_text(f"/* {FILE_ID} */", encoding="utf-8")
        assert CHECK.main(["--site", str(site)]) == 1


def test_words_of_the_harness_are_not_a_leak(records: dict[str, tuple[set[str], set[str]]]) -> None:
    text = "armed: the harness says this in every run; started"
    assert CHECK.leaks([("a.md", text)], records, "salt", set()) == []


def test_without_the_records_the_stored_digests_find_the_ids() -> None:
    digests = {CHECK.digest("salt", FILE_ID), CHECK.digest("salt", SNAPSHOT)}
    for text in (f"x/{FILE_ID}.parquet", f'"{SNAPSHOT}"'):
        assert CHECK.leaks([("a.json", text)], {}, "salt", digests) == ["a.json: withheld file or snapshot id"]
    assert CHECK.leaks([("a.json", "1234567890123456780")], {}, "salt", digests) == []


@pytest.mark.parametrize(
    ("text", "count"),
    [
        ("On late-delete engine-x breaks I7.", 1),
        ("| engine-x | Late delete | four rows lost |", 1),
        ("- engine-x fails\n  `late-delete` after a 501", 1),
        ("engine-x has a finding on late-delete; its report is pending.", 0),
        ("engine-x runs.\n\nlate-delete checks I7.", 0),
        ("- engine-y breaks I7 on late-delete\n- engine-x passes", 0),
    ],
)
def test_a_paragraph_may_not_tie_a_detail_to_the_pending_cell(text: str, count: int) -> None:
    assert len(CHECK.told_in_docs([("docs/a.md", text), ("a.py", text)], [("engine-x", "late-delete")])) == count


@pytest.mark.parametrize(
    "text",
    [
        "### engine-x 9.9\n\nHow it is run.\n\n- `late-delete`: finding, lost rows (I7).\n",
        "| Scenario | engine-y | engine-x |\n|---|---|---|\n| Late delete | pass | finding I7 |\n",
        "| Engine | Scenario | Lost rows |\n|---|---|---|\n| engine-x | late-delete | 4 |\n",
    ],
    ids=["heading", "column", "detail in the column head"],
)
def test_a_detail_under_the_heading_or_column_of_the_engine_is_found(text: str) -> None:
    assert CHECK.told_in_docs([("docs/a.md", text)], [("engine-x", "late-delete")]) != []


@pytest.mark.parametrize(
    ("text", "count"),
    [
        ("engine-x:\n\n- `late-delete`: lost rows", 1),
        ("- engine-x\n  - late-delete breaks I7", 1),
        ("| # | Scenario | engine-x |\n|---|---|---|\n| 1 | late-delete | I7 |", 1),
        ("### engine-x on late-delete\nFour rows are lost.", 1),
        ("| engine-x | x |\n|---|---|\n| late-delete of engine-x | I7 |", 1),
        ("| Scenario | engine-y | engine-x |\n|---|---|---|\n| late-delete | I7 | report pending |", 0),
        ("### engine-x\n\nIt runs.\n\n### engine-y\n\n- late-delete breaks I7", 0),
        ("| engine-x |\n|---|\n| a |\n\n| Scenario | engine-y |\n|---|---|\n| late-delete | I7 |", 0),
        ("## Lost rows (I7)\n\n- engine-x: `late-delete`", 1),
        ("# Losses\n\n## Lost rows\n\nSome.\n\n- engine-x\n  - late-delete, four", 1),
        ("Lost rows (I7):\n\n- engine-x on late-delete", 1),
        ("## Lost rows\n\n| Scenario | engine-x |\n|---|---|\n| late-delete | 4 |", 1),
        ("## Lost rows\n\n- engine-y on late-delete\n\n## Runs\n\n- engine-x on late-delete", 0),
        ("| Engine | Scenario | Lost rows |\n|---|---|---|\n| engine-x | late-delete | report pending |", 0),
        ("| Engine | Scenario | Lost rows |\n|---|---|---|\n| engine-x | late-delete | - |", 0),
        ("| Engine | Scenario | Lost rows |\n|---|---|---|\n| engine-y | late-delete | 4 |", 0),
    ],
)
def test_a_detail_is_named_once_and_only_for_the_engine_it_stands_under(text: str, count: int) -> None:
    pending = [("engine-x", "late-delete")] * 2  # the same scenario in both tiers
    assert len(CHECK.told_in_docs([("docs/a.md", text)], pending)) == count


@pytest.mark.parametrize(
    ("text", "count"),
    [
        ("- `matrix-playback-finding-*`: the callout reads I7", 1),
        ("- `matrix-playback-pass-*`: the callout reads I7", 0),
        ("**H1. The page is too wide in the finding playback.**\n- Files: `a.png`.\n- Two rows are lost.", 1),
        ("**H1. The page is too wide in the finding playback.**\n\nNext.\n\n- Two rows are lost.", 0),
        ("**M6. Finding detail is hard to read.**\n- Say why it loses rows.", 1),
        ("The finding cell is red.", 0),
        ("A playback of the finding shows three lost rows.", 1),
        ("### H1. The finding cell\n\n| Wrong | Change |\n|---|---|\n| lost rows | none |", 1),
        ("Finding: lost rows.", 0),
    ],
)
def test_a_name_that_stands_for_the_pending_cell_ties_a_detail_to_it(text: str, count: int) -> None:
    assert len(CHECK.told_in_docs([("docs/a.md", text)], [("engine-x", "late-delete")])) == count
    assert CHECK.told_in_docs([("docs/a.md", text)], []) == []


@pytest.mark.parametrize("word", ["lost", "losses", "duplicate", "reappearing", "orphaned", "stale", "Disagrees"])
def test_every_kind_of_result_is_a_detail(word: str) -> None:
    assert CHECK.told_in_docs([("a.md", f"engine-x on late-delete: {word} rows")], [("engine-x", "late-delete")]) != []


def test_a_word_that_only_begins_like_a_loss_is_no_detail() -> None:
    text = "engine-x on late-delete: close the loser of the closest race"
    assert CHECK.told_in_docs([("a.md", text)], [("engine-x", "late-delete")]) == []


PENDING_CELL = {
    "engine": "engine-x",
    "scenario": "late-delete",
    "tier": "engine",
    "status": "finding",
    "reason": "report pending",
    "disclosure": "pending",
}
RUN = {
    "kind": "playback",
    "engine": "engine-x",
    "scenario": "late-delete",
    "steps": [],
    "violation": {"invariant": "I7"},
}


@pytest.mark.parametrize(
    ("name", "text"),
    [
        ("", ""),
        ("src/a.py", f"# {FILE_ID}"),
        ("docs/a.md", "On late-delete engine-x breaks I7."),
        ("evidence/playbacks/engine-x-late-delete.json", "{}"),
        ("evidence/bundle.json", json.dumps({"kind": "bundle", "playbacks": [RUN]})),
    ],
    ids=["nothing planted", "id", "document", "playback of the pending cell", "bundle"],
)
def test_the_command_fails_on_what_each_search_finds(
    name: str, text: str, tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    """One leak is planted per search, and no other search finds it."""
    repository, stored = tmp_path / "repository", tmp_path / "digests.json"
    stored.write_text(json.dumps({"salt": "s", "digests": [CHECK.digest("s", FILE_ID)]}), encoding="utf-8")
    monkeypatch.setattr(CHECK, "DIGESTS", stored)
    files = {"evidence/matrix.json": json.dumps({"cells": [PENDING_CELL]}), "README.md": "A clean page."}
    for path, content in {**files, **({name: text} if name else {})}.items():
        (repository / path).parent.mkdir(parents=True, exist_ok=True)
        (repository / path).write_text(content, encoding="utf-8")
    monkeypatch.chdir(repository)
    subprocess.run(["git", "init", "-q"], check=True)
    subprocess.run(["git", "add", "."], check=True)
    assert CHECK.main([]) == (1 if name else 0)
    found = capsys.readouterr().out.splitlines()[:-1]
    assert [line.partition(":")[0] for line in found] == ([name] if name else [])


def test_a_pending_cell_with_details_or_a_playback_is_found(tmp_path: Path) -> None:
    cell: dict[str, Any] = PENDING_CELL
    assert CHECK.told_in_evidence({"cells": [cell, {**cell, "status": "pass", "seeds": 1}]}, tmp_path) == []
    (tmp_path / "engine-x-late-delete.json").write_text("{}", encoding="utf-8")
    assert len(CHECK.told_in_evidence({"cells": [{**cell, "invariant": "I7"}]}, tmp_path)) == 2


@pytest.mark.parametrize("label", [{}, {"disclosure": "public"}])
def test_details_of_a_finding_nobody_made_public_are_found_without_the_records(
    tmp_path: Path, label: dict[str, str]
) -> None:
    cell = {
        "engine": "engine-x",
        "scenario": "late-delete",
        "tier": "engine",
        "status": "finding",
        "reason": "invented loss",
        "invariant": "I7",
        **label,
    }
    assert CHECK.told_in_evidence({"cells": [cell]}, tmp_path) != []


def test_records_written_in_a_linked_worktree_are_searched_for(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    def git(*arguments: str) -> None:
        identity = ["-c", "user.name=t", "-c", "user.email=t@example.invalid"]
        subprocess.run(["git", *identity, *arguments], check=True, capture_output=True)

    main, linked = tmp_path / "main", tmp_path / "linked"
    (main / "evidence").mkdir(parents=True)
    (main / "evidence" / "matrix.json").write_text('{"cells": []}', encoding="utf-8")
    (main / "notes.md").write_text(RECORD["violation"]["summary"], encoding="utf-8")
    monkeypatch.chdir(main)
    git("init", "-q")
    git("add", ".")
    git("commit", "-qm", "first")
    git("worktree", "add", "-q", str(linked))
    # Where `tidewater check --tier engine` keeps the records of a run in this worktree.
    records = linked / "local" / "disclosures" / "engine-x-late-delete"
    records.mkdir(parents=True)
    (records / "playback.json").write_text(json.dumps(RECORD), encoding="utf-8")
    monkeypatch.chdir(linked)
    assert CHECK.main([]) == 1
    assert "notes.md: withheld text of engine-x-late-delete" in capsys.readouterr().out


@pytest.mark.model
def test_the_repository_holds_no_detail_and_says_what_was_searched(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    monkeypatch.chdir(REPOSITORY)
    status = CHECK.main([])
    printed = capsys.readouterr().out
    assert status == 0, printed
    here = any(any(directory.glob("*/*.json")) for directory in CHECK.records_directories())
    assert ("for the full records" if here else "no full records here") in printed


def test_a_fresh_clone_runs_the_digests_and_says_so(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str], tmp_path: Path
) -> None:
    monkeypatch.chdir(REPOSITORY)
    monkeypatch.setattr(CHECK, "records_directories", lambda: {tmp_path})
    assert CHECK.main([]) == 0
    assert "no full records here (local/disclosures), so ids only" in capsys.readouterr().out
    monkeypatch.setattr(CHECK, "tracked_texts", lambda: iter([("a.md", FILE_ID)]))
    stored = tmp_path / "digests.json"
    stored.write_text(json.dumps({"salt": "s", "digests": [CHECK.digest("s", FILE_ID)]}), encoding="utf-8")
    monkeypatch.setattr(CHECK, "DIGESTS", stored)
    assert CHECK.main([]) == 1


def test_a_record_without_stored_digests_fails_until_they_are_written(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str], tmp_path: Path
) -> None:
    directory = tmp_path / "records" / "engine-x-late-delete"
    directory.mkdir(parents=True)
    (directory / "playback.json").write_text(json.dumps(RECORD), encoding="utf-8")
    stored = tmp_path / "digests.json"
    stored.write_text(json.dumps({"salt": "s", "digests": []}), encoding="utf-8")
    monkeypatch.chdir(REPOSITORY)
    monkeypatch.setattr(CHECK, "records_directories", lambda: {tmp_path / "records"})
    monkeypatch.setattr(CHECK, "tracked_texts", lambda: iter([]))
    monkeypatch.setattr(CHECK, "DIGESTS", stored)
    assert CHECK.main([]) == 1
    assert "run tools/check_disclosure.py --write" in capsys.readouterr().out
    assert CHECK.main(["--write"]) == 0
    assert CHECK.main([]) == 0
