from __future__ import annotations

import gzip
import json
import threading

import pytest

from tidewater.core.errors import UsageError
from tidewater.core.plan import Requests
from tidewater.core.protocols import Meter, Stage, StoreOp
from tidewater.meter.meter import UNSCOPED_OPERATION, RequestMeter, path_tag
from tidewater.meter.null import NullMeter
from tidewater.meter.prices import load_price_table
from tidewater.report.validate import load_schema


class Ticker:
    """Monotonic counter that advances 1 ms per reading."""

    def __init__(self) -> None:
        self.now = 0

    def __call__(self) -> int:
        self.now += 1_000_000
        return self.now


def filled() -> RequestMeter:
    meter = RequestMeter(monotonic_ns=Ticker())
    with meter.scope("compact", Stage.READ):
        meter.record(StoreOp.GET, "s3://b/t/data/a.parquet", 100, 5)
        meter.record(StoreOp.HEAD, "s3://b/t/data/a.parquet", 0, 1)
    with meter.scope("compact", Stage.WRITE):
        meter.record(StoreOp.PUT, "s3://b/t/data/b.parquet", 80, 7)
        meter.record(StoreOp.MULTIPART, "s3://b/t/data/c.parquet", 20, 2)
        meter.record(StoreOp.COPY, "s3://b/t/data/d.parquet", 10, 2)
    with meter.scope("orphans", Stage.LIST):
        meter.record(StoreOp.LIST, "s3://b/t/", 300, 9)
    with meter.scope("orphans", Stage.DELETE):
        meter.record(StoreOp.DELETE, "s3://b/t/data/a.parquet", 0, 3)
    return meter


def test_a_request_is_recorded_under_the_scope_it_was_sent_in() -> None:
    meter = RequestMeter(monotonic_ns=Ticker())
    through_the_protocol: Meter = meter
    with through_the_protocol.scope("x", Stage.PLAN):
        through_the_protocol.record(StoreOp.GET, "p", 1, 1)
    (event,) = meter.events()
    assert (event.operation, event.stage, event.op, event.nbytes) == ("x", Stage.PLAN, StoreOp.GET, 1)


def test_the_null_meter_records_nothing_and_lets_errors_through() -> None:
    meter = NullMeter()
    ran: list[str] = []
    with meter.scope("compact", Stage.READ):
        meter.record(StoreOp.GET, "p", 1, 1)
        ran.append("body")
    assert ran == ["body"]
    assert vars(meter) == {}
    with pytest.raises(KeyError, match="inside"), meter.scope("compact", Stage.READ):
        raise KeyError("inside")


def test_events_carry_scope_and_no_path() -> None:
    meter = filled()
    first = meter.events()[0]
    assert (first.op, first.operation, first.stage, first.nbytes, first.latency_ns) == (
        StoreOp.GET,
        "compact",
        Stage.READ,
        100,
        5,
    )
    assert first.path_tag == path_tag("s3://b/t/data/a.parquet")
    assert "parquet" not in json.dumps([e.to_dict() for e in meter.events()])
    assert len(meter.events(operation="orphans")) == 2
    assert len(meter.events(operation="compact", stage=Stage.WRITE)) == 3


def test_unscoped_requests_are_labelled() -> None:
    meter = RequestMeter()
    meter.record(StoreOp.GET, "p", 1, 1)
    event = meter.events()[0]
    assert (event.operation, event.stage) == (UNSCOPED_OPERATION, Stage.OTHER)


def test_requests_under_a_price_table() -> None:
    meter = filled()
    r2 = load_price_table("r2")
    assert meter.requests(r2) == Requests(class_a=4, class_b=2, free_ops=1, bytes_read=400, bytes_written=110)
    assert meter.requests(r2, operation="orphans") == Requests(class_a=1, free_ops=1, bytes_read=300)
    assert meter.requests(r2, stage=Stage.READ) == Requests(class_b=2, bytes_read=100)


def test_requests_shape_matches_report_schema() -> None:
    schema = load_schema()["definitions"]["Requests"]
    assert set(Requests().to_dict()) == set(schema["required"])
    assert Requests(1, 2, 3, 4, 5).plus(Requests(1, 1, 1, 1, 1)) == Requests(2, 3, 4, 5, 6)


def test_scopes_nest_and_wall_time_is_not_double_counted() -> None:
    meter = RequestMeter(monotonic_ns=Ticker())
    with meter.scope("compact", Stage.PLAN):
        with meter.scope("compact", Stage.READ):
            meter.record(StoreOp.GET, "p", 1, 1)
        meter.record(StoreOp.LIST, "p", 1, 1)
    assert [e.stage for e in meter.events()] == [Stage.READ, Stage.PLAN]
    wall = meter.wall_ms_by_stage()
    assert wall == {"read": 1.0, "plan": 2.0}
    assert meter.wall_ms_by_stage(operation="other") == {}


def test_scope_closes_on_error() -> None:
    meter = RequestMeter()
    with pytest.raises(RuntimeError), meter.scope("x", Stage.READ):
        raise RuntimeError("boom")
    meter.record(StoreOp.GET, "p", 1, 1)
    assert meter.events()[0].operation == UNSCOPED_OPERATION


def test_scopes_are_per_thread_and_recording_is_thread_safe() -> None:
    meter = RequestMeter()
    barrier = threading.Barrier(4)

    def work(name: str) -> None:
        with meter.scope(name, Stage.WRITE):
            barrier.wait(timeout=5)
            for _ in range(500):
                meter.record(StoreOp.PUT, name, 1, 1)

    threads = [threading.Thread(target=work, args=(f"t{i}",)) for i in range(4)]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join()
    assert {f"t{i}": len(meter.events(operation=f"t{i}")) for i in range(4)} == {f"t{i}": 500 for i in range(4)}
    assert sorted(e.seq for e in meter.events()) == list(range(2000))


def test_mark_and_reset() -> None:
    meter = filled()
    mark = meter.mark()
    meter.record(StoreOp.GET, "p", 1, 1)
    assert len(meter.events_since(mark)) == 1
    meter.reset()
    assert meter.events() == ()
    assert meter.wall_ms_by_stage() == {}


def test_export_is_reproducible_gzip_jsonl() -> None:
    meter = filled()
    payload, result = meter.export_jsonl_gz(1_000_000)
    assert payload == meter.export_jsonl_gz(1_000_000)[0]
    lines = [json.loads(line) for line in gzip.decompress(payload).decode().splitlines()]
    assert lines[0] == {"format": 1, "events_total": 7, "events_written": 7, "truncated": False}
    assert len(lines) == 8
    assert (result.events_written, result.truncated, result.compressed_bytes) == (7, False, len(payload))


def test_export_respects_the_size_cap() -> None:
    meter = RequestMeter()
    for index in range(3000):
        meter.record(StoreOp.GET, f"path-{index}", index, index * 7919)
    full, _ = meter.export_jsonl_gz(10_000_000)
    cap = len(full) // 3
    payload, result = meter.export_jsonl_gz(cap)
    assert len(payload) <= cap
    assert result.truncated
    assert 0 < result.events_written < 3000
    lines = gzip.decompress(payload).decode().splitlines()
    header = json.loads(lines[0])
    assert header["truncated"] is True
    assert header["events_written"] == result.events_written == len(lines) - 1
    assert json.loads(lines[1])["seq"] == 0


def test_export_cap_too_small_for_header() -> None:
    with pytest.raises(UsageError, match="too small"):
        filled().export_jsonl_gz(10)
    with pytest.raises(UsageError, match="too small"):
        RequestMeter().export_jsonl_gz(10)


def test_requests_round_trip_through_a_dict() -> None:
    requests = Requests(class_a=4, class_b=2, free_ops=1, bytes_read=400, bytes_written=110)
    assert Requests.from_dict(requests.to_dict()) == requests
    assert Requests.from_dict({**requests.to_dict(), "class_a": "7"}).class_a == 7
    with pytest.raises(KeyError):
        Requests.from_dict({"class_a": 1})
