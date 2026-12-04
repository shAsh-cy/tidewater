"""Raw benchmark output: gzip-compressed JSON lines under ``evidence/raw/`` with a size cap.

The first line is a header: the suite, the number of runs, when it started, the load
average at that moment and how long the suite took. Every other line is one measurement
with the load average when it was taken. When the compressed file would exceed the cap
the newest records are dropped and the header says so.
"""

from __future__ import annotations

import gzip
import io
import json
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from bench.machine import load_average
from tidewater.core.errors import UsageError
from tidewater.report.budget import RAW_FILE_BUDGET_BYTES

RAW_FORMAT_VERSION = 1


def _compress(lines: list[str]) -> bytes:
    buffer = io.BytesIO()
    with gzip.GzipFile(fileobj=buffer, mode="wb", mtime=0) as stream:
        stream.write(("\n".join(lines) + "\n").encode())
    return buffer.getvalue()


def _line(value: dict[str, Any]) -> str:
    return json.dumps(value, sort_keys=True, separators=(",", ":"))


@dataclass
class RawLog:
    """Collects the raw records of one suite and writes them as one capped file."""

    suite: str
    runs: int
    quick: bool
    started_at: str
    started_load: list[float] = field(default_factory=load_average)
    records: list[dict[str, Any]] = field(default_factory=list)

    def add(self, name: str, run: int, **values: Any) -> None:
        """Record one measurement. ``run`` is the 0-based run number."""
        self.records.append({"name": name, "run": run, "load_1m": load_average()[0], **values})

    def header(self, duration_s: float, written: int) -> dict[str, Any]:
        return {
            "format": RAW_FORMAT_VERSION,
            "suite": self.suite,
            "runs": self.runs,
            "quick": self.quick,
            "started_at": self.started_at,
            "load_average": self.started_load,
            "duration_s": round(duration_s, 2),
            "records_total": len(self.records),
            "records_written": written,
            "truncated": written < len(self.records),
        }

    def encode(self, duration_s: float, max_bytes: int = RAW_FILE_BUDGET_BYTES) -> bytes:
        """The file content, with as many of the oldest records as fit under ``max_bytes``."""
        lines = [_line(record) for record in self.records]
        low, high = 0, len(lines)
        while low < high:
            middle = (low + high + 1) // 2
            if len(_compress([_line(self.header(duration_s, middle)), *lines[:middle]])) <= max_bytes:
                low = middle
            else:
                high = middle - 1
        payload = _compress([_line(self.header(duration_s, low)), *lines[:low]])
        if len(payload) > max_bytes:
            raise UsageError(f"size cap of {max_bytes} bytes is too small for the raw header")
        return payload

    def write(self, directory: Path, duration_s: float, max_bytes: int = RAW_FILE_BUDGET_BYTES) -> Path:
        directory.mkdir(parents=True, exist_ok=True)
        path = directory / f"{self.suite}.jsonl.gz"
        path.write_bytes(self.encode(duration_s, max_bytes))
        return path
