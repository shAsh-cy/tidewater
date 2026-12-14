"""Hash-chained audit log of destructive actions (plan section 12).

One JSON object per line. Every line holds, under ``prev``, the SHA-256 of the line before
it and, under ``seq``, its position in the table's chain, counted from 1. A changed, removed
or reordered line breaks the chain from that point on. The first line of a table's log holds
``GENESIS``. When the active file passes the size cap it is renamed to a numbered segment;
the next line starts a new file and, like every line, holds the hash of the line before it,
which is the last line of the segment.

The chain has no key. It shows accidental damage and edits made without recomputing the
hashes. Somebody who can write the file can recompute them, cut the newest lines or remove
the file. What makes that visible is the head (the last line's ``seq`` and hash) kept
somewhere else: ``tidewater apply`` prints it at the end of a run, and ``tidewater doctor
--verify-audit`` prints it again for comparison. docs/THREAT_MODEL.md has the full list.
"""

from __future__ import annotations

import hashlib
import itertools
import json
import os
import re
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Protocol

from tidewater.core.canonical import canonical_json
from tidewater.core.units import MIB

GENESIS = "0" * 64
DEFAULT_MAX_BYTES = 16 * MIB
ACTION_DELETE_OBJECT = "delete-object"
ACTION_REMOVE_SNAPSHOT = "remove-snapshot"
ACTION_REMOVE_REF = "remove-ref"
ACTION_REMOVE_ENTRY = "remove-manifest-entry"

_SAFE_NAME = re.compile(r"[^A-Za-z0-9._-]")
_SEGMENT = re.compile(r"\.(\d{6})\.jsonl$")
_SEGMENT_END = re.compile(r"\.\d{6}$")


@dataclass(frozen=True, slots=True)
class AuditRecord:
    """One destructive action: a deleted object or a removal from table metadata."""

    ts_ms: int
    run_id: str
    action: str
    target: str
    detail: Mapping[str, Any] = field(default_factory=dict)


class AuditLog(Protocol):
    def append(self, table: str, records: Sequence[AuditRecord]) -> None:
        """Append the records to the table's chain, in order, durably."""
        ...


def line_hash(line: str) -> str:
    return hashlib.sha256(line.encode()).hexdigest()


@dataclass(frozen=True, slots=True)
class Head:
    """The newest line of a chain: how many lines the chain has had, and that line's hash."""

    seq: int = 0
    sha256: str = GENESIS


def head_after(line: str) -> Head:
    """The head once ``line`` is the newest line. A line from before ``seq`` existed counts as 0."""
    try:
        seq = json.loads(line).get("seq", 0)
    except (ValueError, AttributeError):
        seq = 0
    return Head(seq if isinstance(seq, int) and not isinstance(seq, bool) else 0, line_hash(line))


def chained_line(previous_hash: str, table: str, record: AuditRecord, seq: int = 1) -> str:
    """The canonical JSON line for ``record`` that follows a line with ``previous_hash``."""
    return canonical_json(
        {
            "prev": previous_hash,
            "seq": seq,
            "table": table,
            "ts_ms": record.ts_ms,
            "run_id": record.run_id,
            "action": record.action,
            "target": record.target,
            "detail": dict(record.detail),
        }
    )


def chain(head: Head, table: str, records: Sequence[AuditRecord]) -> list[str]:
    """The lines for ``records`` that continue a chain whose newest line is ``head``."""
    lines: list[str] = []
    for record in records:
        line = chained_line(head.sha256, table, record, head.seq + 1)
        lines.append(line)
        head = Head(head.seq + 1, line_hash(line))
    return lines


class MemoryAuditLog:
    """The chain kept in memory, for tests and for callers that keep no audit directory."""

    def __init__(self) -> None:
        self._lines: dict[str, list[str]] = {}

    def append(self, table: str, records: Sequence[AuditRecord]) -> None:
        lines = self._lines.setdefault(table, [])
        lines.extend(chain(self.head(table), table, records))

    def head(self, table: str) -> Head:
        lines = self._lines.get(table, [])
        return head_after(lines[-1]) if lines else Head()

    def lines(self, table: str) -> list[str]:
        return list(self._lines.get(table, []))


def file_stem(table: str) -> str:
    """A file name for the table: its identifier when that is safe, else a cleaned form plus a hash.

    An identifier that ends like a segment number (``db.t.000001``) is not safe: its file
    would be read as a rolled-over segment of ``db.t``.
    """
    if table and not _SAFE_NAME.search(table) and not table.startswith(".") and not _SEGMENT_END.search(table):
        return table
    return f"{_SAFE_NAME.sub('_', table).lstrip('.')}-{hashlib.sha256(table.encode()).hexdigest()[:12]}"


def active_file(directory: Path, table: str) -> Path:
    return directory / f"{file_stem(table)}.jsonl"


def segment_files(directory: Path, table: str) -> list[Path]:
    """Rolled-over segments of the table's log, oldest first."""
    stem = file_stem(table)
    found: list[tuple[int, Path]] = []
    for path in directory.glob(f"{stem}.*.jsonl"):
        match = _SEGMENT.search(path.name)
        if match is not None and path.name == f"{stem}.{match.group(1)}.jsonl":
            found.append((int(match.group(1)), path))
    return [path for _number, path in sorted(found)]


def _segment_number(path: Path) -> int:
    match = _SEGMENT.search(path.name)
    return int(match.group(1)) if match is not None else 0


def _last_line(path: Path) -> str | None:
    if not path.is_file():
        return None
    lines = path.read_text(encoding="utf-8").splitlines()
    return lines[-1] if lines else None


class FileAuditLog:
    """One chain per table under ``directory``. One process writes a table's log at a time."""

    def __init__(self, directory: Path, max_bytes: int = DEFAULT_MAX_BYTES) -> None:
        self._directory = directory
        self._max_bytes = max_bytes

    def append(self, table: str, records: Sequence[AuditRecord]) -> None:
        if not records:
            return
        self._directory.mkdir(parents=True, exist_ok=True)
        active = active_file(self._directory, table)
        for line in chain(self.head(table), table, records):
            if needs_rollover(active.stat().st_size if active.is_file() else 0, len(line) + 1, self._max_bytes):
                self._roll(table, active)
            with active.open("a", encoding="utf-8") as handle:
                handle.write(line + "\n")
                handle.flush()
                os.fsync(handle.fileno())

    def head(self, table: str) -> Head:
        """The newest line of the table's log, wherever it is."""
        return head(self._directory, table)

    def _roll(self, table: str, active: Path) -> None:
        segments = segment_files(self._directory, table)
        number = _segment_number(segments[-1]) + 1 if segments else 1
        active.rename(self._directory / f"{file_stem(table)}.{number:06d}.jsonl")


def head(directory: Path, table: str) -> Head:
    """The newest line of the table's log under ``directory``; ``Head()`` for a log without lines."""
    for path in (active_file(directory, table), *reversed(segment_files(directory, table))):
        last = _last_line(path)
        if last is not None:
            return head_after(last)
    return Head()


def needs_rollover(current_bytes: int, incoming_bytes: int, max_bytes: int) -> bool:
    """Roll before a line that would take a file with content past the cap."""
    return current_bytes > 0 and current_bytes + incoming_bytes > max_bytes


def tables_in(directory: Path) -> list[str]:
    """File stems of every table log in the directory."""
    if not directory.is_dir():
        return []
    stems = {_SEGMENT.sub("", path.name).removesuffix(".jsonl") for path in directory.glob("*.jsonl")}
    return sorted(stems)


@dataclass(slots=True)
class _Expected:
    """What the next line of a chain must hold. None means: taken as found."""

    prev: str | None
    seq: int | None
    stem: str
    seq_seen: bool = False


def verify(directory: Path, table: str) -> list[str]:
    """Problems in the table's chain, in file and line order. Empty when the chain is intact.

    Checked per line: valid canonical JSON, ``prev`` equal to the hash of the line before,
    ``seq`` one more than the line before, and ``table`` naming this log. The oldest file
    present may be a later segment when earlier ones were archived away; its first line is
    then taken on trust. Segment 1, or the active file alone, must start at GENESIS with
    ``seq`` 1. Lines written before ``seq`` existed carry none and are accepted until the
    first line that has one.

    Not detected here: a chain rewritten with recomputed hashes, removed newest lines, a
    removed log. Compare ``head`` with the head printed when the run ended.
    """
    segments = segment_files(directory, table)
    files = [*segments, active_file(directory, table)]
    problems: list[str] = []
    numbers = [_segment_number(path) for path in segments]
    problems.extend(
        f"{table}: segment {missing:06d} is missing"
        for previous, current in itertools.pairwise(numbers)
        for missing in range(previous + 1, current)
    )
    from_start = not segments or numbers[0] == 1
    expected = _Expected(GENESIS if from_start else None, 1 if from_start else None, file_stem(table))
    for path in files:
        if not path.is_file():
            continue
        for number, line in enumerate(path.read_text(encoding="utf-8").splitlines(), start=1):
            problems.extend(f"{path.name}:{number}: {problem}" for problem in _line_problems(line, expected))
            expected.prev = line_hash(line)
    return problems


def _line_problems(line: str, expected: _Expected) -> list[str]:
    """Problems of one line. Moves ``expected.seq`` on to what the next line must hold."""
    try:
        record = json.loads(line)
    except ValueError:
        return ["not valid JSON"]
    if not isinstance(record, dict) or "prev" not in record:
        return ["no prev field"]
    problems: list[str] = []
    if canonical_json(record) != line:
        problems.append("not in canonical form")
    if expected.prev is not None and record["prev"] != expected.prev:
        problems.append("prev does not match the hash of the line before")
    if file_stem(str(record.get("table", ""))) != expected.stem:
        problems.append(f"the line belongs to the log of table {record.get('table')!r}")
    problems.extend(_seq_problems(record, expected))
    return problems


def _seq_problems(record: dict[str, Any], expected: _Expected) -> list[str]:
    seq = record.get("seq")
    wanted = expected.seq
    if seq is None:
        expected.seq = None
        return ["no seq field after a line that has one"] if expected.seq_seen else []
    expected.seq_seen = True
    if not isinstance(seq, int) or isinstance(seq, bool):
        expected.seq = None
        return ["seq is not a number"]
    expected.seq = seq + 1
    if wanted is not None and seq != wanted:
        return [f"seq {seq} does not follow: expected {wanted}"]
    return []
