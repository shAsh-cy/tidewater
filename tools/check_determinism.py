"""Fail when model-tier code reads the wall clock or draws randomness on its own (docs/adr/0092).

Inside the scanned paths every time, identifier and random draw must come from the injected
``Clock`` and ``IdSource``. This script parses each file and reports every reference to a
banned name, however it was imported: ``time.time()``, ``from time import time``,
``import datetime as dt; dt.datetime.now``, ``default_factory=uuid.uuid4``. A reference is
accepted only when ``tools/determinism_allowlist.txt`` lists it with a reason.

Allow-list lines read ``<path>::<name>  # <reason>``. An entry without a reason and an entry
that matches nothing both fail the check.
"""

from __future__ import annotations

import ast
import sys
from collections.abc import Iterable, Iterator, Sequence
from dataclasses import dataclass
from pathlib import Path

SCANNED = (
    "src/tidewater/harness",
    "src/tidewater/core",
    "src/tidewater/store",
)
# The S3 store is engine tier only: it talks to a real service and has no virtual clock.
NOT_MODEL_TIER = ("src/tidewater/store/s3.py",)
ALLOWLIST = Path("tools/determinism_allowlist.txt")

BANNED = frozenset(
    {
        "time.time",
        "time.time_ns",
        "time.monotonic",
        "time.monotonic_ns",
        "datetime.datetime.now",
        "datetime.datetime.utcnow",
        "datetime.datetime.today",
        "datetime.date.today",
        "uuid.uuid1",
        "uuid.uuid4",
        "os.urandom",
        # A path or a number that differs from run to run. A model-tier location must not
        # carry it: it would change stored bytes and published figures (docs/adr/0097).
        "os.getpid",
        "tempfile.mkdtemp",
        "tempfile.mkstemp",
        "tempfile.gettempdir",
        "tempfile.TemporaryDirectory",
        "tempfile.NamedTemporaryFile",
    }
)
# Every name of these modules draws from a shared or an operating-system source, except a
# generator the caller seeds itself.
BANNED_MODULES = frozenset({"random", "secrets"})
SEEDABLE = frozenset({"random.Random"})
WATCHED_MODULES = frozenset({"time", "datetime", "uuid", "os", "random", "secrets", "tempfile"})


@dataclass(frozen=True, slots=True)
class Finding:
    path: str
    line: int
    name: str

    def __str__(self) -> str:
        return f"{self.path}:{self.line}: {self.name}"


def is_banned(name: str) -> bool:
    if name in SEEDABLE:
        return False
    head, _, rest = name.partition(".")
    return name in BANNED or (head in BANNED_MODULES and bool(rest))


class _Names(ast.NodeVisitor):
    """Resolve every name and attribute chain of one module to what it was imported as."""

    def __init__(self) -> None:
        self.bound: dict[str, str] = {}
        self.found: list[tuple[int, str]] = []

    def visit_Import(self, node: ast.Import) -> None:
        for alias in node.names:
            root = alias.name.split(".")[0]
            if root in WATCHED_MODULES:
                self.bound[alias.asname or root] = alias.name if alias.asname else root

    def visit_ImportFrom(self, node: ast.ImportFrom) -> None:
        if node.level or node.module is None or node.module.split(".")[0] not in WATCHED_MODULES:
            return
        for alias in node.names:
            qualified = f"{node.module}.{alias.name}"
            self.bound[alias.asname or alias.name] = qualified
            if is_banned(qualified):
                self.found.append((node.lineno, qualified))

    def visit_Attribute(self, node: ast.Attribute) -> None:
        qualified = self._qualified(node)
        if qualified is None:
            self.generic_visit(node)
        elif is_banned(qualified):
            self.found.append((node.lineno, qualified))

    def visit_Name(self, node: ast.Name) -> None:
        qualified = self.bound.get(node.id)
        if isinstance(node.ctx, ast.Load) and qualified is not None and is_banned(qualified):
            self.found.append((node.lineno, qualified))

    def _qualified(self, node: ast.expr) -> str | None:
        parts: list[str] = []
        while isinstance(node, ast.Attribute):
            parts.append(node.attr)
            node = node.value
        if not isinstance(node, ast.Name) or node.id not in self.bound:
            return None
        return ".".join([self.bound[node.id], *reversed(parts)])


def findings_in(source: str, path: str) -> list[Finding]:
    """Every reference to a banned name in ``source``."""
    names = _Names()
    names.visit(ast.parse(source, filename=path))
    return [Finding(path, line, name) for line, name in sorted(set(names.found))]


def scanned_files(root: Path) -> Iterator[Path]:
    for directory in SCANNED:
        for path in sorted((root / directory).rglob("*.py")):
            if path.relative_to(root).as_posix() not in NOT_MODEL_TIER:
                yield path


def read_allowlist(text: str) -> tuple[dict[tuple[str, str], str], list[str]]:
    """The allowed (path, name) pairs with their reasons, and the lines that are malformed."""
    allowed: dict[tuple[str, str], str] = {}
    problems: list[str] = []
    for number, raw in enumerate(text.splitlines(), start=1):
        line = raw.strip()
        if not line or line.startswith("#"):
            continue
        entry, _, reason = line.partition("#")
        path, separator, name = entry.strip().partition("::")
        if not separator or not path or not name:
            problems.append(f"allow-list line {number}: expected <path>::<name>  # <reason>")
        elif not reason.strip():
            problems.append(f"allow-list line {number}: {path}::{name} has no reason")
        else:
            allowed[(path, name)] = reason.strip()
    return allowed, problems


def check(findings: Iterable[Finding], allowlist_text: str) -> list[str]:
    """The lines to report: references that are not allowed, and allow-list entries that are
    malformed or match nothing."""
    allowed, problems = read_allowlist(allowlist_text)
    used: set[tuple[str, str]] = set()
    for finding in findings:
        key = (finding.path, finding.name)
        if key in allowed:
            used.add(key)
        else:
            problems.append(f"{finding}: not from the injected Clock or IdSource")
    problems.extend(
        f"allow-list entry {path}::{name} matches nothing; remove it" for path, name in sorted(set(allowed) - used)
    )
    return problems


def main(argv: Sequence[str] = ()) -> int:
    root = Path(argv[0]) if argv else Path()
    findings: list[Finding] = []
    count = 0
    for path in scanned_files(root):
        count += 1
        relative = path.relative_to(root).as_posix()
        findings.extend(findings_in(path.read_text(encoding="utf-8"), relative))
    allowlist = root / ALLOWLIST
    problems = check(findings, allowlist.read_text(encoding="utf-8") if allowlist.exists() else "")
    for problem in problems:
        print(problem)
    if not problems:
        print(f"determinism: {count} files, {len(findings)} allowed reference(s)")
    return 1 if problems else 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
