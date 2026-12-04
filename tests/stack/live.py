"""The real local stack for engine-tier tests, on free ports in a temporary directory."""

from __future__ import annotations

from collections.abc import Iterator
from contextlib import contextmanager
from dataclasses import dataclass
from pathlib import Path

import pytest

from tidewater.meter.meter import RequestMeter
from tidewater.stack.config import BinariesMissingError, StackConfig, find_binaries
from tidewater.stack.stack import Stack
from tidewater.store.clock import SystemClock


@dataclass(frozen=True)
class Live:
    stack: Stack
    meter: RequestMeter
    root: Path


def service_pids(root: Path) -> list[int]:
    return [int(path.read_text().split()[0]) for path in (root / "run").glob("*.pid")]


def process_exists(pid: int) -> bool:
    try:
        state = Path(f"/proc/{pid}/stat").read_text().rpartition(")")[2].split()[0]
    except OSError:
        return False
    return state != "Z"


@contextmanager
def live_stack(directory: Path) -> Iterator[Live]:
    """Bring the stack up, hand it out, and prove that ``down`` leaves no process behind."""
    try:
        binaries = find_binaries()
    except BinariesMissingError as exc:
        pytest.skip(f"stack binaries not installed: {', '.join(exc.missing)}")
    meter = RequestMeter()
    root = directory / "stack"
    stack = Stack(StackConfig(state_root=root, tie_to_parent=True), meter, SystemClock(), binaries=binaries)
    pids: list[int] = []
    try:
        stack.up()
        pids = service_pids(root)
        yield Live(stack, meter, root)
    finally:
        stack.down()
    assert len(pids) == 3
    assert not any(process_exists(pid) for pid in pids)
    assert service_pids(root) == []
