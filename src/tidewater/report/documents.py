"""Reading the evidence directory: every document that exists, validated against the schema.

Each input is optional. A file that does not exist is reported as missing and never
replaced by a default; a file that exists but does not match the schema is an error.
"""

from __future__ import annotations

import gzip
import json
from collections.abc import Mapping
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from tidewater.core.errors import UsageError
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


def _read_all(directory: Path, kind: str) -> tuple[Document, ...]:
    if not directory.is_dir():
        return ()
    return tuple(read_document(path, kind) for path in sorted(directory.glob("*.json")))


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


def load_evidence(evidence_dir: Path) -> Evidence:
    """Read and validate whatever the directory holds. A directory that does not exist is empty."""
    documents = {
        kind: read_document(evidence_dir / name, kind)
        for kind, name in SINGLE_DOCUMENTS.items()
        if (evidence_dir / name).is_file()
    }
    raw_dir = evidence_dir / RAW_DIR
    summary_path = evidence_dir / SUMMARY_FILE
    raw = tuple(read_raw_header(path) for path in sorted(raw_dir.glob(f"*{RAW_SUFFIX}"))) if raw_dir.is_dir() else ()
    return Evidence(
        root=evidence_dir,
        documents=documents,
        scenarios=_read_all(evidence_dir / SCENARIO_DIR, "scenario"),
        playbacks=_read_all(evidence_dir / PLAYBACK_DIR, "playback"),
        raw_headers=raw,
        summary=read_document(summary_path, "summary") if summary_path.is_file() else None,
    )


def dump_json(document: Mapping[str, object], *, compact: bool = False) -> str:
    """Stable JSON text: sorted keys and a trailing newline, so equal documents are equal bytes."""
    if compact:
        return json.dumps(document, sort_keys=True, separators=(",", ":"), ensure_ascii=False) + "\n"
    return json.dumps(document, sort_keys=True, indent=1, ensure_ascii=False) + "\n"


def write_document(path: Path, document: Mapping[str, object], *, compact: bool = False) -> Path:
    """Validate ``document`` and write it as ``dump_json`` text. Returns ``path``.

    The one way a published document reaches a file (docs/adr/0110): a document that does
    not match the schema raises UsageError and nothing is written.
    """
    validate_document(document)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(dump_json(document, compact=compact), encoding="utf-8")
    return path
