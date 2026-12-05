"""Writing harness results under an evidence directory, shared by check, mutants and soak."""

from __future__ import annotations

import json
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from tidewater.core.protocols import Clock


def timestamp(clock: Clock) -> str:
    return datetime.fromtimestamp(clock.now_ms() / 1000, tz=UTC).strftime("%Y-%m-%dT%H:%M:%SZ")


def write_document(path: Path, document: dict[str, Any]) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(document, indent=1) + "\n", encoding="utf-8")
    return path
