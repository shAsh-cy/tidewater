"""The checks of the documents and of the size of the evidence, and what they count."""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from tests.tools.loading import load_tool

LINKS = load_tool("linkcheck")
BUDGET = load_tool("evidence_budget")
SMOKE = load_tool("engine_smoke")


@pytest.fixture
def counts(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    monkeypatch.chdir(tmp_path)
    return tmp_path / "run" / "counts.json"


def test_links_and_named_documents_have_to_exist(counts: Path, capsys: pytest.CaptureFixture[str]) -> None:
    Path("docs").mkdir()
    Path("docs/A.md").write_text("[b](B.md#part) [site](https://example.invalid) `docs/B.md`\n", encoding="utf-8")
    Path("docs/B.md").write_text("no pointer, `docs/adr/NNNN-title.md`\n", encoding="utf-8")
    assert LINKS.main(["--summary", str(counts)]) == 0
    assert json.loads(counts.read_text(encoding="utf-8")) == {"links": 2}
    Path("README.md").write_text("`docs/C.md` and [c](docs/C.md)\n", encoding="utf-8")
    assert LINKS.main([]) == 1
    assert "README.md: broken link docs/C.md" in capsys.readouterr().out


@pytest.mark.parametrize(
    "text",
    [
        '[c](C.md "the title (of it)")',
        "[c](C.md 'title')",
        "[c](<C.md>)",
        "[c][ref]\n\n[ref]: C.md",
        '[ref]\n\n[ref]: <C.md#part> "title"',
        "`docs/C.md#part`",
        "`docs/C.md:12`",
        "`./docs/C.md`",
        "```\ncode\n```\n[c](C.md)",
        "```one line``` of code\n[c](C.md)",
    ],
)
def test_every_way_to_write_a_link_is_read(counts: Path, text: str) -> None:
    Path("docs").mkdir()
    Path("docs/A.md").write_text(f"{text}\n", encoding="utf-8")
    assert LINKS.main([]) == 1
    Path("docs/C.md").write_text("It exists.\n", encoding="utf-8")
    assert LINKS.main(["--summary", str(counts)]) == 0
    assert json.loads(counts.read_text(encoding="utf-8")) == {"links": 1}


@pytest.mark.parametrize(
    "text",
    [
        "```md\n[c](C.md) `docs/C.md`\n[ref]: C.md\n```",
        "- item\n\n  ~~~\n  [c](C.md)\n  ~~~",
        "````\n```\n[c](C.md)\n```\n````",
        "```\n[c](C.md)",
        "[^1]: a footnote",
    ],
)
def test_a_link_in_a_code_fence_is_no_link(counts: Path, text: str) -> None:
    Path("docs").mkdir()
    Path("docs/A.md").write_text(f"{text}\n", encoding="utf-8")
    assert LINKS.main(["--summary", str(counts)]) == 0
    assert json.loads(counts.read_text(encoding="utf-8")) == {"links": 0}


def test_nothing_to_check_is_counted_as_nothing(counts: Path) -> None:
    assert LINKS.main(["--summary", str(counts)]) == 0
    assert json.loads(counts.read_text(encoding="utf-8")) == {"links": 0}
    assert BUDGET.main(["--summary", str(counts)]) == 0
    assert json.loads(counts.read_text(encoding="utf-8")) == {"files": 0}


def test_an_engine_smoke_without_the_stack_writes_no_counts(
    counts: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    def missing() -> None:
        raise SMOKE.BinariesMissingError("not installed", ("postgres",))

    monkeypatch.setattr(SMOKE, "find_binaries", missing)
    assert SMOKE.main(["--summary", str(counts)]) == 0
    assert capsys.readouterr().out == "skipped: postgres not installed\n"
    assert not counts.exists()
