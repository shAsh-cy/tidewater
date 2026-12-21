"""Put saved full records back into the evidence once their finding is public (docs/PUBLISHING.md).

A record is what ``write_document`` kept: the cell of a matrix, or a playback. The writer
judges it again, so a finding that ``public_findings.json`` does not name is refused.
"""

from __future__ import annotations

import json
from collections.abc import Mapping, Sequence
from pathlib import Path
from typing import Any

from tidewater.core.errors import UsageError
from tidewater.report.documents import PLAYBACK_DIR, SINGLE_DOCUMENTS, read_document, write_document


def _place(cell: Mapping[str, Any]) -> tuple[str, str, str]:
    return cell["engine"], cell["scenario"], cell["tier"]


def _with_cells(matrix: Mapping[str, Any], record: Mapping[str, Any], path: Path) -> dict[str, Any]:
    """``matrix`` with the cells of ``record`` in the places they were withheld from."""
    versions = {engine["name"]: engine["version"] for engine in matrix["engines"]}
    saved = {_place(cell): cell for cell in record["cells"]}
    missing = saved.keys() - {_place(cell) for cell in matrix["cells"]}
    if missing:
        raise UsageError(f"{path}: the matrix has no cell {' / '.join(sorted(missing)[0])}")
    for engine, _scenario, _tier in saved:
        recorded = record.get("engine_version", versions[engine])
        if recorded != versions[engine]:
            raise UsageError(f"{path}: recorded with {engine} {recorded}, the matrix has {versions[engine]}")
    return {**matrix, "cells": [saved.get(_place(cell), cell) for cell in matrix["cells"]]}


def restore(evidence_dir: Path, records: Sequence[Path]) -> list[Path]:
    """Write each saved record into ``evidence_dir``. Returns the files written."""
    written = []
    for path in records:
        record = json.loads(path.read_text(encoding="utf-8"))
        if "cells" in record:
            target = evidence_dir / SINGLE_DOCUMENTS["matrix"]
            document = _with_cells(read_document(target, "matrix"), record, path)
        else:
            document = read_document(path, "playback")
            target = evidence_dir / PLAYBACK_DIR / f"{document['engine']}-{document['scenario']}.json"
        written.append(write_document(target, document))
    return written
