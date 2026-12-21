"""Fill the gate table of ``docs/STATUS.md`` from the stamps under ``out/gates/``.

A gate is reported only when its stamp comes from a finished run on a clean tree whose code
is that of the current commit. Every other gate is "not run on the current code", so the
table can be out of date only after a later change of the code, which ``stale_gates`` finds
from the file alone (docs/adr/0124).
"""

from __future__ import annotations

import json
import re
import sys
from collections.abc import Mapping, Sequence
from pathlib import Path
from typing import Any

from run_gate import CODE, STAMPS, code_trees

from tidewater.report.tables import GATES_REGION, markdown_table, number, replace_regions

STATUS = Path("docs/STATUS.md")
NOT_RUN = "not run on the current code"
TARGET_MINUTES: Mapping[str, int] = {"check-fast": 2, "check": 12, "full": 120}
HEADERS = ("Gate", "Result", "Time", "Target", "Load average at start (1, 5, 15 min)", "Commit", "Counts")
_TREE = re.compile(r"`([^`]+)` tree `([0-9a-f]{40,64})`")
_REPORTED = re.compile(r"^\| `make ([\w-]+)` \| (?:pass|fail) \|", re.MULTILINE)


def current(stamp: Mapping[str, Any] | None, trees: Mapping[str, str]) -> bool:
    """Whether the stamp is a finished run of the code of the current commit."""
    return stamp is not None and stamp["clean"] and stamp["trees"] == trees and stamp["result"] != "interrupted"


def _time(seconds: float) -> str:
    minutes, rest = divmod(round(seconds), 60)
    return f"{minutes} min {rest} s" if minutes else f"{rest} s"


def _target(gate: str, seconds: float | None) -> str:
    minutes = TARGET_MINUTES.get(gate)
    if minutes is None:
        return "none"
    if seconds is None:
        return f"under {minutes} min"
    return f"under {minutes} min, {'met' if seconds < minutes * 60 else 'missed'}"


def _row(gate: str, stamp: Mapping[str, Any] | None, trees: Mapping[str, str]) -> list[str]:
    if stamp is None or not current(stamp, trees):
        return [f"`make {gate}`", NOT_RUN, "", _target(gate, None), "", "", ""]
    return [
        f"`make {gate}`",
        stamp["result"],
        _time(stamp["duration_s"]),
        _target(gate, stamp["duration_s"]),
        ", ".join(number(value) for value in stamp["load_average"]),
        f"`{stamp['commit'][:12]}`",
        "; ".join(f"{name}: {value:,}" for name, value in stamp.get("numbers", {}).items()),
    ]


def render(gates: Sequence[str], stamps: Mapping[str, Mapping[str, Any]], trees: Mapping[str, str]) -> str:
    table = markdown_table(HEADERS, [_row(gate, stamps.get(gate), trees) for gate in gates])
    if not any(current(stamp, trees) for stamp in stamps.values()):
        return table
    code = ", ".join(f"`{path}` tree `{trees[path]}`" for path in CODE)
    return f"{table}\n\nCode the reported gates ran on: {code}."


def stale_gates(status: str, trees: Mapping[str, str]) -> list[str]:
    """The gates the text reports although their code is not ``trees``."""
    return [] if dict(_TREE.findall(status)) == trees else _REPORTED.findall(status)


def main(gates: Sequence[str]) -> int:
    paths = (STAMPS / f"{gate}.json" for gate in gates)
    stamps = {path.stem: json.loads(path.read_text(encoding="utf-8")) for path in paths if path.is_file()}
    table = render(gates, stamps, code_trees())
    text = STATUS.read_text(encoding="utf-8")
    STATUS.write_text(replace_regions(text, lambda name: table if name == GATES_REGION else None), encoding="utf-8")
    print(f"wrote {STATUS}")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
