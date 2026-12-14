"""What the adapters, the engine-tier world and the commands compute from "now" comes from
the injected clock: with the real ``SystemClock`` and the system clock frozen in 2001 and in
2041, an age stays the same age and a cutoff time is counted back from the frozen now.

The third-party engines themselves read their own wall clock. That cannot be injected, which
is why they are handed ages and not times wherever they accept an age (docs/adr/0093).
"""

from __future__ import annotations

from collections.abc import Iterator
from datetime import UTC, datetime
from pathlib import Path
from types import SimpleNamespace
from typing import Any, cast

import pytest
import time_machine

from tests.adapters.test_engines import REST
from tidewater.adapters import iceberg_go as ig
from tidewater.adapters import zamboni as zb
from tidewater.adapters.options import expiry_age_ms
from tidewater.cli.published import timestamp
from tidewater.core.protocols import MaintenanceRequest
from tidewater.core.types import OpKind
from tidewater.harness.engine_world import EngineWorld
from tidewater.report import build
from tidewater.store.clock import SystemClock

DAY_MS = 86_400_000
DATES = {"2001": datetime(2001, 1, 1, tzinfo=UTC), "2041": datetime(2041, 6, 15, 12, 30, tzinfo=UTC)}
STAMPS = {"2001": "2001-01-01T00:00:00Z", "2041": "2041-06-15T12:30:00Z"}


@pytest.fixture(params=sorted(DATES))
def frozen(request: pytest.FixtureRequest) -> Iterator[tuple[str, int]]:
    """The system clock frozen at one of the two dates: its label and its time in ms."""
    moment = DATES[request.param]
    with time_machine.travel(moment, tick=False):
        yield request.param, int(moment.timestamp() * 1000)


def expire(**options: int) -> MaintenanceRequest:
    return MaintenanceRequest("ns.t", OpKind.EXPIRE, options=options)


def test_the_system_clock_is_the_frozen_date(frozen: tuple[str, int]) -> None:
    _label, now_ms = frozen
    assert SystemClock().now_ms() == now_ms


def test_an_age_is_the_same_age_and_a_time_is_counted_back_from_now(frozen: tuple[str, int]) -> None:
    _label, now_ms = frozen
    clock = SystemClock()
    assert expiry_age_ms({"older_than_age_ms": 3 * DAY_MS}, clock.now_ms()) == 3 * DAY_MS
    assert expiry_age_ms({"older_than_timestamp_ms": now_ms - 2 * DAY_MS}, clock.now_ms()) == 2 * DAY_MS
    assert expiry_age_ms({"older_than_ms": now_ms - 5}, clock.now_ms()) == 5
    assert expiry_age_ms({}, clock.now_ms()) is None


def test_zamboni_is_handed_the_same_days_at_any_date(frozen: tuple[str, int], tmp_path: Path) -> None:
    _label, now_ms = frozen
    engine = zb.ZamboniEngine(
        REST, tmp_path / "sandbox", SystemClock(), binary=Path("/opt/zamboni"), version="0.8.1", timeout_s=30
    )
    by_age = engine.command(expire(older_than_age_ms=3 * DAY_MS))
    assert by_age[-3:] == ["--max-snapshot-age-days", "3", "--yes"]
    by_time = engine.command(expire(older_than_timestamp_ms=now_ms - DAY_MS - 1))
    assert by_time[-3:] == ["--max-snapshot-age-days", "2", "--yes"]
    orphans = MaintenanceRequest("ns.t", OpKind.ORPHANS, options={"grace_ms": 3 * DAY_MS, "allow_delete": False})
    assert engine.command(orphans)[-2:] == ["--older-than-days", "3"]


def test_iceberg_go_is_handed_the_same_duration_at_any_date(frozen: tuple[str, int], tmp_path: Path) -> None:
    _label, now_ms = frozen
    engine = ig.IcebergGoEngine(
        REST, tmp_path / "sandbox", SystemClock(), binary=Path("/opt/iceberg"), version="v0.8.0", timeout_s=30
    )
    assert engine.command(expire(older_than_age_ms=4001))[3:6] == ["--older-than", "5s", "--yes"]
    assert engine.command(expire(older_than_timestamp_ms=now_ms - 2500))[3:6] == ["--older-than", "3s", "--yes"]


class NamedEngine:
    def __init__(self, name: str) -> None:
        self.name = name


def handed(engine: str, options: dict[str, Any], offset_ms: int) -> dict[str, Any]:
    """What the engine-tier world hands ``engine`` after the harness advanced by ``offset_ms``."""
    world = object.__new__(EngineWorld)
    world._opened = cast(Any, SimpleNamespace(offset_ms=offset_ms))
    world._real = SystemClock()
    request = MaintenanceRequest("db.t", OpKind.EXPIRE, options=options)
    return dict(world._for_engine(cast(Any, NamedEngine(engine)), request).options)


def test_the_engine_tier_world_shortens_ages_the_same_way_at_any_date(frozen: tuple[str, int]) -> None:
    _label, now_ms = frozen
    two_days = {"older_than_age_ms": 2 * DAY_MS}
    assert handed("zamboni", two_days, DAY_MS) == {"older_than_age_ms": DAY_MS}
    assert handed("tidewater", two_days, 5 * DAY_MS) == {"older_than_age_ms": 0}
    assert handed("pyiceberg", two_days, DAY_MS) == {"older_than_timestamp_ms": now_ms - DAY_MS}
    grace = {"grace_ms": 3 * DAY_MS}
    assert handed("iceberg-go", grace, DAY_MS) == {"grace_ms": 2 * DAY_MS}


def test_published_timestamps_are_the_injected_now(frozen: tuple[str, int]) -> None:
    label, now_ms = frozen
    assert timestamp(SystemClock()) == STAMPS[label]
    assert build.timestamp(SystemClock().now_ms()) == STAMPS[label]
    assert build.timestamp(now_ms + 999) == STAMPS[label]
