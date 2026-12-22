"""Workers end with the run that started them, however it ends (docs/adr/0140)."""

from __future__ import annotations

import contextlib
import os
import select
import signal
import subprocess
import sys
import tempfile
from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path
from typing import NoReturn

import pytest

from tidewater.harness.processes import unwound_by_sigterm, worker_processes

ANSWER_LIMIT_S = 120


def endless(started: str) -> NoReturn:
    """Leaves a file in the temporary directory, says that it runs, and never ends."""
    tempfile.mkdtemp(prefix="tidewater-check-")
    with Path(started).open("wb") as pipe:
        pipe.write(b"r")
    while True:
        signal.pause()


PARENT = f"""
import sys
from {__name__} import endless
from tidewater.harness.processes import unwound_by_sigterm, worker_processes
if __name__ == "__main__":
    with unwound_by_sigterm(), worker_processes() as start:
        pool = start(2)
        for future in [pool.submit(endless, sys.argv[1]) for _ in range(5)]:
            future.result()
"""


@contextmanager
def parent_with_two_workers(temporary: Path, started: Path) -> Iterator[subprocess.Popen[bytes]]:
    os.mkfifo(started)
    parent = subprocess.Popen(
        [sys.executable, "-c", PARENT, str(started)],
        env={**os.environ, "TMPDIR": str(temporary)},
        stderr=subprocess.PIPE,
        start_new_session=True,
    )
    try:
        with started.open("r+b", buffering=0) as runs:
            for _ in range(2):
                assert select.select([runs], [], [], ANSWER_LIMIT_S)[0], "no worker began"
                runs.read(1)
            yield parent
            assert not select.select([runs], [], [], 0)[0], "work that was waiting began"
    finally:
        with contextlib.suppress(ProcessLookupError):
            os.killpg(parent.pid, signal.SIGKILL)
        parent.wait()


@pytest.mark.model
@pytest.mark.parametrize("sent", [signal.SIGTERM, signal.SIGKILL])
def test_workers_end_with_their_parent_and_leave_no_file(tmp_path: Path, sent: signal.Signals) -> None:
    temporary = tmp_path / "temporary"
    of_another_run = temporary / "tidewater-check-other"
    of_another_run.mkdir(parents=True)
    with parent_with_two_workers(temporary, tmp_path / "started") as parent:
        assert len(list(temporary.glob("tidewater-run-*/tidewater-check-*"))) == 2
        os.kill(parent.pid, sent)
        # Each worker holds the pipe, so this waits for the last one.
        parent.communicate(timeout=ANSWER_LIMIT_S)
        assert parent.returncode == -sent
        assert list(temporary.iterdir()) == [of_another_run]


def test_sigterm_unwinds_the_block_and_then_ends_the_process(monkeypatch: pytest.MonkeyPatch) -> None:
    before = signal.getsignal(signal.SIGTERM)
    told: list[object] = []
    monkeypatch.setattr(signal, "raise_signal", lambda sent: told.append((sent, signal.getsignal(sent))))

    def interrupted_twice() -> None:
        try:
            os.kill(os.getpid(), signal.SIGTERM)
        finally:
            os.kill(os.getpid(), signal.SIGTERM)  # a second one does not cut the cleaning up short
            told.append("cleaned up")

    with pytest.raises(BaseException) as caught, unwound_by_sigterm():
        interrupted_twice()
    assert not isinstance(caught.value, Exception)
    assert told == ["cleaned up", (signal.SIGTERM, signal.SIG_DFL)]
    assert signal.getsignal(signal.SIGTERM) == before


def test_a_block_that_ends_well_leaves_the_signal_as_it_was() -> None:
    before = signal.getsignal(signal.SIGTERM)
    with unwound_by_sigterm():
        assert signal.getsignal(signal.SIGTERM) != before
    assert signal.getsignal(signal.SIGTERM) == before


@pytest.mark.model
def test_a_pool_works_in_a_temporary_directory_of_its_run() -> None:
    with worker_processes() as start:
        used = Path(start(1).submit(tempfile.mkdtemp).result())
        assert used.parent.name.startswith("tidewater-run-")
        assert used.is_dir()
    assert not used.parent.exists()
