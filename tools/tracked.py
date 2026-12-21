"""The text of every tracked file, for the checks that search the whole repository."""

from __future__ import annotations

import gzip
import subprocess
from collections.abc import Iterator
from pathlib import Path


def tracked_texts() -> Iterator[tuple[str, str]]:
    """Name and text of each tracked file in the working tree. ``.gz`` files are unpacked, and the
    text of a binary file (a NUL byte in the content) is empty."""
    names = subprocess.run(["git", "ls-files", "-z"], check=True, capture_output=True, text=True).stdout
    for name in filter(None, names.split("\0")):
        path = Path(name)
        if not path.is_file():
            continue
        content = gzip.decompress(path.read_bytes()) if path.suffix == ".gz" else path.read_bytes()
        yield name, "" if b"\0" in content else content.decode("utf-8", errors="replace")
