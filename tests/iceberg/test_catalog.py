from typing import Any

import pytest
import requests.exceptions
from pyiceberg.exceptions import CommitFailedException, CommitStateUnknownException, ServerError
from pyiceberg.table.update import (
    AddSnapshotUpdate,
    AssertRefSnapshotId,
    RemoveSnapshotsUpdate,
    SetPropertiesUpdate,
)

from tests.support.env import Env
from tests.support.tables import DAY1, rows_on
from tidewater.core.errors import (
    AmbiguousCommitError,
    CommitConflictError,
    TransientStoreError,
    UntrustedMetadataError,
    UsageError,
)
from tidewater.core.protocols import Catalog
from tidewater.core.types import SnapshotChange
from tidewater.iceberg.catalog import is_missing_snapshot_error
from tidewater.iceberg.days import day_target


def assert_ref(snapshot_id: int | None, ref: str = "main") -> AssertRefSnapshotId:
    return AssertRefSnapshotId.model_validate({"ref": ref, "snapshot-id": snapshot_id})


def test_load_returns_metadata_and_its_location(env: Env) -> None:
    identifier = env.create_table()
    catalog: Catalog = env.catalog
    state = catalog.load(identifier)
    assert state.identifier == identifier
    assert state.metadata.location == f"file://{env.root}/warehouse/db/t"
    assert state.metadata_location.endswith(".metadata.json")
    assert env.store.exists(state.metadata_location)
    assert env.catalog.store is env.store
    assert env.catalog.pyiceberg_table(identifier).metadata == state.metadata


def test_unknown_table_is_a_usage_error(env: Env) -> None:
    with pytest.raises(UsageError):
        env.catalog.load("db.missing")
    with pytest.raises(UsageError):
        env.catalog.commit("db.missing", (), ())


def test_commit_applies_updates_and_returns_the_new_state(env: Env) -> None:
    identifier = env.create_table()
    before = env.catalog.load(identifier)
    after = env.catalog.commit(identifier, (assert_ref(None),), (SetPropertiesUpdate(updates={"owner": "tests"}),))
    assert after.metadata.properties["owner"] == "tests"
    assert after.metadata_location != before.metadata_location
    assert env.catalog.load(identifier).metadata_location == after.metadata_location


def test_commit_without_a_prior_load_works(env: Env) -> None:
    identifier = env.create_table()
    after = env.catalog.commit(identifier, (), (SetPropertiesUpdate(updates={"a": "b"}),))
    assert after.metadata.properties["a"] == "b"


def test_failed_requirement_is_a_definite_conflict(env: Env) -> None:
    identifier = env.create_table()
    env.append(identifier, rows_on(DAY1, range(3)), day_target(DAY1))
    with pytest.raises(CommitConflictError):
        env.catalog.commit(identifier, (assert_ref(None),), (SetPropertiesUpdate(updates={"a": "b"}),))
    assert "a" not in env.catalog.load(identifier).metadata.properties


@pytest.mark.parametrize(
    "error",
    [
        CommitStateUnknownException("unknown"),
        ServerError("500"),
        requests.exceptions.ConnectionError("reset"),
        requests.exceptions.ReadTimeout("timeout"),
        ConnectionResetError("reset"),
        TimeoutError("timeout"),
        TransientStoreError("metadata write failed"),
    ],
)
def test_unknown_outcomes_are_ambiguous(env: Env, monkeypatch: pytest.MonkeyPatch, error: Exception) -> None:
    identifier = env.create_table()

    def failing(*_args: Any, **_kwargs: Any) -> Any:
        raise error

    monkeypatch.setattr(env.raw_catalog, "commit_table", failing)
    with pytest.raises(AmbiguousCommitError) as raised:
        env.catalog.commit(identifier, (), (SetPropertiesUpdate(updates={"a": "b"}),))
    assert raised.value.__cause__ is error


def test_commit_failed_exception_is_a_conflict_and_a_value_error_is_classified(
    env: Env, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Spec review H1: PyIceberg's plain ValueError left the catalog facade unclassified."""
    identifier = env.create_table()
    errors: list[Exception] = [
        CommitFailedException("moved"),
        ValueError("Snapshot with snapshot id 7 does not exist: []"),
        ValueError("something else"),
        KeyError("bug"),
    ]

    def failing(*_args: Any, **_kwargs: Any) -> Any:
        raise errors.pop(0)

    monkeypatch.setattr(env.raw_catalog, "commit_table", failing)
    with pytest.raises(CommitConflictError):
        env.catalog.commit(identifier, (), ())
    with pytest.raises(CommitConflictError, match="does not exist"):
        env.catalog.commit(identifier, (), ())
    with pytest.raises(AmbiguousCommitError, match="ValueError: something else"):
        env.catalog.commit(identifier, (), ())
    with pytest.raises(KeyError):
        env.catalog.commit(identifier, (), ())


def test_stale_sequence_number_from_another_branch_is_a_conflict(env: Env) -> None:
    identifier = env.create_table()
    env.append(identifier, rows_on(DAY1, range(3)), day_target(DAY1))
    stale = env.state(identifier)
    side = env.data_file(identifier, rows_on(DAY1, [9]), day_target(DAY1))
    env.commit(identifier, SnapshotChange(operation="append", add=(side,), branch="side"))
    head = stale.metadata.current_snapshot()
    assert head is not None
    snapshot = head.model_copy(update={"snapshot_id": 77, "parent_snapshot_id": head.snapshot_id, "sequence_number": 2})
    with pytest.raises(CommitConflictError, match="older than last sequence number"):
        env.catalog.commit(identifier, (assert_ref(head.snapshot_id),), (AddSnapshotUpdate(snapshot=snapshot),))


def test_table_locations_cover_every_namespace(env: Env) -> None:
    first = env.create_table("a")
    second = env.create_table("b", partitioned=False)
    env.raw_catalog.create_namespace("other")
    env.raw_catalog.create_table("other.c", env.raw_catalog.load_table(first).schema())
    locations = env.catalog.table_locations()
    assert locations == {
        first: f"file://{env.root}/warehouse/db/a",
        second: f"file://{env.root}/warehouse/db/b",
        "other.c": f"file://{env.root}/warehouse/other/c",
    }


def test_removing_a_snapshot_that_is_already_gone_is_a_conflict(env: Env) -> None:
    """The real PyIceberg error, not a scripted one: two expiries race for one snapshot."""
    identifier = env.create_table()
    env.append(identifier, rows_on(DAY1, [1]), day_target(DAY1))
    first = env.state(identifier).metadata.snapshots[0].snapshot_id
    env.append(identifier, rows_on(DAY1, [2]), day_target(DAY1))
    removal = (RemoveSnapshotsUpdate.model_validate({"snapshot-ids": [first]}),)
    env.catalog.commit(identifier, (), removal)
    with pytest.raises(CommitConflictError, match="does not exist"):
        env.catalog.commit(identifier, (), removal)
    assert is_missing_snapshot_error(ValueError("Snapshot with snapshot id 1 does not exist: []"))
    assert not is_missing_snapshot_error(ValueError("Schema with id 1 does not exist"))
    assert not is_missing_snapshot_error(KeyError("Snapshot with snapshot id 1 does not exist"))


def test_metadata_that_cannot_be_loaded_is_untrusted_metadata(env: Env, monkeypatch: pytest.MonkeyPatch) -> None:
    identifier = env.create_table()

    def failing(*_args: Any, **_kwargs: Any) -> Any:
        raise ValueError("1 validation error for TableMetadataV2")

    monkeypatch.setattr(env.raw_catalog, "load_table", failing)
    with pytest.raises(UntrustedMetadataError, match="cannot be loaded: 1 validation error"):
        env.catalog.load(identifier)
