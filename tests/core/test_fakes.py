import pytest

from tidewater.core.errors import ObjectNotFoundError
from tidewater.core.fakes import InMemoryStore, ManualClock, NullMeter, SeededIds
from tidewater.core.protocols import ObjectStore, Stage, StoreOp


def test_manual_clock_moves_only_forward() -> None:
    clock = ManualClock(10)
    clock.sleep_ms(5)
    assert clock.now_ms() == 15
    with pytest.raises(ValueError, match="backwards"):
        clock.advance(-1)


def test_seeded_ids_are_deterministic_and_distinct() -> None:
    a, b = SeededIds(1), SeededIds(1)
    first = (a.uuid(), a.snapshot_id(), a.attempt_id(), a.random())
    assert first == (b.uuid(), b.snapshot_id(), b.attempt_id(), b.random())
    assert a.uuid() != first[0]
    assert 0 < first[1] < 2**63
    assert 0.0 <= first[3] < 1.0
    assert SeededIds(2).uuid() != first[0]


def test_in_memory_store_round_trip() -> None:
    clock = ManualClock(100)
    store = InMemoryStore(clock)
    assert isinstance(store, ObjectStore)
    store.put("mem://t/a", b"hello")
    clock.advance(1)
    store.put("mem://t/b", b"xy")
    store.put("mem://u/c", b"z")
    assert store.get("mem://t/a") == b"hello"
    assert store.get_range("mem://t/a", 1, 3) == b"ell"
    assert store.head("mem://t/b").created_ms == 101
    assert [o.path for o in store.list("mem://t/")] == ["mem://t/a", "mem://t/b"]
    assert store.exists("mem://u/c")
    store.delete("mem://u/c")
    store.delete("mem://u/c")
    assert not store.exists("mem://u/c")
    with pytest.raises(ObjectNotFoundError):
        store.get("mem://u/c")


def test_null_meter_accepts_calls() -> None:
    meter = NullMeter()
    with meter.scope("compact", Stage.READ):
        meter.record(StoreOp.GET, "p", 1, 1)
