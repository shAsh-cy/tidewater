import pytest

from tidewater.core.deterministic import ManualClock, SeededIds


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
