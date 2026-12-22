"""Fail when a tracked file holds details of a finding whose report is pending (docs/adr/0125).

Three searches, over the name and text of every tracked file and the built site when there is one:

- With ``local/disclosures/`` (the build machine and its worktrees): the texts, file names
  and ids of the full records, compared without regard to case, spacing, markdown quote
  markers and the escapes of JSON strings.
- Everywhere: the file and snapshot ids of the records, by the salted digests in
  ``tools/withheld_digests.json``. Only ids are stored: they cannot be guessed, while a
  digest of a sentence would confirm a guess of the sentence.
- Everywhere: the evidence holds nothing the writer would withhold (``report/disclosure.py``
  decides, not a label in the document), and no paragraph of a markdown file names the engine
  and the scenario of a pending cell, or calls it "the finding playback" or the like, together
  with a fault, an invariant, a status code or a result. The headings, lead lines in bold, list
  items and column heads a text stands under count as part of it.

``--site <directory>`` searches this built site and nothing else. Each gate that builds one names it
here, and a site that is missing or has no page is a failure.

``--write`` stores the digests of the records that are present. The output names the record
that was found, never the text.
"""

from __future__ import annotations

import hashlib
import json
import re
import subprocess
import sys
from collections.abc import Iterable, Iterator, Mapping
from itertools import chain
from pathlib import Path
from typing import Any

from tracked import tracked_texts

from tidewater.report.disclosure import PENDING, Withheld, public_findings, withhold
from tidewater.report.documents import DISCLOSURES

DIGESTS = Path(__file__).with_name("withheld_digests.json")
MATRIX = Path("evidence/matrix.json")
BUILT = (Path("web/dist"), Path("web/public/evidence"))
TOLD_KEYS = ("reason", "summary", "paths")
HARNESS_WORDS = ("armed: ", "started", "parked ")
"""Beginnings of step reasons the harness writes itself, in the runs of every engine."""
MIN_TEXT = 20
UNGUESSABLE = re.compile(r"[0-9a-f]{8}(?:-[0-9a-f]{4}){3}-[0-9a-f]{12}|(?<!\d)\d{16,}(?!\d)")
DETAIL = re.compile(
    r"\bI[1-9]\b|\b(?:4(?:09|12|29)|50\d)\b|applied-\w+|\w(?:Exception|Error|Unavailable|Unknown)\b"
    r"|\bmissing\b|\blos(?:t|s|ses|e|es|ing)\b|\bdelet\w+|\bduplicat\w+|\btwice\b|\bresurrect\w*|\breappear\w*"
    r"|\borphan\w*|\bcorrupt\w*|\bstale\b|\bunreadable\b|\bdisagree\w*",
    re.IGNORECASE,
)
ALIAS = re.compile(
    r"matrix-playback-finding|\bfinding (?:playback|cell|detail)\b|\bplayback of (?:the|a) finding\b", re.IGNORECASE
)
"""Names the documents give the pending cell without its engine and scenario."""
QUOTE = re.compile(r"^[ \t]*(?:>[ \t]?)+", re.MULTILINE)
ESCAPED = re.compile(r'"(?:[^"\\\n]|\\.)*"')
"""A JSON string literal on one line."""
BLOCK = re.compile(r"\n\s*\n|\n(?=\s*(?:[-*|]|\d+\.) ?)|\n(?=#{1,6} )")
HEADING = re.compile(r"^(#{1,6}) .*", re.MULTILINE)
ITEM = re.compile(r"\s*(?:[-*]|\d+\.) ")
LEAD = re.compile(r"\*\*.+\*\*\s*|.*:\s*", re.DOTALL)
"""A paragraph that stands over what follows it: a line in bold, or one that ends with a colon."""
COLUMN = re.compile(r"(?<!\\)\|")
RULE = re.compile(r"[\s|:-]+")
UNTOLD = re.compile(r"[\s-]*(?:report pending)?\s*", re.IGNORECASE)
"""A table cell that says nothing, whatever the head of its column names."""
PARAGRAPH, LIST, BELOW_ALL = 7, 8, 1000
"""How deep a paragraph, a list item and a table row are, below the six levels of headings."""

Texts = Iterable[tuple[str, str]]


def records_directories() -> set[Path]:
    """``local/disclosures`` of this worktree, where a run here writes, and of the main checkout."""
    command = ["git", "rev-parse", "--path-format=absolute", "--show-toplevel", "--git-common-dir"]
    top, common = subprocess.run(command, check=True, capture_output=True, text=True).stdout.splitlines()
    return {Path(top) / DISCLOSURES, Path(common).parent / DISCLOSURES}


def normal(text: str) -> str:
    return " ".join(QUOTE.sub("", text).lower().split())


def unescaped(text: str) -> Iterator[str]:
    """What the JSON strings with an escape in them say."""
    for literal in ESCAPED.findall(text):
        if "\\" in literal:
            try:
                yield json.loads(literal)
            except ValueError:  # a string of another language
                continue


def _told(value: object, key: str = "") -> Iterator[str]:
    if isinstance(value, Mapping):
        for name, inner in value.items():
            yield from _told(inner, name)
    elif isinstance(value, list):
        for inner in value:
            yield from _told(inner, key)
    elif isinstance(value, str) and key in TOLD_KEYS and not value.startswith(HARNESS_WORDS):
        yield value


def withheld_texts(record: object) -> set[str]:
    """The clauses of every reason, summary and path of a record that are long enough to search for."""
    clauses = (normal(clause) for text in _told(record) for clause in [text, *text.split("; ")])
    return {clause for clause in clauses if len(clause) >= MIN_TEXT}


def ids_in(text: str) -> set[str]:
    return set(UNGUESSABLE.findall(text.lower()))


def load_records(*directories: Path) -> dict[str, tuple[set[str], set[str]]]:
    """Per finding directory: the texts and the ids of its records."""
    records: dict[str, tuple[set[str], set[str]]] = {}
    for path in chain.from_iterable(directory.glob("*/*.json") for directory in directories):
        raw = path.read_text(encoding="utf-8")
        texts, ids = records.setdefault(path.parent.name, (set(), set()))
        texts |= withheld_texts(json.loads(raw))
        ids |= ids_in(raw)
    return records


def digest(salt: str, token: str) -> str:
    return hashlib.sha256(f"{salt}:{token}".encode()).hexdigest()


def leaks(files: Texts, records: Mapping[str, tuple[set[str], set[str]]], salt: str, digests: set[str]) -> list[str]:
    found: list[str] = []
    for name, text in files:
        flat = normal("\n".join([name, text, *unescaped(text)])) if records else ""
        for finding, (texts, ids) in records.items():
            if any(one in flat for one in chain(texts, ids)):
                found.append(f"{name}: withheld text of {finding}")
        if any(digest(salt, token) in digests for token in ids_in(f"{name}\n{text}")):
            found.append(f"{name}: withheld file or snapshot id")
    return found


def judged(matrix: Mapping[str, Any]) -> tuple[list[tuple[str, str]], tuple[Withheld, ...]]:
    """The engine and scenario of each pending cell, and the cells that hold what the writer withholds."""
    published, withheld = withhold({"engines": [], **matrix, "kind": "matrix"}, public_findings())
    cells = published["cells"] if published else []
    return [(cell["engine"], cell["scenario"]) for cell in cells if cell.get("disclosure") == PENDING], withheld


def blocks(text: str) -> Iterator[tuple[str, str]]:
    """Each heading, paragraph, list item and table row, with the headings and items it stands under.

    A paragraph in bold or with a colon at its end stands over what follows, up to the next paragraph.
    """
    above: dict[int, str] = {}
    fenced = False
    for block in BLOCK.split(HEADING.sub(r"\g<0>\n", QUOTE.sub("", text))):
        heading = None if fenced else HEADING.match(block)
        indent = len(block) - len(block.lstrip())
        item = ITEM.match(block)
        if heading:
            depth = len(heading[1])
        elif fenced or block.lstrip().startswith("|"):
            depth = BELOW_ALL
        else:
            depth = LIST + indent if item or indent else PARAGRAPH
        above = {level: words for level, words in above.items() if level < depth}
        yield block, " ".join(above.values())
        if heading or item or (depth == PARAGRAPH and LEAD.fullmatch(block)):
            above[depth] = block
        fenced ^= block.count("```") % 2 == 1


def units(text: str) -> Iterator[tuple[str, list[tuple[str, str]]]]:
    """Each block, and the texts in which a detail counts, each with the other words that say of what.

    A block counts together with what it stands under. A table row counts as a whole, and cell by
    cell with the head of the column; the rest of the row only says of what.
    """
    head: list[str] = []
    last: list[str] = []
    for block, above in blocks(text):
        parts = [(f"{above} {block}", "")]
        if not block.lstrip().startswith("|"):
            head = last = []
        elif RULE.fullmatch(block):
            head = last
        else:
            last = COLUMN.split(block.strip())[1:]
            told = ((title, cell) for title, cell in zip(head, last, strict=False) if not UNTOLD.fullmatch(cell))
            parts += [(f"{above} {title} {cell}", block) for title, cell in told]
        yield block, parts


def told_in_docs(files: Texts, pending: Iterable[tuple[str, str]]) -> list[str]:
    """Paragraphs, list items and table rows that tie a detail to a pending cell, each named once."""
    cells = [
        (engine, re.compile(re.escape(scenario).replace("\\-", "[-\\s]+"), re.IGNORECASE))
        for engine, scenario in dict.fromkeys(pending)
    ]

    def tells(detail: str, about: str, engine: str, scenario: re.Pattern[str]) -> bool:
        text = f"{about} {detail}"
        named = ALIAS.search(text) or (engine in text.lower() and scenario.search(text))
        return bool(named and DETAIL.search(scenario.sub("", detail)))

    return [
        f"{name}: a detail of the pending finding of {engine}: {normal(block)[:60]}"
        for name, text in files
        if name.endswith(".md")
        for block, parts in units(text)
        for engine, scenario in cells
        if any(tells(detail, about, engine, scenario) for detail, about in parts)
    ]


def told_in_evidence(matrix: Mapping[str, Any], playbacks: Path) -> list[str]:
    pending, withheld = judged(matrix)
    shown = (playbacks / f"{engine}-{scenario}.json" for engine, scenario in pending)
    return [
        *(f"{MATRIX}: the pending cell {one.engine}-{one.scenario} holds details" for one in withheld),
        *(f"{path}: playback of a pending cell" for path in shown if path.exists()),
    ]


def told_in_documents(files: Texts) -> list[str]:
    """Bundles, playbacks and time-lapses that hold more than the writer would publish."""
    found = []
    for name, text in files:
        if "evidence/" in name and name.endswith(".json") and name != str(MATRIX):
            document = json.loads(text)
            published, withheld = withhold(document, public_findings()) if "kind" in document else (document, ())
            found += [f"{name}: withheld {one.kind} of {one.engine}-{one.scenario}" for one in withheld]
            if not withheld and published != document:
                found.append(f"{name}: not as the writer publishes it; run tidewater report and build the site again")
    return found


def built_texts(*roots: Path) -> Iterator[tuple[str, str]]:
    """Every file of these directories. A font or an image has no text, but it has a name."""
    for path in chain.from_iterable(root.rglob("*") for root in roots):
        if path.is_file():
            try:
                text = path.read_text(encoding="utf-8", errors="replace")
            except FileNotFoundError:  # a draft that a run beside this one has renamed (web/scripts/write.mjs)
                continue
            yield str(path), text


def told_in_site(
    site: Path, records: Mapping[str, tuple[set[str], set[str]]], salt: str, digests: set[str]
) -> list[str]:
    files = list(built_texts(site))
    print(f"disclosure: searched {len(files)} files of the site {site}")
    if not any(name.endswith(".html") for name, _text in files):
        return [f"{site}: no page was built here"]
    return [*leaks(files, records, salt, digests), *told_in_documents(files)]


def write_digests(records: Mapping[str, tuple[set[str], set[str]]], stored: Mapping[str, Any]) -> None:
    ids = {digest(stored["salt"], token) for _texts, tokens in records.values() for token in tokens}
    text = json.dumps({"salt": stored["salt"], "digests": sorted(ids)}, indent=1)
    DIGESTS.write_text(text + "\n", encoding="utf-8")
    print(f"disclosure: wrote {len(ids)} digests")


def main(argv: list[str]) -> int:
    stored = json.loads(DIGESTS.read_text(encoding="utf-8"))
    digests = set(stored["digests"])
    records = load_records(*records_directories())
    if argv[:1] == ["--site"]:
        found = told_in_site(Path(argv[1]), records, stored["salt"], digests)
        print("\n".join(found), end="\n" if found else "")
        return 1 if found else 0
    if "--write" in argv:
        write_digests(records, stored)
        return 0
    matrix = json.loads(MATRIX.read_text(encoding="utf-8"))
    tracked = list(tracked_texts())
    published = [*tracked, *built_texts(*BUILT)]
    found = leaks(published, records, stored["salt"], digests)
    found += told_in_docs(tracked, judged(matrix)[0])
    found += told_in_evidence(matrix, MATRIX.parent / "playbacks")
    found += told_in_documents(published)
    if any(digest(stored["salt"], token) not in digests for _texts, ids in records.values() for token in ids):
        found.append("tools/withheld_digests.json: a record is not covered; run tools/check_disclosure.py --write")
    print("\n".join(found), end="\n" if found else "")
    scope = "the full records" if records else "no full records here (local/disclosures), so ids only"
    print(f"disclosure: searched {len(tracked)} tracked files for {scope}, {len(digests)} digests and the doc rule")
    return 1 if found else 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
