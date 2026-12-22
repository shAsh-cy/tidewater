"""What holds for every test: its tier, its CPU time in the junit file, and temporary files in memory."""

from __future__ import annotations

import os
import shutil
import tempfile
from collections.abc import Iterator, Sequence
from pathlib import Path

import pytest

TIERS = ("fast", "model", "engine", "slow")
OF_THE_MODEL = "duckdb_reader"
"""The fixture every test has that runs worlds of the harness (tests/harness/conftest.py)."""
MEMORY = Path("/dev/shm")

STARTED = pytest.StashKey[float]()


def _cpu_seconds() -> float:
    """CPU time of this process and of the children it has waited for."""
    return sum(os.times()[:4])


def _is_running(pid: str) -> bool:
    return Path("/proc", pid).exists()


def keep_temporary_files_in_memory(memory: Path) -> None:
    """Point ``tempfile``, and with it ``tmp_path``, at a directory of this process below ``memory``.

    A run that ended leaves the files of its failed tests until the next run starts. A
    ``TMPDIR`` that is set stays: it is a choice, or the directory of the run an xdist worker
    belongs to.
    """
    if "TMPDIR" in os.environ or not os.access(memory, os.W_OK):
        return
    for left in memory.glob("tidewater-tests-*"):
        if not _is_running(left.name.rpartition("-")[2]):
            shutil.rmtree(left, ignore_errors=True)
    # Tests that search a document for a path of the run look for "/tmp/" too.
    own = memory / f"tidewater-tests-{os.getpid()}" / "tmp"
    own.mkdir(parents=True, exist_ok=True)
    os.environ["TMPDIR"] = tempfile.tempdir = str(own)


def pytest_configure(config: pytest.Config) -> None:
    keep_temporary_files_in_memory(MEMORY)


@pytest.hookimpl(tryfirst=True)
def pytest_collection_modifyitems(items: Sequence[pytest.Item]) -> None:
    """Give a test that names no tier its tier, before ``-m`` selects, and refuse two tiers."""
    for item in items:
        named = [tier for tier in TIERS if item.get_closest_marker(tier)]
        if len(named) > 1:
            raise pytest.UsageError(f"{item.nodeid} is in more than one tier: {', '.join(named)}")
        if not named:
            item.add_marker("model" if OF_THE_MODEL in getattr(item, "fixturenames", ()) else "fast")


@pytest.hookimpl(wrapper=True)
def pytest_runtest_protocol(item: pytest.Item) -> Iterator[None]:
    item.stash[STARTED] = _cpu_seconds()
    return (yield)


@pytest.hookimpl(wrapper=True)
def pytest_runtest_teardown(item: pytest.Item) -> Iterator[None]:
    """Record what ``tools/check_test_times.py`` judges, once the fixtures are down too."""
    try:
        return (yield)
    finally:
        tier = next(tier for tier in TIERS if item.get_closest_marker(tier))
        item.user_properties += [("tier", tier), ("cpu_s", round(_cpu_seconds() - item.stash[STARTED], 2))]
