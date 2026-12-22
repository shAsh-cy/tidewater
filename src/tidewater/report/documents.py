"""Reading the evidence directory: every document that exists, validated against the schema.

Each input is optional. A file that does not exist is reported as missing and never
replaced by a default; a file that exists but does not match the schema is an error.
"""

from __future__ import annotations

import gzip
import hashlib
import json
from collections.abc import Iterable, Mapping
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from tidewater.core.errors import UsageError
from tidewater.report.disclosure import Withheld, public_findings, withhold
from tidewater.report.validate import validate_document

Document = dict[str, Any]
"""A document as it was read from a file. What this package builds is typed (``report.types``)."""

SINGLE_DOCUMENTS: Mapping[str, str] = {
    "matrix": "matrix.json",
    "mutants": "mutants.json",
    "soak": "soak.json",
    "cost": "cost.json",
    "benchmarks": "benchmarks.json",
}
"""Document kind to its file name under the evidence directory."""

SUMMARY_FILE = "summary.json"
SCENARIO_DIR = "scenarios"
PLAYBACK_DIR = "playbacks"
RAW_DIR = "raw"
RAW_SUFFIX = ".jsonl.gz"
DISCLOSURES = Path("local", "disclosures")
"""Where the full records of what is withheld are kept, beside the evidence directory. Not tracked."""


@dataclass(frozen=True, slots=True)
class Evidence:
    """What the evidence directory holds. ``documents`` has an entry only for files that exist."""

    root: Path
    documents: Mapping[str, Document] = field(default_factory=dict)
    scenarios: tuple[Document, ...] = ()
    playbacks: tuple[Document, ...] = ()
    raw_headers: tuple[Document, ...] = ()
    summary: Document | None = None

    def get(self, kind: str) -> Document | None:
        return self.documents.get(kind)

    @property
    def missing(self) -> tuple[str, ...]:
        """File names of the single documents that were not found, in a fixed order."""
        return tuple(name for kind, name in SINGLE_DOCUMENTS.items() if kind not in self.documents)


def read_document(path: Path, expected_kind: str) -> Document:
    """Parse and validate one document. Raises UsageError naming the file and the problem."""
    try:
        document = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError) as err:
        raise UsageError(f"{path}: cannot read as JSON: {err}") from err
    if not isinstance(document, dict):
        raise UsageError(f"{path}: the document is not a JSON object")
    if document.get("kind") != expected_kind:
        raise UsageError(f"{path}: expected kind {expected_kind!r}, found {document.get('kind')!r}")
    try:
        validate_document(document)
    except UsageError as err:
        raise UsageError(f"{path}: {err}") from err
    return document


def _read_publishable(path: Path, kind: str, disclosures: Path | None) -> Document | None:
    """What may be published of the document at ``path``, or None when that is nothing.

    With ``disclosures`` a file that holds more than that, written before the rule or by hand,
    is written again and its full record kept.
    """
    document = read_document(path, kind)
    published, withheld = withhold(document, public_findings())
    if disclosures is not None and (withheld or published != document):
        write_document(path, document, disclosures=disclosures)
    return published


def _read_all(directory: Path, kind: str, disclosures: Path | None) -> tuple[Document, ...]:
    if not directory.is_dir():
        return ()
    found = (_read_publishable(path, kind, disclosures) for path in sorted(directory.glob("*.json")))
    return tuple(document for document in found if document is not None)


def read_raw_header(path: Path) -> Document:
    """The first line of a raw ``.jsonl.gz`` file: what was run, when, and under which load."""
    try:
        with gzip.open(path, "rt", encoding="utf-8") as stream:
            header = json.loads(stream.readline())
    except (OSError, EOFError, ValueError) as err:
        raise UsageError(f"{path}: cannot read the raw header: {err}") from err
    if not isinstance(header, dict):
        raise UsageError(f"{path}: the raw header is not a JSON object")
    return header


def load_evidence(evidence_dir: Path, disclosures: Path | None = None) -> Evidence:
    """Read and validate whatever the directory holds, without the details of pending violations.

    With ``disclosures`` those details are taken out of the files as well (``_read_publishable``).
    A directory that does not exist is empty.
    """
    read = {
        kind: _read_publishable(evidence_dir / name, kind, disclosures)
        for kind, name in SINGLE_DOCUMENTS.items()
        if (evidence_dir / name).is_file()
    }
    raw_dir = evidence_dir / RAW_DIR
    summary_path = evidence_dir / SUMMARY_FILE
    raw = tuple(read_raw_header(path) for path in sorted(raw_dir.glob(f"*{RAW_SUFFIX}"))) if raw_dir.is_dir() else ()
    return Evidence(
        root=evidence_dir,
        documents={kind: document for kind, document in read.items() if document is not None},
        scenarios=_read_all(evidence_dir / SCENARIO_DIR, "scenario", disclosures),
        playbacks=_read_all(evidence_dir / PLAYBACK_DIR, "playback", disclosures),
        raw_headers=raw,
        summary=read_document(summary_path, "summary") if summary_path.is_file() else None,
    )


def dump_json(document: Mapping[str, object], *, compact: bool = False) -> str:
    """Stable JSON text: sorted keys and a trailing newline, so equal documents are equal bytes."""
    if compact:
        return json.dumps(document, sort_keys=True, separators=(",", ":"), ensure_ascii=False) + "\n"
    return json.dumps(document, sort_keys=True, indent=1, ensure_ascii=False) + "\n"


def keep_withheld(directory: Path, withheld: Iterable[Withheld]) -> None:
    """Write each full record to ``<engine>-<scenario>/<kind>-<digest>.json`` under ``directory``.

    The digest is of the content, so a later run adds its record and replaces none.
    """
    for one in withheld:
        text = dump_json(one.record)
        digest = hashlib.sha256(text.encode()).hexdigest()[:12]
        path = directory / f"{one.engine}-{one.scenario}" / f"{one.kind}-{digest}.json"
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text, encoding="utf-8")


def publishable(
    path: Path, document: Mapping[str, object], disclosures: Path | None = None
) -> tuple[Document | None, tuple[Withheld, ...]]:
    """What may be published at ``path`` of a document, and the records of the rest.

    Raises UsageError for a document that does not match the schema, and without
    ``disclosures`` for one that holds something to withhold.
    """
    validate_document(document)
    published, withheld = withhold(document, public_findings())
    if withheld and disclosures is None:
        raise UsageError(f"{path}: holds a violation whose report is pending, and no directory for its record")
    return published, withheld


def write_document(
    path: Path, document: Mapping[str, object], *, compact: bool = False, disclosures: Path | None = None
) -> Path:
    """Validate ``document`` and write what may be published of it as ``dump_json`` text.

    The one way a published document reaches a file (docs/adr/0110): a document that does
    not match the schema raises UsageError and nothing is written. The details of a violation
    whose report is pending are left out here, whatever the caller says about them
    (docs/adr/0125), and their full record goes to ``disclosures``; without that directory a
    document with something to withhold raises UsageError and nothing is written. For a
    playback that is withheld as a whole no file is left at ``path``.
    """
    published, withheld = publishable(path, document, disclosures)
    if disclosures is not None:
        keep_withheld(disclosures, withheld)
    if published is None:
        path.unlink(missing_ok=True)
        return path
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(dump_json(published, compact=compact), encoding="utf-8")
    return path
