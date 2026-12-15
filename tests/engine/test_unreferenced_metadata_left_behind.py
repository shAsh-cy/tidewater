"""What becomes of a manifest the committer could not delete.

The committer deletes what an attempt wrote when the attempt cannot land: after a definite
rejection by the catalog, and when the store failed while the snapshot was being built. If
that delete fails too it logs "could not delete unreferenced metadata file" and goes on. A
six-hour soak with injected faults logged the line 38 times. These tests settle what the
line means: the file is referenced by no snapshot, it stays for the grace window, and the
next orphan cleanup after the window removes exactly it.
"""

from __future__ import annotations

import logging

import pytest

from tests.engine.support import Env
from tests.engine.test_orphans import GRACE_MS
from tests.support.catalogs import ScriptedCatalog
from tests.support.faults import ScriptedFaults
from tests.support.tables import DAY1, rows_on
from tidewater.core.errors import PermanentStoreError, StoreError, TransientStoreError
from tidewater.core.outcome import OutcomeKind
from tidewater.core.protocols import StoreOp
from tidewater.core.types import OpKind, SnapshotChange
from tidewater.iceberg.days import day_target
from tidewater.iceberg.reachability import reachable
from tidewater.store.decorators import FaultyStore

WARNING = "could not delete unreferenced metadata file"
REJECTED = "rejected attempt"
BUILD_FAILED = "store failure while building"


def metadata_files(env: Env, identifier: str) -> set[str]:
    return {path for path in env.stored(identifier) if "/metadata/" in path and path.endswith(".avro")}


def leave_behind(env: Env, identifier: str, site: str, error: StoreError) -> set[str]:
    """Make one commit attempt fail at ``site`` while the store refuses the cleanup deletes.
    Returns the metadata files that are in storage afterwards and belong to no commit."""
    faults = ScriptedFaults()
    store = FaultyStore(env.store, faults)
    ref = env.data_file(identifier, rows_on(DAY1, range(3, 5)), day_target(DAY1))
    change = SnapshotChange(operation="append", add=(ref,))
    before = metadata_files(env, identifier)
    if site == REJECTED:
        committer = env.new_committer(ScriptedCatalog(env.catalog, ["conflict"]), store=store)
        faults.fail_next(StoreOp.DELETE, "-m0.avro", error)
        faults.fail_next(StoreOp.DELETE, "/snap-", error)
        result = committer.commit(identifier, change, run_id="r")
        assert result.attempts == 2
        return metadata_files(env, identifier) - before - set(result.written_metadata_paths)
    committer = env.new_committer(store=store)
    faults.fail_next(StoreOp.PUT, "/snap-", TransientStoreError("injected"))
    faults.fail_next(StoreOp.DELETE, "-m0.avro", error)
    with pytest.raises(TransientStoreError):
        committer.commit(identifier, change, run_id="r")
    result = env.commit(identifier, change)
    return metadata_files(env, identifier) - before - set(result.written_metadata_paths)


@pytest.mark.parametrize("site", [REJECTED, BUILD_FAILED])
@pytest.mark.parametrize("error", [TransientStoreError("injected"), PermanentStoreError("injected")], ids=type)
def test_a_file_the_committer_could_not_delete_is_an_orphan_until_cleanup_takes_it(
    env: Env, caplog: pytest.LogCaptureFixture, site: str, error: StoreError
) -> None:
    identifier = env.create_table()
    env.append(identifier, rows_on(DAY1, range(3)), day_target(DAY1))
    with caplog.at_level(logging.WARNING, logger="tidewater"):
        left = leave_behind(env, identifier, site, error)
    assert len(left) == (2 if site == REJECTED else 1)
    warned = [record.getMessage() for record in caplog.records if WARNING in record.getMessage()]
    assert len(warned) == len(left)
    for path in left:
        assert any(path in line and type(error).__name__ in line for line in warned)

    state = env.state(identifier)
    referenced = reachable(state, env.store).all_paths()
    current = state.metadata.current_snapshot()
    assert current is not None
    assert current.manifest_list in referenced
    assert left.isdisjoint(referenced)

    env.clock.advance(GRACE_MS - 60_000)
    early = env.run(identifier, OpKind.ORPHANS, allow_delete=True, max_delete_fraction=1.0)
    assert early.kind is OutcomeKind.NOTHING_TO_DO
    assert left <= env.stored(identifier)

    env.clock.advance(120_000)
    stored = env.stored(identifier)
    late = env.run(identifier, OpKind.ORPHANS, allow_delete=True, max_delete_fraction=1.0)
    assert late.kind is OutcomeKind.COMMITTED
    assert set(late.files_deleted) == left
    assert env.stored(identifier) == stored - left
