"""Everything in the engine that depends on "now" takes it from the injected clock.

Each test runs with the system clock frozen in 2001 and in 2041 and with the engine on the
real ``SystemClock``, as the command line wires it. The answer must not depend on the date:
ages, grace windows and plan ages are differences from the injected now.
"""

from __future__ import annotations

import json
from collections.abc import Iterator
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any, cast

import pytest
import time_machine

from tests.engine.support import Env
from tests.support.tables import DAY1, rows_on
from tidewater.core.deterministic import ManualClock
from tidewater.core.errors import RefusedError
from tidewater.core.outcome import OutcomeKind
from tidewater.core.types import OpKind
from tidewater.core.units import DAY_MS, HOUR_MS
from tidewater.engine.apply import apply
from tidewater.engine.inspect import inspect_table
from tidewater.engine.planner import plan
from tidewater.store.clock import SystemClock

DATES = [datetime(2001, 1, 1, tzinfo=UTC), datetime(2041, 6, 15, tzinfo=UTC)]
GRACE_MS = 3 * DAY_MS
COMMIT_MS = 1000
"""``Env.commit`` moves the clock on by this much after every commit."""


class TravelClock(SystemClock):
    """The real clock, on a system clock that only moves when the test moves it."""

    def __init__(self, traveller: time_machine.Traveller) -> None:
        self._traveller = traveller

    def advance(self, duration_ms: int) -> None:
        self._traveller.shift(timedelta(milliseconds=duration_ms))

    def sleep_ms(self, duration_ms: int) -> None:
        self.advance(duration_ms)


@pytest.fixture(params=DATES, ids=["2001", "2041"])
def dated(request: pytest.FixtureRequest, tmp_path: Path) -> Iterator[tuple[Env, int]]:
    """A warehouse whose engine, committer and store read the real clock at a frozen date."""
    moment: datetime = request.param
    with time_machine.travel(moment, tick=False) as traveller:
        env = Env(tmp_path / "env", clock=cast(ManualClock, TravelClock(traveller)))
        yield env, int(moment.timestamp() * 1000)
        env.raw_catalog.close()


def hourly(env: Env, appends: int = 4) -> tuple[str, list[int]]:
    identifier = env.create_table(partitioned=False)
    ids: list[int] = []
    for number in range(appends):
        env.append(identifier, rows_on(DAY1, [number]))
        ids.append(env.head(identifier))
        env.clock.advance(HOUR_MS)
    return identifier, ids


def test_the_frozen_system_clock_is_what_the_engine_reads(dated: tuple[Env, int]) -> None:
    env, started_ms = dated
    assert env.clock.now_ms() == started_ms
    identifier, ids = hourly(env, appends=2)
    stamps = [snapshot.timestamp_ms for snapshot in env.state(identifier).metadata.snapshots]
    assert stamps == [started_ms + COMMIT_MS, started_ms + HOUR_MS + 2 * COMMIT_MS]
    assert env.state(identifier).metadata.last_updated_ms == stamps[-1]
    assert len(ids) == 2


def test_expiry_by_age_removes_the_same_snapshots_at_any_date(dated: tuple[Env, int]) -> None:
    env, _started_ms = dated
    identifier, ids = hourly(env)
    outcome = env.run(identifier, OpKind.EXPIRE, older_than_age_ms=150 * 60_000, retain_last=1, allow_delete=True)
    assert outcome.kind is OutcomeKind.COMMITTED
    assert env.snapshot_ids(identifier) == ids[2:]


def test_expiry_by_timestamp_is_judged_against_the_injected_now(dated: tuple[Env, int]) -> None:
    env, started_ms = dated
    identifier, ids = hourly(env)
    cutoff = started_ms + 2 * HOUR_MS + 2 * COMMIT_MS + 1
    outcome = env.run(identifier, OpKind.EXPIRE, older_than_timestamp_ms=cutoff, retain_last=1, allow_delete=True)
    assert outcome.kind is OutcomeKind.COMMITTED
    assert env.snapshot_ids(identifier) == ids[2:]


def test_the_default_expiry_age_is_five_days_at_any_date(dated: tuple[Env, int]) -> None:
    env, _started_ms = dated
    identifier, ids = hourly(env)
    oldest_age_ms = 4 * HOUR_MS + 3 * COMMIT_MS
    env.clock.advance(5 * DAY_MS - oldest_age_ms - 1)
    assert env.run(identifier, OpKind.EXPIRE, allow_delete=True).kind is OutcomeKind.NOTHING_TO_DO
    env.clock.advance(2)
    assert env.run(identifier, OpKind.EXPIRE, allow_delete=True).kind is OutcomeKind.COMMITTED
    assert env.snapshot_ids(identifier) == ids[1:]


def test_a_ref_past_its_maximum_age_is_removed_at_any_date(dated: tuple[Env, int]) -> None:
    env, _started_ms = dated
    identifier, ids = hourly(env)
    env.tag(identifier, ids[0], "short", max_ref_age_ms=2 * HOUR_MS)
    env.tag(identifier, ids[1], "long", max_ref_age_ms=10 * DAY_MS)
    env.run(identifier, OpKind.EXPIRE, older_than_age_ms=0, retain_last=1, allow_delete=True)
    assert sorted(env.state(identifier).metadata.refs) == ["long", "main"]


def test_the_grace_window_is_an_age_at_any_date(dated: tuple[Env, int]) -> None:
    env, _started_ms = dated
    identifier, _ids = hourly(env, appends=2)
    orphan = f"{env.location(identifier)}/data/orphan.parquet"
    env.store.put(orphan, b"left behind")
    options: dict[str, Any] = {"allow_delete": True, "max_delete_fraction": 1.0}
    env.clock.advance(GRACE_MS - 1000)
    assert env.run(identifier, OpKind.ORPHANS, **options).kind is OutcomeKind.NOTHING_TO_DO
    env.clock.advance(2000)
    outcome = env.run(identifier, OpKind.ORPHANS, **options)
    assert outcome.kind is OutcomeKind.COMMITTED
    assert list(outcome.files_deleted) == [orphan]


def test_a_plan_ages_by_the_injected_clock_at_any_date(dated: tuple[Env, int]) -> None:
    env, started_ms = dated
    identifier, _ids = hourly(env)
    planned = plan(env.ctx(older_than_age_ms=HOUR_MS), identifier, (OpKind.EXPIRE,))
    assert planned.created_at_ms == started_ms + 4 * (HOUR_MS + COMMIT_MS)
    env.clock.advance(DAY_MS)
    assert len(apply(env.ctx(), planned, allow_delete=False)) == 1
    env.clock.advance(1)
    with pytest.raises(RefusedError, match="Plan again"):
        apply(env.ctx(), planned, allow_delete=True)


def test_audit_records_and_health_ages_carry_the_injected_now(dated: tuple[Env, int]) -> None:
    env, started_ms = dated
    identifier, _ids = hourly(env)
    health = inspect_table(env.ctx(), identifier)
    assert (health.oldest_snapshot_age_ms, health.newest_snapshot_age_ms) == (4 * HOUR_MS + 3 * COMMIT_MS, HOUR_MS)
    env.run(identifier, OpKind.EXPIRE, older_than_age_ms=0, retain_last=1, allow_delete=True)
    records = [json.loads(line) for line in env.audit.lines(identifier)]
    assert records
    assert {record["ts_ms"] for record in records} == {started_ms + 4 * (HOUR_MS + COMMIT_MS)}
