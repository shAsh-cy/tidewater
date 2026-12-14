import io
import os
import shutil
import socket
import subprocess
import time
from collections.abc import Iterator
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import botocore.exceptions
import pytest
from botocore.response import StreamingBody
from botocore.stub import Stubber

from tidewater.core.errors import ObjectNotFoundError, PermanentStoreError, TransientStoreError
from tidewater.core.protocols import ObjectStore
from tidewater.store.s3 import S3Store, classify_s3_error, split_s3_location

MODIFIED = datetime(2026, 12, 1, 10, 0, 0, tzinfo=UTC)
MODIFIED_MS = int(MODIFIED.timestamp() * 1000)


def stubbed() -> tuple[S3Store, Stubber]:
    store = S3Store("http://127.0.0.1:1", "access", "secret")
    stubber = Stubber(store.client)
    stubber.activate()
    return store, stubber


def body(data: bytes) -> StreamingBody:
    return StreamingBody(io.BytesIO(data), len(data))


def test_split_s3_location() -> None:
    assert split_s3_location("s3://bucket/a/b.parquet") == ("s3", "bucket", "a/b.parquet")
    assert split_s3_location("s3a://bucket/k") == ("s3a", "bucket", "k")
    assert split_s3_location("s3n://bucket") == ("s3n", "bucket", "")
    assert split_s3_location("s3://bucket//k") == ("s3", "bucket", "/k")
    assert split_s3_location("S3A://Bucket/K") == ("S3A", "Bucket", "K")
    for bad in ("file:///x", "/x", "s3:///key", "gs://b/k", "s3:/bucket/k", "bucket/k", "s3://"):
        with pytest.raises(PermanentStoreError):
            split_s3_location(bad)


def test_put_get_head_delete_send_the_expected_requests() -> None:
    store, stubber = stubbed()
    assert isinstance(store, ObjectStore)
    stubber.add_response("put_object", {}, {"Bucket": "b", "Key": "t/a", "Body": b"hello"})
    stubber.add_response("get_object", {"Body": body(b"hello")}, {"Bucket": "b", "Key": "t/a"})
    stubber.add_response("get_object", {"Body": body(b"ell")}, {"Bucket": "b", "Key": "t/a", "Range": "bytes=1-3"})
    stubber.add_response("head_object", {"ContentLength": 5, "LastModified": MODIFIED}, {"Bucket": "b", "Key": "t/a"})
    stubber.add_response("head_object", {"ContentLength": 5, "LastModified": MODIFIED}, {"Bucket": "b", "Key": "t/a"})
    stubber.add_response("delete_object", {}, {"Bucket": "b", "Key": "t/a"})
    store.put("s3://b/t/a", b"hello")
    assert store.get("s3a://b/t/a") == b"hello"
    assert store.get_range("s3://b/t/a", 1, 3) == b"ell"
    assert store.get_range("s3://b/t/a", 1, 0) == b""
    info = store.head("s3://b/t/a")
    assert (info.path, info.size_bytes, info.created_ms) == ("s3://b/t/a", 5, MODIFIED_MS)
    assert store.exists("s3://b/t/a")
    store.delete("s3://b/t/a")
    stubber.assert_no_pending_responses()


def test_list_paginates_fully_and_keeps_the_scheme() -> None:
    store, stubber = stubbed()
    stubber.add_response(
        "list_objects_v2",
        {
            "Contents": [{"Key": "t/a", "Size": 1, "LastModified": MODIFIED}],
            "IsTruncated": True,
            "NextContinuationToken": "next",
        },
        {"Bucket": "b", "Prefix": "t/"},
    )
    stubber.add_response(
        "list_objects_v2",
        {"Contents": [{"Key": "t/b", "Size": 2, "LastModified": MODIFIED}], "IsTruncated": False},
        {"Bucket": "b", "Prefix": "t/", "ContinuationToken": "next"},
    )
    found = list(store.list("s3a://b/t/"))
    assert [(i.path, i.size_bytes, i.created_ms) for i in found] == [
        ("s3a://b/t/a", 1, MODIFIED_MS),
        ("s3a://b/t/b", 2, MODIFIED_MS),
    ]
    stubber.assert_no_pending_responses()


def test_list_of_empty_prefix_and_truncated_page_without_token() -> None:
    store, stubber = stubbed()
    stubber.add_response("list_objects_v2", {"IsTruncated": False}, {"Bucket": "b", "Prefix": "t/"})
    assert list(store.list("s3://b/t/")) == []
    stubber.add_response("list_objects_v2", {"IsTruncated": True}, {"Bucket": "b", "Prefix": "t/"})
    with pytest.raises(TransientStoreError):
        list(store.list("s3://b/t/"))


def test_list_failure_part_way_raises() -> None:
    store, stubber = stubbed()
    stubber.add_response(
        "list_objects_v2",
        {
            "Contents": [{"Key": "t/a", "Size": 1, "LastModified": MODIFIED}],
            "IsTruncated": True,
            "NextContinuationToken": "next",
        },
        {"Bucket": "b", "Prefix": "t/"},
    )
    stubber.add_client_error("list_objects_v2", "SlowDown", http_status_code=503)
    listing = store.list("s3://b/t/")
    assert next(listing).path == "s3://b/t/a"
    with pytest.raises(TransientStoreError):
        next(listing)


@pytest.mark.parametrize(
    ("code", "status", "expected"),
    [
        ("NoSuchKey", 404, ObjectNotFoundError),
        ("404", 404, ObjectNotFoundError),
        ("NoSuchBucket", 404, ObjectNotFoundError),
        ("SlowDown", 503, TransientStoreError),
        ("InternalError", 500, TransientStoreError),
        ("SomethingNew", 502, TransientStoreError),
        ("TooManyRequests", 429, TransientStoreError),
        ("AccessDenied", 403, PermanentStoreError),
        ("InvalidRequest", 400, PermanentStoreError),
    ],
)
def test_client_errors_are_classified(code: str, status: int, expected: type[Exception]) -> None:
    for call in ("get", "head", "put", "delete", "get_range"):
        store, stubber = stubbed()
        operation = {"get": "get_object", "get_range": "get_object", "head": "head_object"}.get(call, f"{call}_object")
        stubber.add_client_error(operation, code, http_status_code=status)
        with pytest.raises(expected) as raised:
            _invoke(store, call)
        assert type(raised.value) is expected


def _invoke(store: S3Store, call: str) -> Any:
    if call == "put":
        return store.put("s3://b/k", b"x")
    if call == "get_range":
        return store.get_range("s3://b/k", 0, 4)
    return getattr(store, call)("s3://b/k")


def test_exists_is_false_for_a_missing_object_and_raises_for_other_errors() -> None:
    store, stubber = stubbed()
    stubber.add_client_error("head_object", "404", http_status_code=404)
    assert not store.exists("s3://b/k")
    stubber.add_client_error("head_object", "AccessDenied", http_status_code=403)
    with pytest.raises(PermanentStoreError):
        store.exists("s3://b/k")


def test_range_past_the_end_reads_as_empty() -> None:
    store, stubber = stubbed()
    stubber.add_client_error("get_object", "InvalidRange", http_status_code=416)
    assert store.get_range("s3://b/k", 100, 10) == b""
    with pytest.raises(PermanentStoreError):
        store.get_range("s3://b/k", -1, 10)


def test_connection_failures_are_transient() -> None:
    store = S3Store("http://127.0.0.1:1", "access", "secret")
    with pytest.raises(TransientStoreError):
        store.get("s3://b/k")
    with pytest.raises(TransientStoreError):
        store.get_range("s3://b/k", 0, 1)


def test_other_botocore_errors_are_permanent() -> None:
    error = classify_s3_error("s3://b/k", botocore.exceptions.ParamValidationError(report="bad"))
    assert type(error) is PermanentStoreError
    timeout = classify_s3_error("s3://b/k", botocore.exceptions.ReadTimeoutError(endpoint_url="http://x"))
    assert type(timeout) is TransientStoreError


def test_virtual_host_style_client_is_built() -> None:
    store = S3Store("http://127.0.0.1:1", "access", "secret", "eu-west-1", path_style=False)
    assert store.client.meta.config.s3["addressing_style"] == "virtual"
    assert store.client.meta.region_name == "eu-west-1"


def _free_port() -> int:
    with socket.socket() as probe:
        probe.bind(("127.0.0.1", 0))
        return int(probe.getsockname()[1])


@pytest.fixture
def versitygw(tmp_path: Path) -> Iterator[str]:
    binary = shutil.which("versitygw") or str(Path.home() / ".local/bin/versitygw")
    if not Path(binary).is_file():
        pytest.skip("versitygw is not installed")
    root = tmp_path / "s3root"
    (root / "bucket").mkdir(parents=True)
    port = _free_port()
    environment = {**os.environ, "ROOT_ACCESS_KEY": "tidewater", "ROOT_SECRET_KEY": "tidewater-secret"}
    process = subprocess.Popen(
        [binary, "--port", f"127.0.0.1:{port}", "posix", str(root)],
        env=environment,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
    )
    try:
        deadline = time.monotonic() + 20
        while True:
            try:
                socket.create_connection(("127.0.0.1", port), timeout=0.2).close()
                break
            except OSError:
                if process.poll() is not None or time.monotonic() > deadline:
                    pytest.fail("versitygw did not start")
                time.sleep(0.05)
        yield f"http://127.0.0.1:{port}"
    finally:
        process.terminate()
        process.wait(timeout=10)


@pytest.mark.engine_tier
def test_round_trip_against_versitygw(versitygw: str) -> None:
    store = S3Store(versitygw, "tidewater", "tidewater-secret")
    before_ms = int(time.time() * 1000) - 5_000
    payload = bytes(range(256)) * 8
    store.put("s3://bucket/t/data/a.bin", payload)
    store.put("s3://bucket/t/data/b.bin", b"b")
    store.put("s3://bucket/t1/c.bin", b"c")
    assert store.get("s3://bucket/t/data/a.bin") == payload
    assert store.get("s3a://bucket/t/data/a.bin") == payload
    assert store.get_range("s3://bucket/t/data/a.bin", 10, 20) == payload[10:30]
    assert store.get_range("s3://bucket/t/data/a.bin", len(payload) - 4, 100) == payload[-4:]
    assert store.get_range("s3://bucket/t/data/a.bin", len(payload) + 10, 5) == b""
    info = store.head("s3://bucket/t/data/a.bin")
    assert info.size_bytes == len(payload)
    assert info.created_ms >= before_ms
    assert store.exists("s3://bucket/t/data/b.bin")
    assert not store.exists("s3://bucket/t/data/missing")
    with pytest.raises(ObjectNotFoundError):
        store.get("s3://bucket/t/data/missing")
    with pytest.raises(ObjectNotFoundError):
        store.head("s3://bucket/t/data/missing")
    listed = [(i.path, i.size_bytes) for i in store.list("s3://bucket/t/")]
    assert listed == [("s3://bucket/t/data/a.bin", len(payload)), ("s3://bucket/t/data/b.bin", 1)]
    store.delete("s3://bucket/t/data/b.bin")
    store.delete("s3://bucket/t/data/b.bin")
    assert [i.path for i in store.list("s3://bucket/t/")] == ["s3://bucket/t/data/a.bin"]
