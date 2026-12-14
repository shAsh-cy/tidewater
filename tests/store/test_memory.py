import pytest

from tidewater.core.deterministic import ManualClock
from tidewater.core.errors import ObjectNotFoundError
from tidewater.core.protocols import ObjectStore
from tidewater.store.memory import InMemoryStore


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
