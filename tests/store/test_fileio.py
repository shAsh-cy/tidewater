import gc
import io
from pathlib import Path

import pyarrow as pa
import pyarrow.parquet as pq
import pytest
from pyiceberg.io import FileIO

from tests.support.faults import ScriptedFaults
from tests.support.meters import RecordingMeter
from tidewater.core.errors import ObjectNotFoundError, TransientStoreError
from tidewater.core.protocols import StoreOp
from tidewater.store.decorators import CountingStore, FaultyStore
from tidewater.store.fileio import BytesInputFile, RangeReader, StoreFileIO, open_input
from tidewater.store.local import LocalStore
from tidewater.store.memory import InMemoryStore


def counted() -> tuple[CountingStore, RecordingMeter]:
    meter = RecordingMeter()
    return CountingStore(InMemoryStore(), meter), meter


def test_small_file_costs_one_get_and_no_head() -> None:
    store, meter = counted()
    store.put("mem://t/a", b"0123456789")
    meter.records.clear()
    reader = open_input(store, "mem://t/a")
    assert reader.readable()
    assert reader.seekable()
    assert reader.seek(0, io.SEEK_END) == 10
    assert reader.seek(-4, io.SEEK_END) == 6
    assert reader.read(100) == b"6789"
    assert reader.read(1) == b""
    reader.seek(2)
    assert reader.read(3) == b"234"
    assert reader.seek(1, io.SEEK_CUR) == 6
    assert reader.tell() == 6
    assert reader.read() == b"6789"
    assert meter.ops() == [StoreOp.GET]


def test_large_file_reads_by_range_with_a_head_for_the_size() -> None:
    store, meter = counted()
    payload = bytes(range(256)) * 40
    store.put("mem://t/big", payload)
    meter.records.clear()
    reader = RangeReader(store, "mem://t/big", read_ahead=100)
    assert reader.size() == len(payload)
    reader.seek(-8, io.SEEK_END)
    assert reader.read(8) == payload[-8:]
    reader.seek(1000)
    assert reader.read(500) == payload[1000:1500]
    assert reader.read(50) == payload[1500:1550]
    reader.seek(0)
    assert reader.readall() == payload
    assert meter.count(StoreOp.HEAD) == 1
    assert meter.count(StoreOp.GET) > 3
    buffer = bytearray(16)
    reader.seek(32)
    assert reader.readinto(buffer) == 16
    assert bytes(buffer) == payload[32:48]


def test_reading_past_the_end_returns_nothing() -> None:
    store, _meter = counted()
    store.put("mem://t/a", b"x" * 300)
    reader = RangeReader(store, "mem://t/a", read_ahead=100)
    reader.seek(5000)
    assert reader.read(10) == b""
    assert reader.size() == 300


def test_seek_rejects_bad_arguments() -> None:
    store, _meter = counted()
    store.put("mem://t/a", b"abc")
    reader = open_input(store, "mem://t/a")
    with pytest.raises(ValueError, match="negative"):
        reader.seek(-1)
    with pytest.raises(ValueError, match="whence"):
        reader.seek(0, 7)


def test_open_input_raises_not_found() -> None:
    store, _meter = counted()
    with pytest.raises(ObjectNotFoundError):
        open_input(store, "mem://t/missing")


def test_open_input_serves_parquet(tmp_path: Path) -> None:
    store = LocalStore()
    table = pa.table({"k": pa.array(range(5000), pa.int64()), "v": pa.array([str(i) for i in range(5000)])})
    sink = io.BytesIO()
    pq.write_table(table, sink, row_group_size=1000)
    path = f"file://{tmp_path}/t/a.parquet"
    store.put(path, sink.getvalue())
    for read_ahead in (64, 1 << 20):
        with open_input(store, path, read_ahead=read_ahead) as source:
            assert pq.ParquetFile(source).read().equals(table)


def test_store_file_io_round_trip_and_counts() -> None:
    store, meter = counted()
    file_io = StoreFileIO(store)
    assert isinstance(file_io, FileIO)
    assert file_io.store is store
    output = file_io.new_output("mem://t/meta.json")
    assert not output.exists()
    with output.create() as stream:
        stream.write(b"{}")
    assert output.exists()
    assert len(output) == 2
    with pytest.raises(FileExistsError):
        output.create()
    with output.create(overwrite=True) as stream:
        stream.write(b"[1]")
    source = output.to_input_file()
    assert source.location == "mem://t/meta.json"
    assert source.exists()
    assert len(source) == 3
    with source.open() as stream:
        assert stream.read() == b"[1]"
    assert meter.count(StoreOp.PUT) == 2
    file_io.delete(source)
    assert not store.exists("mem://t/meta.json")
    with file_io.new_output("mem://t/x").create() as stream:
        stream.write(b"x")
    file_io.delete("mem://t/x")
    assert not store.exists("mem://t/x")


def test_output_stream_stores_nothing_when_the_block_raises() -> None:
    store, _meter = counted()
    file_io = StoreFileIO(store)

    def failing_write() -> None:
        with file_io.new_output("mem://t/partial").create() as stream:
            stream.write(b"half")
            raise RuntimeError("writer failed")

    with pytest.raises(RuntimeError):
        failing_write()
    assert not store.exists("mem://t/partial")


def test_output_stream_close_is_idempotent() -> None:
    store, meter = counted()
    stream = StoreFileIO(store).new_output("mem://t/a").create()
    stream.write(b"abc")
    stream.close()
    stream.close()
    assert meter.count(StoreOp.PUT) == 1
    assert store.get("mem://t/a") == b"abc"


def test_a_failed_put_is_not_repeated_by_a_later_close() -> None:
    """Spec review L2: the put failed, the caller cleaned up, and the finalizer's second
    ``close`` stored the object again."""
    inner = InMemoryStore()
    faults = ScriptedFaults()
    stream = StoreFileIO(FaultyStore(inner, faults)).new_output("mem://t/snap").create()
    stream.write(b"abc")
    faults.fail_next(StoreOp.PUT, "snap", TransientStoreError("injected"))
    with pytest.raises(TransientStoreError):
        stream.close()
    assert isinstance(stream, io.BytesIO)
    assert stream.closed
    stream.close()
    del stream
    gc.collect()
    assert not inner.exists("mem://t/snap")
    assert [op for op, _path in faults.seen] == [StoreOp.HEAD, StoreOp.PUT]


def test_missing_input_raises_file_not_found_for_pyiceberg() -> None:
    store, _meter = counted()
    with pytest.raises(FileNotFoundError):
        StoreFileIO(store).new_input("mem://t/missing").open()


def test_bytes_input_file() -> None:
    source = BytesInputFile("mem://t/a", b"abcdef")
    assert len(source) == 6
    assert source.exists()
    with source.open() as stream:
        stream.seek(2)
        assert stream.read() == b"cdef"


PAYLOAD = bytes(range(256)) * 40


def big() -> tuple[CountingStore, RecordingMeter]:
    store, meter = counted()
    store.put("mem://t/big", PAYLOAD)
    meter.records.clear()
    return store, meter


def test_a_known_size_within_the_read_ahead_is_one_get_of_the_whole_object() -> None:
    store, meter = big()
    reader = open_input(store, "mem://t/big", size=len(PAYLOAD))
    assert reader.seek(-8, io.SEEK_END) == len(PAYLOAD) - 8
    assert reader.read(8) == PAYLOAD[-8:]
    reader.seek(0)
    assert reader.readall() == PAYLOAD
    assert reader.read(1) == b""
    assert meter.ops() == [StoreOp.GET]
    assert meter.records[0][2] == len(PAYLOAD)


def test_a_known_size_above_the_read_ahead_starts_with_the_tail_and_needs_no_head() -> None:
    store, meter = big()
    reader = RangeReader(store, "mem://t/big", read_ahead=100, size=len(PAYLOAD))
    assert reader.size() == len(PAYLOAD)
    reader.seek(-8, io.SEEK_END)
    assert reader.read(8) == PAYLOAD[-8:]
    assert meter.ops() == [StoreOp.GET]
    assert meter.records[0][2] == 100
    reader.seek(1000)
    assert reader.read(150) == PAYLOAD[1000:1150]
    assert meter.ops() == [StoreOp.GET, StoreOp.GET]


@pytest.mark.parametrize("declared", [len(PAYLOAD) - 1, len(PAYLOAD) + 1, 1, 10 * len(PAYLOAD), 0, -5])
@pytest.mark.parametrize("read_ahead", [100, 1 << 20])
def test_a_wrong_declared_size_is_never_taken_for_the_size(declared: int, read_ahead: int) -> None:
    """The size in a manifest entry is metadata and may be wrong. The reader must still
    return the object's own bytes and its own length."""
    store, meter = big()
    reader = RangeReader(store, "mem://t/big", read_ahead=read_ahead, size=declared)
    assert reader.seek(0, io.SEEK_END) == len(PAYLOAD)
    reader.seek(-8, io.SEEK_END)
    assert reader.read(8) == PAYLOAD[-8:]
    reader.seek(0)
    assert reader.readall() == PAYLOAD
    assert meter.count(StoreOp.HEAD) <= 1


def test_a_missing_object_raises_at_open_with_a_known_size_too() -> None:
    store, _meter = counted()
    for size in (10, 1 << 30):
        with pytest.raises(ObjectNotFoundError):
            RangeReader(store, "mem://t/none", read_ahead=100, size=size)


def test_a_written_file_reports_its_length_without_a_head() -> None:
    store, meter = counted()
    file_io = StoreFileIO(store)
    output = file_io.new_output("mem://t/out.bin")
    with output.create(overwrite=True) as stream:
        stream.write(b"twelve bytes")
    meter.records.clear()
    assert len(output) == 12
    assert meter.ops() == []
    assert len(file_io.new_output("mem://t/out.bin")) == 12
    assert meter.ops() == [StoreOp.HEAD]
