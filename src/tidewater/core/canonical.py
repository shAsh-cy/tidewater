"""The two encodings whose bytes must not depend on where or when they are written."""

from __future__ import annotations

import gzip
import io
import json
from typing import Any


def canonical_json(value: Any) -> str:
    """Canonical JSON: sorted keys, no insignificant whitespace, UTF-8."""
    return json.dumps(value, sort_keys=True, separators=(",", ":"), ensure_ascii=False)


def gzip_reproducible(text: str) -> bytes:
    """``text`` as UTF-8, gzip-compressed without a modification time in the header."""
    buffer = io.BytesIO()
    with gzip.GzipFile(fileobj=buffer, mode="wb", mtime=0) as stream:
        stream.write(text.encode())
    return buffer.getvalue()
