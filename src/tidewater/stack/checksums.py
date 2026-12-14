"""Checking downloaded archives against the recorded SHA-256 values (``tools/checksums.txt``).

Each line of the file is ``<sha256>  <file name>  <source url>``. ``tidewater doctor`` looks
for every recorded file by name in the download directories and compares the hash. A file
it cannot find is reported as not checked: an installed binary that was unpacked from an
archive cannot be compared with the archive's hash, and saying "ok" for it would be a claim
without evidence. A line that is neither a comment nor a valid entry is reported as not
checked too, with its line number: a mistyped hash must not make its archive vanish from
the report.
"""

from __future__ import annotations

import hashlib
from collections.abc import Sequence
from dataclasses import dataclass
from enum import StrEnum
from pathlib import Path

from tidewater.core.units import MIB

_HEX_DIGITS = 64
_MIN_FIELDS = 2
_CHUNK = MIB


class Status(StrEnum):
    """What the comparison found. The value is the word ``tidewater doctor`` prints."""

    OK = "ok"
    MISMATCH = "MISMATCH"
    NOT_CHECKED = "not checked"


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
    status: Status
    detail: str

    def line(self) -> str:
        return f"checksum {self.name}: {self.status}: {self.detail}"


def parse_line(number: int, line: str) -> Recorded | Checked | None:
    """One line of the file: an entry, a "not checked" result for a malformed line, None for none.

    Blank lines and lines that start with ``#`` hold nothing. Any other line must start with a
    SHA-256 in hexadecimal followed by a file name.
    """
    parts = line.split()
    if not parts or line.startswith("#"):
        return None
    digest = parts[0].lower()
    valid = len(digest) == _HEX_DIGITS and all(character in "0123456789abcdef" for character in digest)
    if len(parts) < _MIN_FIELDS or not valid:
        name = Path(parts[1]).name if len(parts) >= _MIN_FIELDS else f"line {number}"
        return Checked(name, Status.NOT_CHECKED, f"line {number} is not a SHA-256 entry")
    url = parts[_MIN_FIELDS] if len(parts) > _MIN_FIELDS else ""
    return Recorded(digest, Path(parts[1]).name, url)


def parse_checksums(text: str) -> list[Recorded | Checked]:
    """Every entry of the file in order, with a "not checked" result in place of a malformed line."""
    parsed = (parse_line(number, line) for number, line in enumerate(text.splitlines(), start=1))
    return [entry for entry in parsed if entry is not None]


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
            return Checked(recorded.name, Status.NOT_CHECKED, f"cannot read {path}: {err}")
        if found == recorded.sha256:
            return Checked(recorded.name, Status.OK, f"{path} matches the recorded SHA-256")
        return Checked(recorded.name, Status.MISMATCH, f"{path} has SHA-256 {found}, recorded is {recorded.sha256}")
    looked = ", ".join(str(directory) for directory in directories) or "no directory"
    return Checked(recorded.name, Status.NOT_CHECKED, f"the file was not found in {looked}")


def check_all(checksums_file: Path | None, directories: Sequence[Path]) -> list[Checked]:
    """One result per line that holds something, or a single "not checked" result when there is none."""
    if checksums_file is None or not checksums_file.is_file():
        where = str(checksums_file) if checksums_file is not None else "tools/checksums.txt"
        return [Checked("downloads", Status.NOT_CHECKED, f"{where} was not found; pass --checksums")]
    entries = parse_checksums(checksums_file.read_text(encoding="utf-8"))
    if not entries:
        return [Checked("downloads", Status.NOT_CHECKED, f"{checksums_file} records no file")]
    return [check_one(entry, directories) if isinstance(entry, Recorded) else entry for entry in entries]
