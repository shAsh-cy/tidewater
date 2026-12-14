"""No time in a model-tier table comes from the wall clock.

PyIceberg stamps a snapshot built by its own snapshot producer, the ``last-updated-ms`` of a
commit that adds no snapshot and the snapshot log entry of a rollback with the real time. A
run then depends on the date it is made: an expiry sees such a snapshot as older or younger
than it is on the virtual clock.
"""

from __future__ import annotations

import datetime as datetime_module
import hashlib
import shutil
import time
import types
from datetime import UTC, datetime, tzinfo
from pathlib import Path

import pytest

from tests.harness.conftest import WorldMaker
from tests.harness.engines import correct_engine
from tidewater.core.protocols import DeleteMode
from tidewater.core.types import OpKind
from tidewater.harness import ops
from tidewater.harness.faults import FaultKind
from tidewater.harness.readers import DuckDBReader
from tidewater.harness.reference import reference_engine
from tidewater.harness.workloads import MS_PER_DAY, MS_PER_MINUTE
from tidewater.harness.world import World

FAR_FUTURE = datetime(2100, 1, 1, tzinfo=UTC)
FAR_PAST = datetime(2001, 1, 1, tzinfo=UTC)

EXPIRE = {"older_than_age_ms": 0, "retain_last": 1, "allow_delete": True}
CLEAN = {"max_delete_fraction": 1.0, "allow_delete": True, "grace_ms": 3 * MS_PER_DAY}


def set_wall_clock(monkeypatch: pytest.MonkeyPatch, moment: datetime) -> None:
    """Make every wall-clock read PyIceberg does return ``moment``."""

    class Frozen(datetime):
        @classmethod
        def now(cls, tz: tzinfo | None = None) -> Frozen:
            return cls.fromtimestamp(moment.timestamp(), tz)

    monkeypatch.setattr(time, "time", moment.timestamp)
    monkeypatch.setattr("pyiceberg.table.update.datetime", Frozen)
    shim = types.ModuleType("datetime")
    shim.__dict__.update(vars(datetime_module))
    shim.__dict__["datetime"] = Frozen
    monkeypatch.setattr("pyiceberg.table.metadata.datetime", shim)


def every_writer_path() -> list[ops.Op]:
    """Each way a snapshot or a metadata version comes to be in the model tier."""
    interloper = ops.arm(FaultKind.CONFLICT, action=ops.tag("late", back=1))
    return [
        ops.append(1, 8, days=[0], files=2),
        ops.append(9, 8, days=[0, 1], files=2, via=ops.VIA_PYICEBERG),
        ops.stage(1, 17, 6, days=[1]),
        ops.commit_staged(1),
        ops.delete([2, 3]),
        ops.upsert([4, 5], mode=DeleteMode.EQUALITY),
        ops.tag("release"),
        ops.branch("audit", back=1),
        ops.append(30, 6, days=[0, 2], files=2, writer=1),
        ops.move_ref("audit"),
        ops.plant("stray"),
        ops.hostile("outside"),
        ops.hostile("trailing-slash"),
        ops.neighbour("nested"),
        ops.neighbour("none"),
        ops.start(1, OpKind.COMPACT),
        ops.finish(1),
        interloper,
        ops.start(2, OpKind.EXPIRE, options=EXPIRE),
        ops.finish(2),
        ops.drop_files(2),
        ops.start(3, OpKind.DANGLING),
        ops.finish(3),
        ops.append(40, 4, days=[1]),
        ops.rollback(1),
        ops.drop_ref("release"),
        ops.start(4, OpKind.EXPIRE, options=EXPIRE),
        ops.finish(4),
        ops.start(5, OpKind.ORPHANS, options=CLEAN),
        ops.finish(5),
    ]


def tables(world: World) -> list[str]:
    return [world.table, *(item.identifier for item in world.neighbours)]


def times_in(world: World) -> dict[str, int]:
    """Every time the metadata of the world's tables holds, by what holds it."""
    found: dict[str, int] = {}
    for table in tables(world):
        metadata = world.catalog.load(table).metadata
        found[f"{table} last-updated-ms"] = metadata.last_updated_ms
        found.update({f"{table} snapshot {s.snapshot_id}": s.timestamp_ms for s in metadata.snapshots})
        for entry in metadata.snapshot_log:
            found[f"{table} snapshot-log {entry.snapshot_id} at {entry.timestamp_ms}"] = entry.timestamp_ms
        for version in metadata.metadata_log:
            found[f"{table} metadata-log {version.metadata_file.rsplit('/', 1)[-1]}"] = version.timestamp_ms
    return found


class TestEveryTimeIsVirtual:
    def test_each_snapshot_carries_the_virtual_time_of_its_commit(
        self, make_world: WorldMaker, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        set_wall_clock(monkeypatch, FAR_FUTURE)
        world = make_world([reference_engine, reference_engine])
        started = world.clock.now_ms()
        seen = times_in(world)
        assert set(seen.values()) == {started}
        kinds: set[str] = set()
        for op in every_writer_path():
            world.apply(ops.advance(MS_PER_MINUTE))
            before = world.clock.now_ms()
            result = world.apply(op)
            if not result.skipped:
                kinds.add(op.kind)
            now = times_in(world)
            fresh = {name: stamp for name, stamp in now.items() if seen.get(name) != stamp}
            # The committer keeps a snapshot later than its parent, one millisecond per snapshot.
            allowed = range(before, world.clock.now_ms() + len(fresh) + 1)
            # A metadata log entry holds the time of the version it names, which is earlier.
            earlier = range(started, allowed.stop)
            wrong = {
                name: stamp
                for name, stamp in fresh.items()
                if stamp not in (earlier if "metadata-log" in name else allowed)
            }
            assert wrong == {}, op.kind
            seen = now
        assert kinds >= {"append", "delete", "upsert", "tag", "branch", "move-ref", "drop-ref", "rollback"}
        assert kinds >= {"hostile", "neighbour", "plant", "drop-files", "commit-staged", "start", "finish"}
        assert len(world.state().metadata.snapshots) >= 2

    def test_no_stored_object_is_dated_by_the_wall_clock(
        self, make_world: WorldMaker, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        set_wall_clock(monkeypatch, FAR_FUTURE)
        world = make_world([reference_engine, reference_engine])
        started = world.clock.now_ms()
        for op in every_writer_path():
            world.apply(ops.advance(MS_PER_MINUTE))
            world.apply(op)
        location = world.state().metadata.location
        dated = {info.path: info.created_ms for info in world.store.list(location)}
        assert dated
        assert {path: at for path, at in dated.items() if not started <= at <= world.clock.now_ms()} == {}


def comparable(path: Path) -> bytes:
    """The bytes of a stored object. An Avro file ends with its 16-byte sync marker, which
    also closes its header; PyIceberg's own snapshot producer draws it with ``os.urandom``
    (docs/adr/0090), so the marker is blanked. Everything else is compared as it is."""
    data = path.read_bytes()
    return data.replace(data[-16:], bytes(16)) if path.suffix == ".avro" else data


class TestTheDateOfTheRunDoesNotMatter:
    SCRIPT = (
        ops.append(1, 8, days=[0], files=2),
        ops.append(9, 8, days=[0], files=2, via=ops.VIA_PYICEBERG),
        ops.delete([2, 3]),
        ops.tag("release", back=1),
        ops.hostile("outside"),
        ops.rollback(1),
        ops.advance(5 * MS_PER_DAY),
        ops.start(1, OpKind.EXPIRE, options=EXPIRE),
        ops.finish(1),
        ops.read(),
    )

    def outcome(self, root: Path, duckdb_reader: DuckDBReader) -> tuple[object, ...]:
        """Run the script in a fresh warehouse at ``root``: what was judged, every time in the
        metadata, and every stored object with a digest of its bytes."""
        shutil.rmtree(root, ignore_errors=True)
        world = World(root, [correct_engine], duckdb_reader=duckdb_reader)
        try:
            for op in self.SCRIPT:
                world.apply(op)
            violations = [(violation.invariant, violation.step, violation.summary) for violation in world.violations]
            stamps = sorted(times_in(world).items())
            steps = [dict(step) for step in world.steps]
        finally:
            world.close()
        warehouse = root / "warehouse"
        objects = {
            str(path.relative_to(warehouse)): hashlib.sha256(comparable(path)).hexdigest()
            for path in sorted(warehouse.rglob("*"))
            if path.is_file()
        }
        return violations, stamps, steps, objects

    def test_a_hostile_script_ends_the_same_in_the_far_past_and_the_far_future(
        self, tmp_path: Path, duckdb_reader: DuckDBReader, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        """Same verdicts, same times, and the same bytes under the same names in storage."""
        set_wall_clock(monkeypatch, FAR_PAST)
        early = self.outcome(tmp_path / "w", duckdb_reader)
        set_wall_clock(monkeypatch, FAR_FUTURE)
        late = self.outcome(tmp_path / "w", duckdb_reader)
        assert early == late
        violations, objects = early[0], early[3]
        assert isinstance(violations, list)
        assert isinstance(objects, dict)
        assert ("I4", 8) in [(invariant, step) for invariant, step, _summary in violations]
        assert len(objects) >= 10
