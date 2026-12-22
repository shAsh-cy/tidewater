"""Fill the gate table of ``docs/STATUS.md`` from the stamps under ``out/gates/``.

A gate is reported only when its stamp comes from a finished run on a clean tree whose code
is that of the current commit. Every other gate is "not run on the current code", so the
table can be out of date only after a later change of the code, which ``stale_gates`` finds
from the file alone. The region ends with the stamps it was made from, in a comment, from
which ``edited`` makes the table again (docs/adr/0124).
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
_REPORTED = re.compile(r"^\| `make ([\w-]+)[^`]*` \| (?:pass|fail|skipped)\b", re.MULTILINE)
_REGION = re.compile(rf"<!-- generated:{GATES_REGION} -->\n(.*?)\n<!-- /generated:{GATES_REGION} -->", re.DOTALL)
_DATA = re.compile(r"^<!-- stamps: (.*) -->$", re.MULTILINE)
LEFT_OUT = (" skipped", " not run", " missing")
"""How the name of a count ends that is of something the gate did not run."""
RESULTS = ("pass", "fail", "skipped", "interrupted")
_REQUIRED = {"result", "commit", "trees", "clean", "load_average", "duration_s"}
_SHOWN = ("result", "commit", "duration_s", "load_average", "overrides", "skipped", "numbers", "unreadable")


def read_stamp(path: Path) -> dict[str, Any] | None:
    """The stamp, or None for a gate that left none, a damaged one or one without an end."""
    try:
        stamp = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    return stamp if isinstance(stamp, dict) and stamp.keys() >= _REQUIRED else None


def current(stamp: Mapping[str, Any] | None, trees: Mapping[str, str]) -> bool:
    """Whether the stamp is a finished run of the code of the current commit."""
    if stamp is not None and stamp["result"] not in RESULTS:
        raise ValueError(f"unknown gate result {stamp['result']!r}; known: {', '.join(RESULTS)}")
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


def _counts(stamp: Mapping[str, Any]) -> str:
    counts = [f"{name}: {value:,}" for name, value in stamp.get("numbers", {}).items()]
    return "; ".join([*counts, *(f"unreadable: {name}" for name in stamp.get("unreadable", ()))])


def _left_out(stamp: Mapping[str, Any]) -> list[str]:
    """What the gate exists to run and did not: its skipped parts, and the counts that say so."""
    counts = stamp.get("numbers", {}).items()
    return [
        *(f"without {gate} (skipped)" for gate in stamp.get("skipped", ())),
        *(f"{name}: {value:,}" for name, value in counts if value and name.endswith(LEFT_OUT)),
    ]


def _row(gate: str, stamp: Mapping[str, Any] | None) -> list[str]:
    if stamp is None:
        return [f"`make {gate}`", NOT_RUN, "", _target(gate, None), "", "", ""]
    overrides = stamp.get("overrides")
    # Only a pass of the plain gate meets or misses the target of the gate.
    judged = stamp["duration_s"] if stamp["result"] == "pass" and not overrides else None
    return [
        f"`make {gate} {overrides}`" if overrides else f"`make {gate}`",
        ", ".join([stamp["result"], *_left_out(stamp)]),
        _time(stamp["duration_s"]),
        _target(gate, judged),
        ", ".join(number(value) for value in stamp["load_average"]),
        f"`{stamp['commit'][:12]}`",
        _counts(stamp),
    ]


def render(gates: Sequence[str], stamps: Mapping[str, Mapping[str, Any]], trees: Mapping[str, str]) -> str:
    reported = {
        gate: {name: stamps[gate][name] for name in _SHOWN if name in stamps[gate]}
        for gate in gates
        if current(stamps.get(gate), trees)
    }
    return _region({"gates": list(gates), "stamps": reported, **({"trees": dict(trees)} if reported else {})})


def _region(data: Mapping[str, Any]) -> str:
    stamps = data["stamps"]
    parts = [markdown_table(HEADERS, [_row(gate, stamps.get(gate)) for gate in data["gates"]])]
    if stamps:
        code = ", ".join(f"`{path}` tree `{data['trees'][path]}`" for path in CODE)
        parts.append(f"Code the reported gates ran on: {code}.")
    return "\n\n".join([*parts, f"<!-- stamps: {json.dumps(data)} -->"])


def edited(status: str) -> bool:
    """Whether the region is not what the stamps stored in it give."""
    region = _REGION.search(status)
    data = _DATA.search(region.group(1)) if region else None
    if region is None or data is None:
        return True
    try:
        return _region(json.loads(data.group(1))) != region.group(1)
    except (ValueError, LookupError, TypeError, AttributeError):
        return True


def stale_gates(status: str, trees: Mapping[str, str]) -> list[str]:
    """The gates the text reports although their code is not ``trees``."""
    return [] if dict(_TREE.findall(status)) == trees else _REPORTED.findall(status)


def main(gates: Sequence[str]) -> int:
    read = {gate: read_stamp(STAMPS / f"{gate}.json") for gate in gates}
    stamps = {gate: stamp for gate, stamp in read.items() if stamp is not None}
    table = render(gates, stamps, code_trees())
    text = STATUS.read_text(encoding="utf-8")
    STATUS.write_text(replace_regions(text, lambda name: table if name == GATES_REGION else None), encoding="utf-8")
    print(f"wrote {STATUS}")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
