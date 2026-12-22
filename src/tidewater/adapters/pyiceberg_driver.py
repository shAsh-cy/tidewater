"""Driver executed by the dedicated PyIceberg environment. Not imported by Tidewater.

It serves requests until its stdin ends: one JSON object per line in, one JSON object per
line out. A request is ``{"op": ..., "table": ..., "catalog_name": ..., "properties": {...},
"options": {...}}``, so no secret is on the command line. An answer is ``{"status": ...,
"detail": ..., "snapshot_ids": [...], "version": ...}``. It uses only the standard library
and PyIceberg, so it runs in an environment where Tidewater is not installed. One process
serves every request of one engine object (docs/adr/0111): starting Python and importing
PyIceberg costs seconds, and a request is a fresh ``load_catalog`` and ``load_table``
either way.

An error PyIceberg raises that no recipe handles ends that request, not the driver: the
traceback goes to stderr and the answer is ``{"status": "crashed"}``, which the adapter
reports exactly as it reported a driver that exited with status 1.

PyIceberg has no compaction API. ``compact`` is the recipe users are pointed to:
``table.overwrite(table.scan().to_arrow())``. ``expire`` is
``table.maintenance.expire_snapshots().older_than(...).commit()``, which changes metadata
only and deletes no files.
"""

from __future__ import annotations

import json
import sys
import traceback
from datetime import UTC, datetime
from typing import Any

STATUS_CRASHED = "crashed"
ANOTHER_CHANGE = (
    "Added data files were found matching the filter for snapshots ",
    "Deleted data files were found matching the filter for snapshots ",
    "Data files were concurrently deleted: ",
    "Found new conflicting delete files that can apply to records matching ",
    "Cannot commit, found new delete for replace data file ",
)
"""How PyIceberg 0.12.0 begins a ``ValidationException`` that refuses a commit because of a
conflicting change. The exception has other texts. They stay an error."""


def _report(status: str, detail: str = "", snapshot_ids: list[int] | None = None) -> dict[str, Any]:
    import pyiceberg  # noqa: PLC0415 (imported late so a broken environment is reported as JSON)

    return {
        "status": status,
        "detail": detail,
        "snapshot_ids": snapshot_ids or [],
        "version": pyiceberg.__version__,
    }


def _snapshot_ids(table: Any) -> list[int]:
    return [snapshot.snapshot_id for snapshot in table.metadata.snapshots]


def _compact(table: Any) -> dict[str, Any]:
    if table.current_snapshot() is None:
        return _report("nothing-to-do", "the table has no snapshot")
    before = set(_snapshot_ids(table))
    table.overwrite(table.scan().to_arrow())
    added = [snapshot_id for snapshot_id in _snapshot_ids(table) if snapshot_id not in before]
    if not added:
        return _report("nothing-to-do", "overwrite produced no snapshot")
    return _report("committed", "table.overwrite(table.scan().to_arrow())", added)


def _expire(table: Any, options: dict[str, Any]) -> dict[str, Any]:
    cutoff_ms = options.get("older_than_timestamp_ms", options.get("older_than_ms"))
    if cutoff_ms is None:
        return _report("failed", "expire needs older_than_timestamp_ms (or the deprecated older_than_ms)")
    notes = []
    if "retain_last" in options:
        notes.append("retain_last ignored: expire_snapshots has no such setting in this PyIceberg version")
    cutoff = datetime.fromtimestamp(int(cutoff_ms) / 1000, tz=UTC)
    before = set(_snapshot_ids(table))
    table.maintenance.expire_snapshots().older_than(cutoff).commit()
    removed = sorted(before - set(_snapshot_ids(table)))
    notes.append(f"expired {len(removed)} snapshot(s); metadata only, no files deleted")
    return _report("committed" if removed else "nothing-to-do", "; ".join(notes), removed)


def run(request: dict[str, Any]) -> dict[str, Any]:
    from pyiceberg.catalog import load_catalog  # noqa: PLC0415 (see _report)
    from pyiceberg.exceptions import (  # noqa: PLC0415 (see _report)
        CommitFailedException,
        ValidationException,
    )

    op = request["op"]
    if op == "version":
        import pyiceberg.io.pyarrow  # noqa: F401, PLC0415 (loaded now so the first operation is not charged for it)

        return _report("ok")
    table = load_catalog(request["catalog_name"], **request["properties"]).load_table(request["table"])
    try:
        if op == "compact":
            return _compact(table)
        if op == "expire":
            return _expire(table, request.get("options", {}))
    except (CommitFailedException, ValidationException) as exc:
        validation = isinstance(exc, ValidationException)
        if validation and not str(exc).startswith(ANOTHER_CHANGE):
            raise
        return _report("validation" if validation else "conflict", f"{type(exc).__name__}: {exc}")
    except (ValueError, NotImplementedError) as exc:
        text = f"{type(exc).__name__}: {exc}"
        return _report("unsupported" if "support" in text.lower() else "failed", text)
    return _report("unsupported", f"PyIceberg has no API for {op}")


def answer(line: str) -> dict[str, Any]:
    """The answer to one request line. An unhandled error is that request's failure."""
    try:
        return run(json.loads(line))
    except Exception:  # noqa: BLE001 - whatever PyIceberg raised ends this request, not the driver
        traceback.print_exc()
        return {"status": STATUS_CRASHED}


def main() -> int:
    for line in sys.stdin:
        if not line.strip():
            continue
        result = answer(line)
        sys.stderr.flush()
        sys.stdout.write(json.dumps(result) + "\n")
        sys.stdout.flush()
    return 0


if __name__ == "__main__":
    sys.exit(main())
