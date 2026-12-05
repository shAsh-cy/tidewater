"""Checking downloaded archives against the recorded SHA-256 values (``tools/checksums.txt``).

Each line of the file is ``<sha256>  <file name>  <source url>``. ``tidewater doctor`` looks
for every recorded file by name in the download directories and compares the hash. A file
it cannot find is reported as not checked: an installed binary that was unpacked from an
archive cannot be compared with the archive's hash, and saying "ok" for it would be a claim
without evidence.
"""

from __future__ import annotations

import hashlib
from collections.abc import Sequence
from dataclasses import dataclass
from pathlib import Path

STATUS_OK = "ok"
STATUS_MISMATCH = "MISMATCH"
STATUS_NOT_CHECKED = "not checked"
_HEX_DIGITS = 64
_MIN_FIELDS = 2
_CHUNK = 1024 * 1024


@dataclass(frozen=True, slots=True)
class Recorded:
    """One line of the checksums file."""

    sha256: str
    name: str
    url: str


@dataclass(frozen=True, slots=True)
class Checked:
    """The result for one recorded file."""

    name: str
    status: str
    detail: str

    def line(self) -> str:
        return f"checksum {self.name}: {self.status}: {self.detail}"


def parse_checksums(text: str) -> list[Recorded]:
    """The recorded files. Comment lines, blank lines and lines without a valid hash are skipped."""
    recorded: list[Recorded] = []
    for line in text.splitlines():
        parts = line.split()
        if line.startswith("#") or len(parts) < _MIN_FIELDS:
            continue
        digest = parts[0].lower()
        if len(digest) == _HEX_DIGITS and all(character in "0123456789abcdef" for character in digest):
            url = parts[_MIN_FIELDS] if len(parts) > _MIN_FIELDS else ""
            recorded.append(Recorded(digest, Path(parts[1]).name, url))
    return recorded


def file_sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        while chunk := handle.read(_CHUNK):
            digest.update(chunk)
    return digest.hexdigest()


def default_checksums_file() -> Path | None:
    """``tools/checksums.txt`` of the source checkout this package runs from, if there is one."""
    candidate = Path(__file__).resolve().parents[3] / "tools" / "checksums.txt"
    return candidate if candidate.is_file() else None


def default_download_directories(home: Path | None = None) -> list[Path]:
    base = home if home is not None else Path.home()
    return [base / ".local" / "opt", base / ".cache" / "tidewater" / "downloads", base / "Downloads"]


def check_one(recorded: Recorded, directories: Sequence[Path]) -> Checked:
    for directory in directories:
        path = directory / recorded.name
        if not path.is_file():
            continue
        try:
            found = file_sha256(path)
        except OSError as err:
            return Checked(recorded.name, STATUS_NOT_CHECKED, f"cannot read {path}: {err}")
        if found == recorded.sha256:
            return Checked(recorded.name, STATUS_OK, f"{path} matches the recorded SHA-256")
        return Checked(recorded.name, STATUS_MISMATCH, f"{path} has SHA-256 {found}, recorded is {recorded.sha256}")
    looked = ", ".join(str(directory) for directory in directories) or "no directory"
    return Checked(recorded.name, STATUS_NOT_CHECKED, f"the file was not found in {looked}")


def check_all(checksums_file: Path | None, directories: Sequence[Path]) -> list[Checked]:
    """One result per recorded file, or a single "not checked" result when there is no file to read."""
    if checksums_file is None or not checksums_file.is_file():
        where = str(checksums_file) if checksums_file is not None else "tools/checksums.txt"
        return [Checked("downloads", STATUS_NOT_CHECKED, f"{where} was not found; pass --checksums")]
    recorded = parse_checksums(checksums_file.read_text(encoding="utf-8"))
    if not recorded:
        return [Checked("downloads", STATUS_NOT_CHECKED, f"{checksums_file} records no file")]
    return [check_one(entry, directories) for entry in recorded]
