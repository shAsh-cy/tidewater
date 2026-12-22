"""Worker processes that never outlive the run that started them, and what a signal does to it.

A run is ended by Ctrl-C, by SIGTERM, by an error, or by a kill that it cannot see. In each
case its workers end, in the middle of their work too, nothing that was waiting begins, and the
temporary files of its workers are removed, and only those (docs/adr/0140).
"""

from __future__ import annotations

import multiprocessing
import os
import shutil
import signal
import tempfile
import threading
from collections.abc import Callable, Iterator
from concurrent.futures import ProcessPoolExecutor
from concurrent.futures.process import BrokenProcessPool
from contextlib import contextmanager
from typing import NoReturn

from tidewater.core.errors import EnvironmentProblemError


class _TerminatedError(BaseException):
    """SIGTERM arrived. Like KeyboardInterrupt it is no error that a run may handle."""


def _unwind(*_signal: object) -> NoReturn:
    signal.signal(signal.SIGTERM, signal.SIG_IGN)  # a second one must not cut the cleaning up short
    raise _TerminatedError


@contextmanager
def unwound_by_sigterm() -> Iterator[None]:
    """SIGTERM ends the block as Ctrl-C does, so that it cleans up; then it ends the process, as
    it would have without this. For the main thread, which is the one that gets signals."""
    before = signal.signal(signal.SIGTERM, _unwind)
    try:
        yield
    except _TerminatedError:
        signal.signal(signal.SIGTERM, signal.SIG_DFL)
        signal.raise_signal(signal.SIGTERM)
        raise
    finally:
        signal.signal(signal.SIGTERM, before)


def _end_with_parent(files: str) -> None:
    parent = multiprocessing.parent_process()
    if parent is not None:
        parent.join()
    shutil.rmtree(files, ignore_errors=True)
    os._exit(1)


def _start_worker(files: str) -> None:
    """Leave Ctrl-C to the parent, which ends the workers, and end when the parent is gone.

    A worker would take Ctrl-C for the end of one run and begin the next. A parent that is
    killed tells its workers nothing, and they would wait for their next run forever.
    """
    signal.signal(signal.SIGINT, signal.SIG_IGN)
    tempfile.tempdir = files
    threading.Thread(target=_end_with_parent, args=(files,), daemon=True).start()


def _end_workers() -> None:
    workers = multiprocessing.active_children()
    for worker in workers:
        worker.terminate()
    for worker in workers:
        worker.join()


@contextmanager
def worker_processes() -> Iterator[Callable[[int], ProcessPoolExecutor]]:
    """Gives a function that starts a pool of that many fresh processes.

    A block that ends well waits for its pools. One that fails ends their processes at once.
    """
    context = multiprocessing.get_context("spawn")
    pools: list[ProcessPoolExecutor] = []
    with tempfile.TemporaryDirectory(prefix="tidewater-run-", ignore_cleanup_errors=True) as files:

        def start(workers: int) -> ProcessPoolExecutor:
            pools.append(ProcessPoolExecutor(workers, mp_context=context, initializer=_start_worker, initargs=(files,)))
            return pools[-1]

        try:
            yield start
        except BaseException as error:
            _end_workers()
            if isinstance(error, BrokenProcessPool):
                raise EnvironmentProblemError(
                    "a worker process ended before its run did, killed or out of memory; there is no result"
                ) from error
            raise
        finally:
            for pool in pools:
                pool.shutdown(cancel_futures=True)
