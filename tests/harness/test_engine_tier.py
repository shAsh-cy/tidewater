"""The engine tier against the real local stack. Skipped when the stack binaries are missing."""

from __future__ import annotations

import contextlib
import gc
import os
import signal
import threading
import time
from collections import Counter
from collections.abc import Iterator
from pathlib import Path
from typing import Any

import pytest

from tests.stack.live import Live, live_stack
from tidewater.adapters.sandbox import BlackBoxRun
from tidewater.core.errors import EnvironmentProblemError
from tidewater.core.outcome import Outcome, OutcomeKind
from tidewater.core.protocols import MaintenanceRequest, MaintenanceRun, ObjectStore
from tidewater.core.types import OpKind
from tidewater.harness import documents, engine_world, ops
from tidewater.harness.engine_check import EngineCheckOptions, EngineCheckResult, run_engine_check
from tidewater.harness.engine_world import ENGINES, EngineWorld, run_engine_script
from tidewater.harness.scenarios import Driver, guarded
from tidewater.harness.world import TABLE, World, WorldConfig
from tidewater.report.validate import validate_document
from tidewater.stack import forward
from tidewater.stack.proxy import split_path

pytestmark = pytest.mark.engine
MAINTAINERS = ("engine0", "engine1")


@pytest.fixture(scope="module")
def live(tmp_path_factory: pytest.TempPathFactory) -> Iterator[Live]:
    with live_stack(tmp_path_factory.mktemp("held")) as running:
        yield running


def processes_under(directory: Path) -> list[int]:
    """The processes that work in ``directory``: the engine processes of a world's sandbox."""
    found = []
    for entry in Path("/proc").glob("[0-9]*"):
        try:
            if (entry / "cwd").resolve().is_relative_to(directory):
                found.append(int(entry.name))
        except OSError:
            continue
    return found


def gateway_requests(live: Live) -> int:
    """How many requests the store behind the proxy has answered, by its own log."""
    with (live.root / "logs" / "versitygw.log").open(encoding="utf-8", errors="replace") as log:
        return sum(1 for _line in log)


def two_maintainers(live: Live, engine: str, work_dir: Path) -> EngineCheckResult:
    options = EngineCheckOptions(engines=(engine,), scenarios=("two-maintainers",), work_dir=work_dir)
    result = run_engine_check(options, stack=live.stack)
    if "is not installed" in result.cells[0].reason or "environment is missing" in result.cells[0].reason:
        pytest.skip(result.cells[0].reason)
    return result


def open_world(live: Live, engine: str, work_dir: Path) -> EngineWorld:
    """A world of its own for two maintainers. Skips when the engine is not installed."""
    config = WorldConfig(seed=1, sample_every=1)
    try:
        return EngineWorld(live.stack, f"held-{engine}", [engine, engine], config, sandbox=work_dir)
    except EnvironmentProblemError as err:
        pytest.skip(str(err))


def nothing_is_left(live: Live, work_dir: Path) -> None:
    assert set(live.stack.s3_proxy.ports) == {"engine", "writer", "reader", "catalog"}
    assert set(live.stack.catalog_proxy.ports) == {"engine", "writer", "reader"}
    names = [thread.name for thread in threading.enumerate()]
    assert not {f"proxy-{client}-connection" for client in (*MAINTAINERS, "writer", "reader")} & set(names)
    assert not {f"proxy-{client}" for client in MAINTAINERS} & set(names)
    assert processes_under(work_dir) == []


@pytest.mark.parametrize("engine", list(ENGINES))
def test_each_maintainer_uses_its_own_listeners_and_nothing_goes_past_the_proxy(
    live: Live, engine: str, tmp_path: Path
) -> None:
    s3, catalog = live.stack.s3_proxy, live.stack.catalog_proxy
    assert s3.settle()
    s3.clear_records()
    catalog.clear_records()
    asked = gateway_requests(live)
    (cell,) = two_maintainers(live, engine, tmp_path).cells
    assert cell.status == documents.CellStatus.PASS, cell.reason
    assert cell.result is not None
    assert cell.result.facts["maintainers:overlapped"] >= 2
    assert s3.settle()
    assert catalog.settle()
    records = s3.records()
    assert gateway_requests(live) - asked == len(records)
    assert {record.client for record in records} == {*MAINTAINERS, "writer", "reader", "catalog"}
    uploads = Counter(
        record.client for record in records if "/data/" in record.key and record.op in ("put", "multipart")
    )
    loads = Counter(record.client for record in catalog.records() if record.path.endswith("/tables/t"))
    commits = Counter(record.client for record in catalog.records() if record.commit_target)
    for maintainer in MAINTAINERS:
        assert uploads[maintainer] > 0
        assert loads[maintainer] > 0
        assert commits[maintainer] > 0
    assert "engine" not in {record.client for record in catalog.records()}
    nothing_is_left(live, tmp_path)


@pytest.mark.parametrize("engine", list(ENGINES))
def test_an_interrupted_run_leaves_nothing_and_the_next_one_passes(live: Live, engine: str, tmp_path: Path) -> None:
    def interrupted(world: World) -> None:
        driver = Driver(world)
        driver.append(24, days=[0, 1], files=10)
        for index in range(2):
            driver.start(OpKind.COMPACT, engine=index)
        assert len(live.stack.s3_proxy.ports) == 6
        refused = driver.world.apply(ops.start(9, OpKind.COMPACT, engine=0))
        assert "engine0 has a run in flight" in refused.step["reason"]
        raise KeyboardInterrupt

    with pytest.raises(KeyboardInterrupt):
        run_engine_script(open_world(live, engine, tmp_path / "interrupted"), interrupted)
    nothing_is_left(live, tmp_path)
    (cell,) = two_maintainers(live, engine, tmp_path / "next").cells
    assert cell.status == documents.CellStatus.PASS, cell.reason
    assert cell.violated == 0


class LateDeleter:
    """An orphan cleanup that says it did nothing and ends while the store deletes a live file."""

    name = "late-deleter"
    version = "0"

    def __init__(self, store: ObjectStore, live_files: list[str], carried_out: threading.Event) -> None:
        self._store = store
        self._live_files = live_files
        self._carried_out = carried_out

    def capabilities(self) -> frozenset[OpKind]:
        return frozenset({OpKind.ORPHANS})

    def start(self, request: MaintenanceRequest) -> MaintenanceRun:
        def execute() -> Outcome:
            threading.Thread(target=self._delete, daemon=True).start()
            assert self._carried_out.wait(60)
            return Outcome(request.op, OutcomeKind.NOTHING_TO_DO)

        return BlackBoxRun(execute)

    def _delete(self) -> None:
        with contextlib.suppress(Exception):  # it is cut off, as a process that ends is
            self._store.delete(self._live_files[0])


def test_a_live_file_deleted_as_the_last_act_of_a_run_is_a_violation(
    live: Live, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The store has carried the delete out and the run is over before the proxy passes the answer on."""
    live_files: list[str] = []
    carried_out = threading.Event()
    relay = forward._Handler._relay

    def held_back(handler: Any, response: Any) -> None:
        if handler.command == "DELETE" and handler.server.context.client == "engine0" and not carried_out.is_set():
            carried_out.set()
            while handler.server.serves(handler.connection):
                time.sleep(0.01)
        relay(handler, response)

    monkeypatch.setattr(forward._Handler, "_relay", held_back)
    monkeypatch.setattr(
        engine_world, "ENGINES", {"late": lambda setup: LateDeleter(setup.handles.store, live_files, carried_out)}
    )

    def script(driver: Driver) -> None:
        driver.append(4)
        tasks = world.raw_catalog.load_table(TABLE).scan().plan_files()
        live_files.extend(task.file.file_path for task in tasks)
        driver.maintain(OpKind.ORPHANS)

    config = WorldConfig(seed=1, sample_every=1)
    world = EngineWorld(live.stack, "late", ["late"], config, sandbox=tmp_path)
    result = run_engine_script(world, guarded(script))
    assert {violation.invariant for violation in result.violations} >= {"I4", "I8"}
    first = next(deletion for deletion in world.journal.deletions if deletion.path == live_files[0])
    assert (first.by, first.created_ms is not None) == ("engine0", True)


def test_three_maintainers_are_held_apart_and_worlds_in_a_row_do_not_pile_up(live: Live, tmp_path: Path) -> None:
    """Every maintainer has listeners of its own, however many there are, and gives them back."""
    order = [2, 0, 1]

    def three(driver: Driver) -> None:
        driver.append(24, days=[0, 1], files=10)
        runs = [driver.start(OpKind.COMPACT, engine=index) for index in range(3)]
        assert len({*live.stack.s3_proxy.ports} - {"engine", "writer", "reader", "catalog"}) == 3
        for index in order:
            driver.do(ops.finish(runs[index]))
        driver.do(ops.read())

    used = []
    for turn in range(3):
        engines = ["tidewater"] * 3
        config = WorldConfig(seed=1, sample_every=1)
        world = EngineWorld(live.stack, f"three-{turn}", engines, config, sandbox=tmp_path / str(turn))
        result = run_engine_script(world, guarded(three))
        assert result.violation is None
        ended = [step["outcome"] for step in result.steps if step["op"] == "compact" and step["outcome"] != "ok"]
        assert ended == ["committed", "validation", "validation"]
        assert result.facts["maintainers:overlapped"] == 3
        nothing_is_left(live, tmp_path)
        del world, result
        gc.collect()
        live.stack.s3_proxy.hang_up("catalog")  # the catalog server opens as many connections as it likes
        used.append((threading.active_count(), len(list(Path("/proc/self/fd").iterdir()))))
    assert used[2] <= used[0], used


@pytest.mark.parametrize("engine", ["zamboni", "iceberg-go", "pyiceberg"])
def test_a_process_killed_while_held_is_not_judged_and_its_upload_is_dropped(
    live: Live, engine: str, tmp_path: Path
) -> None:
    def killed(driver: Driver) -> None:
        driver.append(24, days=[0, 1], files=10)
        run = driver.start(OpKind.COMPACT)
        groups = {os.getpgid(pid) for pid in processes_under(tmp_path)}
        assert groups
        assert os.getpgrp() not in groups
        for group in groups:
            os.killpg(group, signal.SIGKILL)
        assert world._links.launched["engine0"].join(30)
        driver.do(ops.finish(run))

    live.stack.s3_proxy.clear_records()
    world = open_world(live, engine, tmp_path)
    with pytest.raises(EnvironmentProblemError, match="did not stay parked"):
        run_engine_script(world, guarded(killed))
    nothing_is_left(live, tmp_path)
    parked = world._links.launched["engine0"]._hold.request
    assert parked is not None
    sent = {(record.api, record.key) for record in live.stack.s3_proxy.records(client="engine0")}
    key = split_path(parked.path)[1]
    assert not {("PutObject", key), ("UploadPart", key)} & sent


def test_tidewater_passes_a_race_and_a_refused_commit_on_the_stack(tmp_path: Path) -> None:
    options = EngineCheckOptions(
        engines=("tidewater",), scenarios=("race-the-merge", "crash-mid-rewrite"), work_dir=tmp_path / "work"
    )
    with live_stack(tmp_path) as live:
        result = run_engine_check(options, stack=live.stack)
    assert [(cell.scenario.name, cell.status) for cell in result.cells] == [
        ("race-the-merge", documents.CellStatus.PASS),
        ("crash-mid-rewrite", documents.CellStatus.PASS),
    ]
    race = result.cells[0].result
    assert race is not None
    reasons = [step["reason"] for step in race.steps]
    assert "parked at its first write" in reasons
    assert any(step["outcome"] == "validation" for step in race.steps)
    assert any(step["by"] == "duckdb" for step in race.steps)
    refused = result.cells[1].result
    assert refused is not None
    assert any("answered 409" in step["reason"] for step in refused.steps)
    assert "definite conflict" in result.cells[1].reason
    assert refused.facts["fault:crash-after-data"] == 1
    assert refused.facts["orphans:kept-planted"] == 1
    assert refused.facts["orphans:removed-planted"] == 1
    assert any(step["op"] == "plant" for step in refused.steps)
    assert [cell.missing for cell in result.cells] == [(), ()]
    assert all(cell.document()["subject"] for cell in result.cells)
    assert result.versions["tidewater"]
    validate_document(result.matrix_document())
    for playback in result.playbacks().values():
        validate_document(playback)
        assert playback["tier"] == documents.Tier.ENGINE


def test_each_commit_fault_fires_alone_and_tidewater_survives_them(tmp_path: Path) -> None:
    options = EngineCheckOptions(engines=("tidewater",), scenarios=("ambiguous-commit",), work_dir=tmp_path / "work")
    with live_stack(tmp_path) as live:
        result = run_engine_check(options, stack=live.stack)
    (cell,) = result.cells
    assert cell.status == documents.CellStatus.PASS, cell.reason
    assert [(runs.fault.name, runs.fired, runs.violated) for runs in cell.faults] == [
        ("applied-500", True, 0),
        ("applied-504", True, 0),
        ("applied-dropped", True, 0),
        ("applied-503", True, 0),
    ]
    assert cell.runs == 5
    document = result.matrix_document()
    validate_document(document)
    assert [entry["meaning"] for entry in document["cells"][0]["faults"]] == ["unknown"] * 3 + ["failure"]
