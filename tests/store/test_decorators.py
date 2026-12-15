import pytest

from tests.support.faults import ScriptedFaults
from tests.support.meters import RecordingMeter
from tidewater.core.deterministic import ManualClock
from tidewater.core.errors import ObjectNotFoundError, PermanentStoreError, TransientStoreError
from tidewater.core.protocols import ObjectStore, StoreOp
from tidewater.store.decorators import CountingStore, FaultyStore, VirtualClockStore
from tidewater.store.memory import InMemoryStore


def test_virtual_clock_store_reports_the_injected_time() -> None:
    inner_clock = ManualClock(5)
    clock = ManualClock(1_000)
    store = VirtualClockStore(InMemoryStore(inner_clock), clock)
    assert isinstance(store, ObjectStore)
    store.put("mem://t/a", b"a")
    clock.advance(50)
    store.put("mem://t/b", b"bb")
    assert store.head("mem://t/a").created_ms == 1_000
    assert store.head("mem://t/b").created_ms == 1_050
    assert [(i.path, i.created_ms, i.size_bytes) for i in store.list("mem://t/")] == [
        ("mem://t/a", 1_000, 1),
        ("mem://t/b", 1_050, 2),
    ]
    assert store.get("mem://t/b") == b"bb"
    assert store.get_range("mem://t/b", 1, 1) == b"b"
    assert store.exists("mem://t/a")


def test_virtual_clock_store_falls_back_to_the_inner_time_for_unseen_objects() -> None:
    inner = InMemoryStore(ManualClock(5))
    inner.put("mem://t/old", b"x")
    store = VirtualClockStore(inner, ManualClock(1_000))
    assert store.head("mem://t/old").created_ms == 5
    assert next(iter(store.list("mem://t/"))).created_ms == 5
    store.put("mem://t/old", b"y")
    assert store.head("mem://t/old").created_ms == 1_000
    assert next(iter(store.list("mem://t/"))).created_ms == 1_000


def test_virtual_clock_store_forgets_deleted_objects() -> None:
    inner = InMemoryStore(ManualClock(5))
    store = VirtualClockStore(inner, ManualClock(1_000))
    store.put("mem://t/a", b"x")
    store.delete("mem://t/a")
    assert not store.exists("mem://t/a")
    inner.put("mem://t/a", b"x")
    assert store.head("mem://t/a").created_ms == 5


def test_virtual_clock_store_treats_local_forms_as_one_object() -> None:
    inner = InMemoryStore(ManualClock(5))
    inner.put("/w/t/a", b"x")
    clock = ManualClock(42)
    store = VirtualClockStore(inner, clock)
    store.put("file:///w/t/a", b"x")
    assert store.head("/w/t/a").created_ms == 42
    clock.advance(1)
    store.put("file:/w/t/a", b"x")
    assert store.head("/w/t/a").created_ms == 43


def test_counting_store_records_each_request_kind() -> None:
    meter = RecordingMeter()
    store = CountingStore(InMemoryStore(), meter)
    assert isinstance(store, ObjectStore)
    store.put("mem://t/a", b"hello")
    assert store.get("mem://t/a") == b"hello"
    assert store.get_range("mem://t/a", 1, 3) == b"ell"
    assert store.head("mem://t/a").size_bytes == 5
    assert store.exists("mem://t/a")
    assert [i.path for i in store.list("mem://t/")] == ["mem://t/a"]
    store.delete("mem://t/a")
    assert [(op, path, nbytes) for op, path, nbytes, _operation, _stage in meter.records] == [
        (StoreOp.PUT, "mem://t/a", 5),
        (StoreOp.GET, "mem://t/a", 5),
        (StoreOp.GET, "mem://t/a", 3),
        (StoreOp.HEAD, "mem://t/a", 0),
        (StoreOp.HEAD, "mem://t/a", 0),
        (StoreOp.LIST, "mem://t/", 0),
        (StoreOp.DELETE, "mem://t/a", 0),
    ]


def test_counting_store_records_failed_requests() -> None:
    meter = RecordingMeter()
    store = CountingStore(InMemoryStore(), meter)
    with pytest.raises(ObjectNotFoundError):
        store.get("mem://t/missing")
    assert [(op, nbytes) for op, _path, nbytes, _operation, _stage in meter.records] == [(StoreOp.GET, 0)]


@pytest.mark.parametrize(("objects", "expected_lists"), [(0, 1), (1, 1), (1000, 1), (1001, 2), (2500, 3)])
def test_counting_store_counts_one_list_per_thousand_results(objects: int, expected_lists: int) -> None:
    inner = InMemoryStore()
    for index in range(objects):
        inner.put(f"mem://t/{index:05d}", b"")
    meter = RecordingMeter()
    store = CountingStore(inner, meter)
    assert len(list(store.list("mem://t/"))) == objects
    assert meter.count(StoreOp.LIST) == expected_lists


def test_faulty_store_asks_the_policy_before_each_request() -> None:
    policy = ScriptedFaults()
    store = FaultyStore(InMemoryStore(), policy)
    assert isinstance(store, ObjectStore)
    store.put("mem://t/a", b"abc")
    store.get("mem://t/a")
    store.get_range("mem://t/a", 0, 1)
    store.head("mem://t/a")
    store.exists("mem://t/a")
    list(store.list("mem://t/"))
    store.delete("mem://t/a")
    assert policy.seen == [
        (StoreOp.PUT, "mem://t/a"),
        (StoreOp.GET, "mem://t/a"),
        (StoreOp.GET, "mem://t/a"),
        (StoreOp.HEAD, "mem://t/a"),
        (StoreOp.HEAD, "mem://t/a"),
        (StoreOp.LIST, "mem://t/"),
        (StoreOp.DELETE, "mem://t/a"),
    ]


def test_faulty_store_raises_what_the_policy_raises_and_skips_the_request() -> None:
    policy = ScriptedFaults()
    inner = InMemoryStore()
    store = FaultyStore(inner, policy)
    policy.fail_next(StoreOp.PUT, "a", TransientStoreError("injected"))
    with pytest.raises(TransientStoreError):
        store.put("mem://t/a", b"x")
    assert not inner.exists("mem://t/a")
    store.put("mem://t/a", b"x")
    policy.fail_next(StoreOp.LIST, "t", PermanentStoreError("injected"))
    with pytest.raises(PermanentStoreError):
        list(store.list("mem://t/"))
    policy.fail_next(StoreOp.DELETE, "a", RuntimeError("harness exception"))
    with pytest.raises(RuntimeError):
        store.delete("mem://t/a")
    assert inner.exists("mem://t/a")
