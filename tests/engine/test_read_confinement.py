"""Reads follow table metadata only inside the table location (security review M3)."""

from __future__ import annotations

import pytest
from pyiceberg.table.update import AddSnapshotUpdate, SetSnapshotRefUpdate

from tests.engine.support import Env
from tests.support.tables import DAY1, rows_on
from tidewater.core.errors import PathSafetyError
from tidewater.core.outcome import OutcomeKind
from tidewater.core.protocols import StoreOp
from tidewater.core.types import OpKind
from tidewater.iceberg import compat
from tidewater.iceberg.metadata import MetadataReader, load_view
from tidewater.iceberg.reachability import reachable
from tidewater.store.decorators import FaultyStore


def table_pointing_at_another(env: Env) -> tuple[str, str]:
    """``db.evil`` has one snapshot whose manifest list is the one of ``db.victim``."""
    victim = env.create_table("victim", partitioned=False)
    for key in range(4):
        env.append(victim, rows_on(DAY1, [100 + key]))
    evil = env.create_table("evil", partitioned=False)
    theirs = env.state(victim).metadata.current_snapshot()
    assert theirs is not None
    snapshot = theirs.model_copy(update={"snapshot_id": 4242, "parent_snapshot_id": None})
    ref = SetSnapshotRefUpdate.model_validate({"ref-name": "main", "type": "branch", "snapshot-id": 4242})
    env.catalog.commit(evil, (), (AddSnapshotUpdate(snapshot=snapshot), ref))
    return evil, victim


class Requests:
    """A store policy that fails nothing and remembers every path that was asked for."""

    def __init__(self) -> None:
        self.paths: list[str] = []

    def before(self, _op: StoreOp, path: str) -> None:
        self.paths.append(path)

    def into(self, part: str) -> list[str]:
        return [path for path in self.paths if part in path]


def test_metadata_that_points_into_another_table_is_not_read(env: Env) -> None:
    evil, victim = table_pointing_at_another(env)
    state = env.state(evil)
    requests = Requests()
    store = FaultyStore(env.store, requests)
    with pytest.raises(PathSafetyError, match="outside the table location"):
        reachable(state, store)
    with pytest.raises(PathSafetyError):
        load_view(state, store)
    with pytest.raises(PathSafetyError):
        env.own_keys(evil)
    assert requests.paths == []
    assert env.own_keys(victim) == [100, 101, 102, 103]


@pytest.mark.parametrize("op", [OpKind.COMPACT, OpKind.EXPIRE, OpKind.ORPHANS, OpKind.DANGLING])
def test_no_operation_reads_or_writes_through_such_metadata(env: Env, op: OpKind) -> None:
    evil, victim = table_pointing_at_another(env)
    stored = env.stored(victim) | env.stored(evil)
    env.clock.advance(10 * 24 * 3_600_000)
    requests = Requests()
    ctx = env.ctx(store=FaultyStore(env.store, requests), allow_delete=True, older_than_ms=0)
    outcome = env.run(evil, op, ctx)
    if op is OpKind.EXPIRE:
        # One snapshot, the head of main: expiry selects nothing and reads no manifest.
        assert outcome.kind is OutcomeKind.NOTHING_TO_DO
    else:
        assert outcome.kind is OutcomeKind.SAFETY_ABORT
        assert "outside the table location" in outcome.reason
    assert requests.into("/victim/") == []
    assert env.stored(victim) | env.stored(evil) == stored
    assert env.own_keys(victim) == [100, 101, 102, 103]


def test_a_manifest_entry_that_names_a_file_outside_the_table_is_refused(env: Env) -> None:
    evil, victim = table_pointing_at_another(env)
    victim_state = env.state(victim)
    snapshot = victim_state.metadata.current_snapshot()
    assert snapshot is not None
    victim_reader = MetadataReader(victim_state.metadata, env.store)
    manifest = victim_reader.manifest_list(snapshot)[0]
    entry = next(entry for entry in victim_reader.entries(manifest) if compat.is_live(entry))
    assert victim_reader.file_ref(entry).path == entry.data_file.file_path
    with pytest.raises(PathSafetyError, match="outside the table location"):
        MetadataReader(env.state(evil).metadata, env.store).file_ref(entry)
