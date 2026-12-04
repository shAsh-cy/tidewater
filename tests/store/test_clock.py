from tidewater.store.clock import SystemClock, SystemIds


def test_system_clock_reads_time_and_sleeps() -> None:
    clock = SystemClock()
    before = clock.now_ms()
    clock.sleep_ms(2)
    clock.sleep_ms(0)
    assert clock.now_ms() >= before + 1
    assert before > 1_700_000_000_000


def test_system_ids_are_well_formed_and_distinct() -> None:
    ids = SystemIds()
    first, second = ids.uuid(), ids.uuid()
    assert first != second
    assert len(first) == 36
    snapshot_ids = {ids.snapshot_id() for _ in range(50)}
    assert len(snapshot_ids) == 50
    assert all(0 < value < 2**63 for value in snapshot_ids)
    assert len(ids.attempt_id()) == 16
    assert ids.attempt_id() != ids.attempt_id()
    assert 0.0 <= ids.random() < 1.0
