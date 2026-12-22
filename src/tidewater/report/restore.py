"""Put saved full records back into the evidence once their finding is public (docs/PUBLISHING.md).

A record is what ``write_document`` kept: the cell of a matrix, or a playback. It goes only to
the place it was withheld from: the matrix of the same run, still without the result. Every
record is checked, by the writer's rule too, before the first file is written.
"""

from __future__ import annotations

import json
from collections.abc import Mapping, Sequence
from pathlib import Path
from typing import Any

from tidewater.core.errors import UsageError
from tidewater.report.disclosure import PENDING
from tidewater.report.documents import (
    PLAYBACK_DIR,
    SINGLE_DOCUMENTS,
    Document,
    publishable,
    read_document,
    write_document,
)

Place = tuple[str, str, str]
"""Engine, scenario and tier."""
RUN_AGAIN = "keep the newer result, or run the engine again (make engines)"


def _place(cell: Mapping[str, Any]) -> Place:
    return cell["engine"], cell["scenario"], cell["tier"]


def _read(path: Path) -> Document:
    """The record: a playback, or a mapping with ``cells`` that each name their place."""
    try:
        record = json.loads(path.read_text(encoding="utf-8"))
        if "cells" not in record:
            return read_document(path, "playback")
        for cell in record["cells"]:
            _place(cell)
    except (OSError, ValueError, LookupError, TypeError) as err:
        raise UsageError(f"{path}: not a saved record: {type(err).__name__}: {err}") from err
    return dict(record)


def _check_run(path: Path, record: Mapping[str, Any], matrix: Mapping[str, Any]) -> None:
    """Refuse a record that is not of the run the matrix was written by."""
    saved, published = record.get("generated_at"), matrix.get("generated_at")
    if saved == published:
        return
    if saved is None or published is None:
        raise UsageError(
            f"{path}: generated_at is {saved} in the record and {published} in the matrix, so nothing shows that they "
            "are of one run. If they are, write the time of the matrix into the record; if not, run the engine again "
            "(make engines)"
        )
    newer = "matrix" if published > saved else "record"
    raise UsageError(
        f"{path}: the {newer} is of a newer run: the record is of {saved}, the matrix of {published}; {RUN_AGAIN}"
    )


def _check_version(path: Path, engine: str, record: Mapping[str, Any], matrix: Mapping[str, Any]) -> None:
    versions = {one["name"]: one["version"] for one in matrix["engines"]}
    if "engine_version" not in record:
        raise UsageError(f"{path}: the record does not say its engine_version; add the version of the run it is of")
    if record["engine_version"] != versions.get(engine):
        recorded = f"recorded with {engine} {record['engine_version']}"
        raise UsageError(f"{path}: {recorded}, the matrix has {versions.get(engine)}")


def _restored_matrix(matrix: Document, records: Mapping[Path, Document]) -> Document:
    """The matrix with every saved cell in the place it was withheld from."""
    cells = {_place(cell): cell for cell in matrix["cells"]}
    filled: set[Place] = set()
    for path, record in records.items():
        for cell in record["cells"]:
            place = _place(cell)
            told = " / ".join(place)
            if place in filled:
                raise UsageError(f"{path}: a second record of {told}; name one")
            if place not in cells:
                raise UsageError(f"{path}: the matrix has no cell {told}")
            _check_version(path, cell["engine"], record, matrix)
            _check_run(path, record, matrix)
            if cells[place].get("disclosure") != PENDING:
                status = cells[place]["status"]
                raise UsageError(f"{path}: the matrix already has the result {status} for {told}; {RUN_AGAIN}")
            filled.add(place)
            cells[place] = cell
    return {**matrix, "cells": list(cells.values())}


def _check_playback(path: Path, run: Document, matrix: Mapping[str, Any], target: Path) -> None:
    """A playback belongs beside the cell that shows its violation, and replaces no other."""
    _check_version(path, run["engine"], run, matrix)
    shown = {
        cell.get("invariant")
        for cell in matrix["cells"]
        if (cell["engine"], cell["scenario"]) == (run["engine"], run["scenario"])
        and cell["tier"] == run.get("tier", cell["tier"])
        and cell.get("disclosure") != PENDING
    }
    violated = (run.get("violation") or {}).get("invariant")
    if violated is None or violated not in shown:
        raise UsageError(
            f"{path}: the matrix has no result that this playback shows; name the cell record of the same run with it"
        )
    if target.exists():
        raise UsageError(f"{path}: {target} is already there; {RUN_AGAIN}")


def restore(evidence_dir: Path, records: Sequence[Path]) -> list[Path]:
    """Write the saved records into ``evidence_dir``. Returns the files written."""
    if not records:
        return []
    read = {path: _read(path) for path in records}
    matrix_path = evidence_dir / SINGLE_DOCUMENTS["matrix"]
    cells = {path: record for path, record in read.items() if "cells" in record}
    matrix = _restored_matrix(read_document(matrix_path, "matrix"), cells)
    documents = {matrix_path: matrix} if cells else {}
    for path, run in read.items():
        if path not in cells:
            target = evidence_dir / PLAYBACK_DIR / f"{run['engine']}-{run['scenario']}.json"
            if target in documents:
                raise UsageError(f"{path}: a second playback of {run['engine']} / {run['scenario']}; name one")
            _check_playback(path, run, matrix, target)
            documents[target] = run
    for target, document in documents.items():
        publishable(target, document)
    return [write_document(target, document) for target, document in documents.items()]
