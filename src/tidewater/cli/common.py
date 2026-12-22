"""Argument and output helpers shared by the commands."""

from __future__ import annotations

import argparse
import json
from collections.abc import Mapping, Sequence
from pathlib import Path
from typing import Any, Protocol

from tidewater.cli.wiring import DEFAULT_CATALOG
from tidewater.core.errors import UsageError
from tidewater.core.outcome import EXIT_OK, Outcome
from tidewater.core.types import OpKind


class Subparsers(Protocol):
    def add_parser(self, name: str, **_options: Any) -> argparse.ArgumentParser: ...


def add_catalog_argument(parser: argparse.ArgumentParser) -> None:
    parser.add_argument(
        "--catalog", default=DEFAULT_CATALOG, metavar="NAME", help="PyIceberg catalog name (default: default)"
    )


def add_summary_argument(parser: argparse.ArgumentParser) -> None:
    parser.add_argument("--summary", type=Path, metavar="FILE", help="write the counts of what ran as JSON")


def write_summary(path: Path | None, counts: Mapping[str, int]) -> None:
    """The counts of this run for the stamp of its gate (docs/adr/0124), when a file was asked for."""
    if path is not None:
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps(counts) + "\n", encoding="utf-8")


def parse_ops(text: str) -> tuple[OpKind, ...]:
    names = [name.strip() for name in text.split(",") if name.strip()]
    known = {op.value: op for op in OpKind}
    unknown = [name for name in names if name not in known]
    if unknown or not names:
        raise UsageError(f"--ops takes a comma-separated list of {', '.join(known)}; got {text!r}")
    return tuple(known[name] for name in names)


NOT_SETTABLE = ("unsafe_short_grace",)
"""Engine options the command line refuses: they exist for tests and are set in code only."""


def parse_settings(pairs: Sequence[str], *, only: Sequence[str] | None = None) -> dict[str, Any]:
    """``key=value`` pairs for EngineConfig; values are JSON (``true``, ``3``, ``0.5``).

    ``only`` restricts the keys that are accepted.
    """
    settings: dict[str, Any] = {}
    for pair in pairs:
        key, separator, raw = pair.partition("=")
        if not separator or not key:
            raise UsageError(f"--set takes key=value, got {pair!r}")
        if key in NOT_SETTABLE:
            raise UsageError(f"--set {key}: this option cannot be set from the command line")
        if only is not None and key not in only:
            raise UsageError(f"--set {key}: only {', '.join(only)} can be set here")
        try:
            settings[key] = json.loads(raw)
        except ValueError as err:
            raise UsageError(f"--set {key}: value is not JSON: {raw!r}") from err
    return settings


def outcome_line(outcome: Outcome) -> str:
    return f"{outcome.op.value}: {outcome.kind.value}: {outcome.reason}"


def exit_code(outcomes: Sequence[Outcome]) -> int:
    """The most severe exit code among the outcomes; codes grow with severity."""
    return max((outcome.exit_code for outcome in outcomes), default=EXIT_OK)
