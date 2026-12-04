"""The parts of the smoke check that need no real stack: disk listing and the count replay."""

from __future__ import annotations

from collections.abc import Iterator
from pathlib import Path
from types import SimpleNamespace
from typing import cast

import pytest

from tests.stack.fake_upstream import call, fake_upstream
from tidewater.adapters.smoke import (
    Overhead,
    SmokeCheckError,
    SmokeReport,
    check_counts_match_disk,
    disk_objects,
    keyed_rows,
)
from tidewater.meter.meter import RequestMeter
from tidewater.stack.proxy import S3Proxy
from tidewater.stack.stack import Stack, Warehouse


@pytest.fixture
def proxy() -> Iterator[S3Proxy]:
    with fake_upstream() as upstream:
        instance = S3Proxy(("127.0.0.1", upstream.port), RequestMeter())
        instance.add_listener("writer")
        try:
            yield instance
        finally:
            instance.stop()


@pytest.fixture
def warehouse(tmp_path: Path) -> Warehouse:
    bucket_dir = tmp_path / "tw-unit"
    (bucket_dir / "wh" / "data").mkdir(parents=True)
    (bucket_dir / ".vgwlocks").mkdir()
    (bucket_dir / ".vgwlocks" / "lock").write_bytes(b"x")
    return Warehouse("unit", "id-1", "tw-unit", "wh", bucket_dir)


def stack_of(proxy: S3Proxy) -> Stack:
    return cast("Stack", SimpleNamespace(s3_proxy=proxy))


def traffic(proxy: S3Proxy) -> None:
    """A plain put, a multipart upload in two framed parts, a put that is deleted, a marker."""
    port = proxy.ports["writer"]
    call(port, "PUT", "/tw-unit/wh/data/a.parquet", b"a" * 30)
    call(port, "POST", "/tw-unit/wh/data/b.parquet?uploads")
    for number, size in ((1, 40), (2, 15)):
        target = f"/tw-unit/wh/data/b.parquet?partNumber={number}&uploadId=u1"
        call(port, "PUT", target, b"b" * (size + 9), {"x-amz-decoded-content-length": str(size)})
    call(port, "POST", "/tw-unit/wh/data/b.parquet?uploadId=u1", b"<Complete/>")
    call(port, "PUT", "/tw-unit/wh/data/gone.parquet", b"g" * 5)
    call(port, "DELETE", "/tw-unit/wh/data/gone.parquet")
    call(port, "PUT", "/tw-unit/wh/data/also-gone.parquet", b"g" * 5)
    call(port, "POST", "/tw-unit?delete", b"<Delete><Object><Key>wh/data/also-gone.parquet</Key></Object></Delete>")
    call(port, "PUT", "/tw-unit/wh/metadata/", b"")
    call(port, "PUT", "/other-bucket/wh/data/z.parquet", b"z")
    call(port, "PUT", "/status/500", b"refused")


def test_disk_objects_lists_object_files_and_skips_gateway_bookkeeping(warehouse: Warehouse) -> None:
    (warehouse.bucket_dir / "wh" / "data" / "a.parquet").write_bytes(b"a" * 30)
    assert disk_objects(warehouse) == {"wh/data/a.parquet": 30}


def test_replayed_counts_match_the_disk(proxy: S3Proxy, warehouse: Warehouse) -> None:
    traffic(proxy)
    (warehouse.bucket_dir / "wh" / "data" / "a.parquet").write_bytes(b"a" * 30)
    (warehouse.bucket_dir / "wh" / "data" / "b.parquet").write_bytes(b"b" * 55)
    assert check_counts_match_disk(stack_of(proxy), warehouse) == {"wh/data/a.parquet": 30, "wh/data/b.parquet": 55}


def test_missing_extra_and_wrongly_sized_objects_are_reported(proxy: S3Proxy, warehouse: Warehouse) -> None:
    traffic(proxy)
    data = warehouse.bucket_dir / "wh" / "data"
    (data / "a.parquet").write_bytes(b"a" * 30)
    with pytest.raises(SmokeCheckError, match=r"not on disk \['wh/data/b.parquet'\]"):
        check_counts_match_disk(stack_of(proxy), warehouse)
    (data / "b.parquet").write_bytes(b"b" * 54)
    with pytest.raises(SmokeCheckError, match="byte counts differ"):
        check_counts_match_disk(stack_of(proxy), warehouse)
    (data / "b.parquet").write_bytes(b"b" * 55)
    (data / "stray.parquet").write_bytes(b"s")
    with pytest.raises(SmokeCheckError, match=r"not counted \['wh/data/stray.parquet'\]"):
        check_counts_match_disk(stack_of(proxy), warehouse)


def test_report_serializes_overhead_and_keyed_rows_are_typed() -> None:
    overhead = Overhead(10, 5000, 100.04, 150.06, 300.0, 400.0, 1.234)
    assert overhead.added_median_us == pytest.approx(50.02)
    report = SmokeReport(3, 2, 85, {"writer": {"class_a": 1}}, True, {"ambiguous-drop": 1}, overhead)  # noqa: FBT003 (positional dataclass field)
    assert report.to_dict()["proxy_overhead"] == {
        "samples": 10,
        "object_bytes": 5000,
        "direct_median_us": 100.0,
        "proxied_median_us": 150.1,
        "added_median_us": 50.0,
        "direct_p95_us": 300.0,
        "proxied_p95_us": 400.0,
        "load_average_1m": 1.23,
    }
    table = keyed_rows(3, 6, "tag")
    assert table.to_pylist() == [{"k": 3, "s": "tag"}, {"k": 4, "s": "tag"}, {"k": 5, "s": "tag"}]
    assert str(table.schema.field("k").type) == "int64"
