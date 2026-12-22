"""The soak: one user of a directory, memory, fresh processes, and what is kept (docs/adr/0140)."""

from __future__ import annotations

import contextlib
import json
import os
import signal
import subprocess
import sys
import threading
import time
from collections.abc import Callable
from dataclasses import replace
from pathlib import Path

import pytest

from tests.harness.engines import flawed
from tidewater.cli.main import main
from tidewater.core.errors import UsageError
from tidewater.harness import soak, soak_workers
from tidewater.harness.soak import (
    STOPPED_BY_MEMORY,
    STOPPED_BY_STEPS,
    STOPPED_FOR_A_NEW_PROCESS,
    SeedRecord,
    SoakConfig,
    held_memory_mib,
    read_progress,
    run_soak,
)
from tidewater.harness.soak_workers import SoakBounds, SoakDirectories, run_workers, sole_user, worker_configs

LIMIT_S = 120
SeedMaker = Callable[[Callable[[int], SeedRecord]], None]


@pytest.fixture
def seeds(monkeypatch: pytest.MonkeyPatch) -> SeedMaker:
    """Takes the place of the run of a seed, which costs most of a minute."""

    def use(make: Callable[[int], SeedRecord]) -> None:
        monkeypatch.setattr(soak, "_one_seed", lambda _engines, _config, seed, *_where: make(seed))

    return use


def ten_steps(seed: int, memory_mib: int = 100) -> SeedRecord:
    return SeedRecord(seed, "cdc", 10, 0.0, (), memory_mib=memory_mib)


def go(tmp_path: Path, config: SoakConfig) -> soak.SoakResult:
    return run_soak([], config, tmp_path / "work", tmp_path / "progress.jsonl")


class TestMemory:
    def test_swapped_memory_counts(self) -> None:
        status = "Name:\tpython\nVmHWM:\t 999999 kB\nVmRSS:\t  204800 kB\nVmSwap:\t  102400 kB\nThreads:\t9\n"
        assert held_memory_mib(status) == 300

    def test_every_line_says_what_the_process_holds(self, tmp_path: Path) -> None:
        config = SoakConfig(max_steps=1, steps_per_seed=2, workloads=("cdc",))
        run_soak([flawed()], config, tmp_path / "work", tmp_path / "progress.jsonl")
        (line,) = (tmp_path / "progress.jsonl").read_text(encoding="utf-8").splitlines()
        assert json.loads(line)["memory_mib"] > 50
        assert [record.memory_mib for record in read_progress(tmp_path / "progress.jsonl")] > [50]

    def test_a_worker_over_the_limit_stops_after_its_seed(self, tmp_path: Path, seeds: SeedMaker) -> None:
        seeds(lambda seed: ten_steps(seed, memory_mib=100 * seed))
        result = go(tmp_path, SoakConfig(max_steps=1000, max_memory_mib=250))
        assert result.stopped_by == STOPPED_BY_MEMORY
        assert [record.seed for record in result.records] == [1, 2, 3]

    def test_a_resumed_soak_is_not_stopped_by_the_memory_of_the_last_one(
        self, tmp_path: Path, seeds: SeedMaker
    ) -> None:
        config = SoakConfig(max_steps=40, max_memory_mib=250)
        seeds(lambda seed: ten_steps(seed, memory_mib=300))
        assert go(tmp_path, config).stopped_by == STOPPED_BY_MEMORY
        seeds(ten_steps)
        result = go(tmp_path, config)
        assert result.stopped_by == STOPPED_BY_STEPS
        assert [record.seed for record in result.records] == [1, 2, 3, 4]


class TestFreshProcesses:
    def test_a_worker_hands_over_after_its_seeds_and_the_next_goes_on(self, tmp_path: Path, seeds: SeedMaker) -> None:
        seeds(ten_steps)
        config = SoakConfig(max_steps=50, seeds_per_process=2)
        results = [go(tmp_path, config) for _ in range(3)]
        assert [result.stopped_by for result in results] == [STOPPED_FOR_A_NEW_PROCESS] * 2 + [STOPPED_BY_STEPS]
        assert [record.seed for record in results[-1].records] == [1, 2, 3, 4, 5]

    @pytest.mark.model
    def test_the_workers_go_on_until_a_bound_is_reached(self, tmp_path: Path) -> None:
        configs = [
            replace(config, steps_per_seed=4, seeds_per_process=1) for config in worker_configs(SoakBounds(20, 600, 2))
        ]
        results = run_workers(configs, SoakDirectories(tmp_path, tmp_path / "failures"))
        assert [result.stopped_by for result in results] == [STOPPED_BY_STEPS] * 2
        for first, result in zip((1, 10_000_001), results, strict=True):
            ran = [record.seed for record in result.records]
            assert len(ran) > 1
            assert ran == list(range(first, first + len(ran)))
        assert not list(tmp_path.glob("worker-*/work"))


class TestDirectory:
    def test_a_second_soak_is_refused_and_changes_nothing(
        self, tmp_path: Path, capsys: pytest.CaptureFixture[str]
    ) -> None:
        with sole_user(tmp_path):
            assert main(["soak", "--out", str(tmp_path), "--workers", "2"]) == 2
        assert f"another soak is running in {tmp_path}" in capsys.readouterr().err
        assert [path.name for path in tmp_path.iterdir()] == ["lock"]
        with sole_user(tmp_path):
            pass

    def test_a_worker_waits_for_one_that_is_ending(self, tmp_path: Path) -> None:
        order: list[str] = []

        def next_worker() -> None:
            with sole_user(tmp_path, waiting=True):
                order.append("next")

        with sole_user(tmp_path):
            thread = threading.Thread(target=next_worker)
            thread.start()
            with pytest.raises(UsageError):
                sole_user(tmp_path).__enter__()
            order.append("last")
        thread.join(LIMIT_S)
        assert order == ["last", "next"]

    @pytest.mark.parametrize("option", [["--max-memory", "0"], ["--workers", "0"], ["--max-seconds", "0"]])
    def test_bounds_that_allow_nothing_are_refused(self, tmp_path: Path, option: list[str]) -> None:
        assert main(["soak", "--out", str(tmp_path), *option]) == 2


@pytest.mark.model
def test_a_violation_names_the_kept_warehouse(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    monkeypatch.setattr(soak_workers, "load_factory", lambda _spec: flawed(deny_commit=True))
    monkeypatch.setattr(soak, "PROFILES", {"microbatch": None})
    out, failures = tmp_path / "run" / "soak", tmp_path / "kept"
    assert main(["soak", "--max-steps", "1", "--out", str(out), "--failures", str(failures)]) == 10
    (kept,) = failures.iterdir()
    assert list((kept / "warehouse").rglob("*.parquet"))
    (record,) = read_progress(out / "worker-0" / "progress.jsonl")
    assert record.kept == str(kept)
    assert f"seed 1 ({record.workload}) violated I8: {kept}" in capsys.readouterr().out


SOAK = """
import sys
from functools import partial
from tidewater.cli.main import main
from tidewater.harness import soak_workers
if __name__ == "__main__":
    soak_workers.SoakConfig = partial(soak_workers.SoakConfig, steps_per_seed=3)
    bounds = ["--workers", "2", "--max-steps", "100000", "--max-seconds", "100000"]
    sys.exit(main(["soak", *bounds, "--out", sys.argv[1]]))
"""


@pytest.mark.model
@pytest.mark.parametrize("sent", [signal.SIGTERM, signal.SIGKILL])
def test_a_soak_that_was_ended_leaves_no_worker_and_can_go_on(tmp_path: Path, sent: signal.Signals) -> None:
    out = tmp_path / "soak"
    progress = [out / f"worker-{index}" / "progress.jsonl" for index in (0, 1)]
    parent = subprocess.Popen([sys.executable, "-c", SOAK, str(out)], stderr=subprocess.PIPE, start_new_session=True)
    try:
        deadline = time.monotonic() + LIMIT_S
        while not all(path.is_file() for path in progress):
            assert parent.poll() is None
            assert time.monotonic() < deadline, "no worker finished a seed"
            time.sleep(0.05)
        os.kill(parent.pid, sent)
        _output, told = parent.communicate(timeout=LIMIT_S)  # until the last process that holds the pipe has ended
        assert parent.returncode == -sent
    finally:
        with contextlib.suppress(ProcessLookupError):
            os.killpg(parent.pid, signal.SIGKILL)
        parent.wait()
    if sent == signal.SIGTERM:
        assert not list(out.glob("worker-*/work"))
        assert f"its finished seeds are in {out}, to go on from".encode() in told
    finished = [len(read_progress(path)) for path in progress]
    with sole_user(out):
        configs = [
            replace(config, steps_per_seed=3, max_steps=sum(record.steps for record in read_progress(path)) + 1)
            for config, path in zip(worker_configs(SoakBounds(1, 600, 2)), progress, strict=True)
        ]
        results = run_workers(configs, SoakDirectories(out, out / "failures"))
    assert [len(result.records) for result in results] == [count + 1 for count in finished]
    for result in results:
        assert len({record.seed for record in result.records}) == len(result.records)
