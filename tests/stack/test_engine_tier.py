from __future__ import annotations

from collections.abc import Iterator

import pytest

from tests.stack.live import Live, live_stack, process_exists, service_pids
from tidewater.adapters.smoke import run_smoke
from tidewater.stack.stack import http_json

pytestmark = pytest.mark.engine_tier


@pytest.fixture(scope="module")
def live(tmp_path_factory: pytest.TempPathFactory) -> Iterator[Live]:
    with live_stack(tmp_path_factory.mktemp("engine-tier")) as running:
        yield running


def test_stack_is_up_and_idempotent(live: Live) -> None:
    status = live.stack.status()
    assert status.up
    assert status.services == {"postgres": True, "versitygw": True, "lakekeeper": True}
    pids = service_pids(live.root)
    live.stack.up()
    assert service_pids(live.root) == pids
    assert all(process_exists(pid) for pid in pids)
    assert http_json(live.stack.ports.lakekeeper, "GET", "/health")[0] == 200
    for name in ("postgres", "versitygw", "lakekeeper"):
        assert (live.root / "logs" / f"{name}.log").is_file()


def test_catalog_config_reaches_clients_through_their_own_listener(live: Live) -> None:
    warehouse = live.stack.create_warehouse("routing")
    try:
        port = live.stack.ports.catalog_proxy["engine"]
        status, config = http_json(port, "GET", "/catalog/v1/config?warehouse=routing")
        assert status == 200
        assert config["overrides"]["uri"] == f"http://127.0.0.1:{port}/catalog"
        assert config["defaults"]["prefix"] == warehouse.warehouse_id
    finally:
        live.stack.drop_warehouse("routing")
    assert not warehouse.bucket_dir.exists()


def test_smoke_checks_hold_on_the_real_stack(live: Live) -> None:
    """DuckDB INSERT, DELETE and MERGE through the proxy; counts against disk; hold gate; commit faults."""
    report = run_smoke(live.stack, live.meter, overhead_samples=40)
    assert report.rows == 1021
    assert report.hold_reached
    assert report.faults_fired == {"ambiguous-status": 1, "ambiguous-drop": 1, "definite-conflict": 1}
    assert report.objects_on_disk > 0
    assert report.bytes_on_disk > 0
    requests = report.requests_by_client
    assert requests["writer"]["class_a"] > 0
    assert requests["writer"]["bytes_written"] > 0
    assert requests["engine"]["class_a"] > 0
    assert requests["catalog"]["class_a"] > 0
    assert requests["reader"]["class_a"] == 0
    assert requests["reader"]["class_b"] > 0
    overhead = report.overhead
    assert overhead.samples == 40
    assert overhead.direct_median_us > 0
    assert overhead.proxied_median_us > 0
    assert "proxy_overhead" in report.to_dict()
    assert not (live.root / "s3root" / "tw-smoke").exists()
