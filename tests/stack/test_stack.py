from __future__ import annotations

import json
import os
import socket
import sys
import threading
from collections.abc import Iterator
from pathlib import Path

import pytest

from tests.stack import fake_service
from tests.stack.fake_upstream import call, fake_upstream
from tidewater.core.deterministic import ManualClock
from tidewater.core.errors import EnvironmentProblemError, UsageError
from tidewater.meter.meter import RequestMeter
from tidewater.stack.config import (
    CATALOG_CLIENTS,
    S3_CLIENTS,
    Binaries,
    BinariesMissingError,
    StackConfig,
    StackPorts,
    default_state_root,
    find_binaries,
    pick_free_ports,
)
from tidewater.stack.process import ServiceProcess, ServiceSpec, base_environment, run_to_completion, wait_until
from tidewater.stack.stack import Stack, http_json
from tidewater.store.clock import SystemClock

ROLES = ("postgres", "initdb", "createdb", "pg_isready", "lakekeeper", "versitygw")


def fake_binaries(directory: Path) -> Binaries:
    """Executable wrappers that run tests/stack/fake_service.py in each role."""
    directory.mkdir(parents=True, exist_ok=True)
    paths = {}
    for role in ROLES:
        script = directory / role
        script.write_text(f'#!/bin/sh\nexec "{sys.executable}" "{fake_service.__file__}" {role} "$@"\n')
        script.chmod(0o755)
        paths[role] = script
    return Binaries(**paths)


@pytest.fixture
def root(tmp_path: Path) -> Path:
    return tmp_path / "state"


@pytest.fixture
def stack(root: Path, tmp_path: Path) -> Iterator[Stack]:
    config = StackConfig(state_root=root, startup_timeout_s=20, shutdown_timeout_s=5)
    instance = Stack(config, RequestMeter(), SystemClock(), binaries=fake_binaries(tmp_path / "bin"))
    try:
        yield instance
    finally:
        instance.down()


def set_control(root: Path, **flags: object) -> None:
    root.mkdir(parents=True, exist_ok=True)
    (root / "fake-control.json").write_text(json.dumps(flags))


def catalog_requests(root: Path) -> list[dict[str, object]]:
    return [json.loads(line) for line in (root / "fake-requests.jsonl").read_text().splitlines()]


def pids(root: Path) -> list[int]:
    return [int(path.read_text().split()[0]) for path in (root / "run").glob("*.pid")]


def group_exists(pgid: int) -> bool:
    try:
        os.killpg(pgid, 0)
    except ProcessLookupError:
        return False
    return True


def gone(pid: int) -> bool:
    try:
        state = Path(f"/proc/{pid}/stat").read_text().rpartition(")")[2].split()[0]
    except OSError:
        return True
    return state == "Z"


# config


def test_default_state_root_is_under_the_home_directory() -> None:
    assert default_state_root() == Path.home() / ".local/state/tidewater/stack"


def test_find_binaries_names_everything_missing(tmp_path: Path) -> None:
    with pytest.raises(BinariesMissingError) as caught:
        find_binaries(home=tmp_path, search_path="")
    assert set(caught.value.missing) == set(ROLES)
    assert "versitygw (not on PATH, not at" in str(caught.value)


def test_find_binaries_uses_path_then_user_local_locations(tmp_path: Path) -> None:
    on_path = fake_binaries(tmp_path / "bin")
    assert find_binaries(home=tmp_path, search_path=str(tmp_path / "bin")) == on_path
    home = tmp_path / "home"
    for name in ("postgres", "initdb", "createdb", "pg_isready"):
        target = home / ".local/opt/postgres/bin" / name
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text("")
    (home / ".local/opt/lakekeeper").mkdir(parents=True)
    (home / ".local/opt/lakekeeper/lakekeeper").write_text("")
    (home / ".local/bin").mkdir(parents=True)
    (home / ".local/bin/versitygw").write_text("")
    found = find_binaries(home=home, search_path="")
    assert found.lakekeeper == home / ".local/opt/lakekeeper/lakekeeper"
    assert found.postgres == home / ".local/opt/postgres/bin/postgres"


def test_pick_free_ports_are_distinct_and_bindable() -> None:
    ports = pick_free_ports(8)
    assert len(set(ports)) == 8
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", ports[0]))


def test_ports_are_recorded_and_reused(root: Path) -> None:
    config = StackConfig(state_root=root)
    first = config.resolve_ports()
    assert set(first.s3_proxy) == set(S3_CLIENTS)
    assert set(first.catalog_proxy) == set(CATALOG_CLIENTS)
    assert config.resolve_ports() == first
    assert StackPorts.from_dict(first.to_dict()) == first
    (root / "ports.json").unlink()
    explicit = StackConfig(state_root=root, ports=first)
    assert explicit.resolve_ports() is first
    assert not (root / "ports.json").exists()


@pytest.mark.parametrize("raw", [{}, {"postgres": "x"}, {"postgres": 1, "s3": 2, "lakekeeper": 3}])
def test_malformed_ports_file(raw: dict[str, object]) -> None:
    with pytest.raises(EnvironmentProblemError):
        StackPorts.from_dict(raw)


def test_malformed_proxy_ports() -> None:
    raw = {**StackPorts.pick().to_dict(), "s3_proxy": [1, 2]}
    with pytest.raises(EnvironmentProblemError, match="malformed"):
        StackPorts.from_dict(raw)


def test_secret_is_not_in_the_config_repr() -> None:
    assert "twsecret" not in repr(StackConfig())


# process


def test_wait_until_uses_the_injected_clock() -> None:
    clock = ManualClock()
    start = clock.now_ms()
    assert wait_until(clock, 1.0, lambda: clock.now_ms() - start >= 100)
    assert not wait_until(clock, 0.5, lambda: False)
    assert clock.now_ms() - start >= 600


def test_service_lifecycle_and_pid_file(tmp_path: Path) -> None:
    spec = ServiceSpec("sleeper", ["sleep", "300"], base_environment(tmp_path))
    service = ServiceProcess(spec, tmp_path, SystemClock())
    assert not service.running()
    service.start()
    pid = service.pid()
    assert pid is not None
    service.start()
    assert service.pid() == pid
    assert service.pid_file.read_text().split()[0] == str(pid)

    other = ServiceProcess(ServiceSpec("sleeper", ["sleep"]), tmp_path, SystemClock())
    assert other.pid() == pid
    other.stop(5)
    assert not other.running()
    assert not service.pid_file.exists()
    service.stop(5)
    assert gone(pid)


def test_stale_and_reused_pid_files_are_ignored(tmp_path: Path) -> None:
    service = ServiceProcess(ServiceSpec("ghost", ["sleep"]), tmp_path, SystemClock())
    service.pid_file.parent.mkdir(parents=True)
    service.pid_file.write_text("not a pid\n")
    assert service.pid() is None
    service.pid_file.write_text(f"{os.getpid()} 1\n")
    assert service.pid() is None
    service.stop(1)
    assert not service.pid_file.exists()
    assert service.log_tail() == ""


def test_stop_kills_a_service_that_ignores_the_polite_signal(tmp_path: Path) -> None:
    argv = ["sh", "-c", "trap '' TERM; echo started; sleep 300 & wait"]
    service = ServiceProcess(ServiceSpec("stubborn", argv, base_environment(tmp_path)), tmp_path, SystemClock())
    service.start()
    pid = service.pid()
    assert pid is not None
    assert wait_until(SystemClock(), 5, lambda: "started" in service.log_tail())
    service.stop(0.3)
    assert gone(pid)
    assert wait_until(SystemClock(), 10, lambda: not group_exists(pid))


def test_tied_service_starts_under_setpriv(tmp_path: Path) -> None:
    spec = ServiceSpec("tied", ["sleep", "300"], base_environment(tmp_path))
    service = ServiceProcess(spec, tmp_path, SystemClock(), tie_to_parent=True)
    service.start()
    pid = service.pid()
    assert pid is not None
    assert wait_until(SystemClock(), 5, lambda: b"sleep" in Path(f"/proc/{pid}/cmdline").read_bytes().split(b"\0")[0])
    service.stop(5)
    assert gone(pid)


def test_tie_to_parent_needs_setpriv(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("PATH", str(tmp_path))
    service = ServiceProcess(ServiceSpec("tied", ["/bin/sleep", "1"]), tmp_path, SystemClock(), tie_to_parent=True)
    with pytest.raises(EnvironmentProblemError, match="setpriv"):
        service.start()


def test_missing_executable_is_an_environment_problem(tmp_path: Path) -> None:
    service = ServiceProcess(ServiceSpec("nope", [str(tmp_path / "missing")]), tmp_path, SystemClock())
    with pytest.raises(EnvironmentProblemError, match="cannot start nope"):
        service.start()
    with pytest.raises(EnvironmentProblemError, match="did not run"):
        run_to_completion("nope", [str(tmp_path / "missing")], {}, tmp_path, 5)
    with pytest.raises(EnvironmentProblemError, match="did not run"):
        run_to_completion("slow", ["/bin/sleep", "5"], {}, tmp_path, 0.1)


# stack against fake binaries


@pytest.mark.model
def test_up_status_warehouse_and_down(stack: Stack, root: Path) -> None:
    assert not stack.status().up
    with pytest.raises(UsageError):
        _ = stack.ports
    with pytest.raises(UsageError):
        _ = stack.s3_proxy
    with pytest.raises(UsageError):
        _ = stack.catalog_proxy

    stack.up()
    status = stack.status()
    assert status.up
    assert status.services == {"postgres": True, "versitygw": True, "lakekeeper": True}
    assert status.ports == stack.ports
    started = pids(root)
    assert len(started) == 3
    stack.up()
    assert pids(root) == started

    engine = stack.endpoints("engine")
    assert engine.catalog_uri == f"http://127.0.0.1:{stack.ports.catalog_proxy['engine']}/catalog"
    assert engine.s3_endpoint == f"http://127.0.0.1:{stack.ports.s3_proxy['engine']}"
    assert "twsecret" not in repr(engine)
    with pytest.raises(UsageError):
        stack.endpoints("catalog")

    assert http_json(stack.ports.catalog_proxy["engine"], "GET", "/health") == (200, {"health": "ok"})
    assert call(stack.ports.s3_proxy["writer"], "GET", "/bucket/key").status == 403
    assert stack.s3_proxy.settle()
    assert [r.client for r in stack.s3_proxy.records()] == ["writer"]
    assert stack.catalog_proxy.settle()
    assert stack.catalog_proxy.records()[-1].client == "engine"

    warehouse = stack.create_warehouse("scenario-1")
    assert (warehouse.warehouse_id, warehouse.bucket, warehouse.key_prefix) == ("wid-scenario-1", "tw-scenario-1", "wh")
    assert warehouse.bucket_dir == root / "s3root" / "tw-scenario-1"
    assert warehouse.bucket_dir.is_dir()
    created = next(r for r in catalog_requests(root) if r["path"] == "/management/v1/warehouse")
    body = created["body"]
    assert isinstance(body, dict)
    assert body["storage-profile"]["endpoint"] == f"http://127.0.0.1:{stack.ports.s3_proxy['catalog']}"
    assert body["storage-profile"]["bucket"] == "tw-scenario-1"
    with pytest.raises(UsageError, match="already exists"):
        stack.create_warehouse("scenario-1")
    with pytest.raises(UsageError, match="must match"):
        stack.create_warehouse("Bad_Name")

    (warehouse.bucket_dir / "wh").mkdir()
    (warehouse.bucket_dir / "wh" / "object").write_text("data")
    stack.drop_warehouse("scenario-1")
    assert not warehouse.bucket_dir.exists()
    deletes = [r["path"] for r in catalog_requests(root) if r["method"] == "DELETE"]
    assert deletes == [
        "/catalog/v1/wid-scenario-1/namespaces/ns?recursive=true&force=true",
        "/catalog/v1/wid-scenario-1/namespaces/a%1Fb?recursive=true&force=true",
        "/management/v1/warehouse/wid-scenario-1?force=true",
    ]
    with pytest.raises(UsageError, match="unknown warehouse"):
        stack.drop_warehouse("scenario-1")

    stack.down()
    assert all(gone(pid) for pid in started)
    assert not stack.status().up
    assert pids(root) == []
    stack.down()


@pytest.mark.model
def test_up_is_repeatable_and_bootstraps_once_per_catalog_process(stack: Stack, root: Path) -> None:
    stack.up()
    first = stack.ports
    stack.down()
    stack.up()
    assert stack.ports == first
    bootstraps = [r for r in catalog_requests(root) if r["path"] == "/management/v1/bootstrap"]
    assert len(bootstraps) == 2
    assert (root / "logs" / "lakekeeper.log").is_file()


@pytest.mark.model
def test_another_process_view_finds_and_stops_the_services(stack: Stack, root: Path, tmp_path: Path) -> None:
    stack.up()
    started = pids(root)
    observer = Stack(StackConfig(state_root=root, shutdown_timeout_s=5), RequestMeter(), SystemClock())
    status = observer.status()
    assert status.services == {"postgres": True, "versitygw": True, "lakekeeper": True}
    assert not status.proxies
    assert not status.up
    observer.down()
    assert all(gone(pid) for pid in started)
    assert observer.status().services == {"postgres": False, "versitygw": False, "lakekeeper": False}


@pytest.mark.model
def test_context_manager_brings_the_stack_up_and_down(root: Path, tmp_path: Path) -> None:
    config = StackConfig(state_root=root, startup_timeout_s=20, shutdown_timeout_s=5)
    with Stack(config, RequestMeter(), SystemClock(), binaries=fake_binaries(tmp_path / "bin")) as running:
        assert running.status().up
        started = pids(root)
    assert all(gone(pid) for pid in started)


@pytest.mark.model
@pytest.mark.parametrize(
    ("flags", "message"),
    [
        ({"catalog_crash": True}, "lakekeeper did not become healthy.*crashed on purpose"),
        ({"migrate_fail": True}, "lakekeeper migrate failed with status 1.*fake migrate"),
        ({"info_fail": True}, "info request failed with status 500"),
        ({"bootstrap_fail": True}, "bootstrap failed with status 500"),
    ],
)
def test_failed_up_stops_everything_it_started(
    stack: Stack, root: Path, flags: dict[str, object], message: str
) -> None:
    set_control(root, **flags)
    with pytest.raises(EnvironmentProblemError, match=message):
        stack.up()
    assert pids(root) == []
    assert stack.status().services == {"postgres": False, "versitygw": False, "lakekeeper": False}
    assert not stack.status().proxies
    leftovers = [path for path in Path("/proc").glob("[0-9]*/cmdline") if str(root).encode() in _read(path)]
    assert leftovers == []


def _read(path: Path) -> bytes:
    try:
        return path.read_bytes()
    except OSError:
        return b""


@pytest.mark.model
def test_unhealthy_service_times_out_and_is_stopped(root: Path, tmp_path: Path) -> None:
    set_control(root, postgres_not_ready=True)
    config = StackConfig(state_root=root, startup_timeout_s=0.5, shutdown_timeout_s=5)
    stack = Stack(config, RequestMeter(), SystemClock(), binaries=fake_binaries(tmp_path / "bin"))
    with pytest.raises(EnvironmentProblemError, match="postgres did not become healthy within"):
        stack.up()
    assert pids(root) == []


@pytest.mark.model
def test_occupied_proxy_port_fails_up_cleanly(stack: Stack, root: Path) -> None:
    ports = stack.config.resolve_ports()
    with socket.socket() as blocker:
        blocker.bind(("127.0.0.1", ports.s3_proxy["engine"]))
        blocker.listen(1)
        with pytest.raises(EnvironmentProblemError, match="cannot listen"):
            stack.up()
    assert pids(root) == []
    assert not stack.status().proxies


@pytest.mark.model
def test_a_client_gets_its_own_listeners_and_gives_them_back(stack: Stack) -> None:
    stack.up()
    known = (stack.s3_proxy.ports, stack.catalog_proxy.ports)
    endpoints = [stack.open_client(client) for client in ("engine0", "engine1")]
    addresses = {e.catalog_uri for e in endpoints} | {e.s3_endpoint for e in endpoints}
    assert len(addresses) == 4
    assert stack.endpoints("engine0") == endpoints[0]
    hold = stack.s3_proxy.hold("engine0", lambda _request: True)
    stack.hang_up("engine0")
    assert hold.ended is not None
    assert stack.endpoints("engine0") == endpoints[0]
    assert http_json(stack.catalog_proxy.ports["engine0"], "GET", "/health") == (200, {"health": "ok"})
    for client in ("engine0", "engine1"):
        stack.close_client(client)
    assert (stack.s3_proxy.ports, stack.catalog_proxy.ports) == known
    with pytest.raises(UsageError, match="unknown client"):
        stack.endpoints("engine0")
    assert stack.open_client("engine0").client == "engine0"


@pytest.mark.model
@pytest.mark.parametrize("taken", ["s3_port", "catalog_port"])
def test_a_client_whose_port_is_in_use_gets_no_listener_at_all(stack: Stack, taken: str) -> None:
    stack.up()
    known = (stack.s3_proxy.ports, stack.catalog_proxy.ports)
    with socket.socket() as blocker:
        blocker.bind(("127.0.0.1", 0))
        blocker.listen(1)
        with pytest.raises(EnvironmentProblemError, match="cannot listen"):
            stack.open_client("engine0", **{taken: blocker.getsockname()[1]})
    assert (stack.s3_proxy.ports, stack.catalog_proxy.ports) == known
    assert not any(thread.name == "proxy-engine0" for thread in threading.enumerate())


@pytest.mark.model
def test_stack_survives_a_service_that_ignores_its_stop_signal(stack: Stack, root: Path) -> None:
    set_control(root, postgres_ignores_signals=True)
    stack.up()
    started = pids(root)
    stack.down()
    assert all(gone(pid) for pid in started)


@pytest.mark.model
def test_warehouse_failures_leave_no_bucket_behind(stack: Stack, root: Path) -> None:
    stack.up()
    set_control(root, warehouse_fail=True)
    with pytest.raises(EnvironmentProblemError, match="creating warehouse 'w1' failed with status 400"):
        stack.create_warehouse("w1")
    assert not (root / "s3root" / "tw-w1").exists()

    set_control(root)
    stack.create_warehouse("w2")
    set_control(root, list_fail=True)
    with pytest.raises(EnvironmentProblemError, match="listing namespaces"):
        stack.drop_warehouse("w2")
    assert not (root / "s3root" / "tw-w2").exists()

    set_control(root)
    stack.create_warehouse("w3")
    set_control(root, delete_fail="namespaces/ns")
    with pytest.raises(EnvironmentProblemError, match="dropping namespace"):
        stack.drop_warehouse("w3")

    set_control(root)
    stack.create_warehouse("w4")
    set_control(root, delete_fail="management/v1/warehouse")
    with pytest.raises(EnvironmentProblemError, match="dropping warehouse 'w4' failed with status 409"):
        stack.drop_warehouse("w4")


@pytest.mark.model
def test_http_json_handles_empty_and_non_json_bodies(stack: Stack) -> None:
    stack.up()
    assert http_json(stack.ports.catalog_proxy["engine"], "GET", "/nothing-here") == (404, None)
    with fake_upstream() as upstream:
        assert http_json(upstream.port, "GET", "/big/5") == (200, "xxxxx")
