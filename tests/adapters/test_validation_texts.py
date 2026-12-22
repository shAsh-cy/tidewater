"""Texts of PyIceberg that only resemble a refused commit are never read as one."""

from __future__ import annotations

import json

import pytest
from pyiceberg.exceptions import (
    CommitFailedException,
    CommitStateUnknownException,
    ValidationError,
    ValidationException,
)
from pyiceberg.table import Table

from tests.adapters.conftest import Local, rows
from tests.adapters.test_engines import CONFLICTING_CHANGE, driver_request
from tidewater.adapters import pyiceberg_driver

ADDED = CONFLICTING_CHANGE[0]
RESEMBLING = [
    ADDED.lower(),
    f" {ADDED}",
    f"\n{ADDED}",
    f"ValidationException: {ADDED}",
    f"Missing required files to delete: {ADDED}",
    f"Commit state unknown after: {ADDED}",
    "Added data files were found matching the filter for snapshots",
    "Added data files were found",
    "Added delete files were found matching the filter for snapshots {7}!",
    "Data files were concurrently deleted",
    "Data files were concurrently added: ['s3://b/data/a.parquet']",
    "Found new conflicting delete files",
    "Cannot commit, found new delete for replaced data file DataFile[]",
    "Cannot commit, found new delete",
    "Cannot commit",
]


def answer_to(local: Local, monkeypatch: pytest.MonkeyPatch, error: Exception) -> dict[str, object]:
    def overwrite(self: Table, *args: object, **kwargs: object) -> None:
        raise error

    monkeypatch.setattr(Table, "overwrite", overwrite)
    request = driver_request(local, "compact", local.create("t", rows(0, 10)))
    return pyiceberg_driver.answer(json.dumps(request))


@pytest.mark.parametrize("text", RESEMBLING)
def test_a_text_that_only_resembles_a_refusal_stays_an_error(
    local: Local, monkeypatch: pytest.MonkeyPatch, text: str
) -> None:
    assert answer_to(local, monkeypatch, ValidationException(text)) == {"status": "crashed"}


@pytest.mark.parametrize("text", CONFLICTING_CHANGE)
@pytest.mark.parametrize(
    ("kind", "status"),
    [
        (CommitFailedException, "conflict"),
        (CommitStateUnknownException, "crashed"),
        (ValidationError, "crashed"),
        (RuntimeError, "crashed"),
        (ValueError, "failed"),
    ],
)
def test_the_text_of_a_refusal_in_another_exception_is_not_a_validation(
    local: Local, monkeypatch: pytest.MonkeyPatch, text: str, kind: type[Exception], status: str
) -> None:
    """Only a ``ValidationException`` says that the commit was refused."""
    assert answer_to(local, monkeypatch, kind(text))["status"] == status


def test_an_exception_with_no_text_or_with_several_parts_stays_an_error(
    local: Local, monkeypatch: pytest.MonkeyPatch
) -> None:
    assert answer_to(local, monkeypatch, ValidationException()) == {"status": "crashed"}
    monkeypatch.undo()
    assert pyiceberg_driver.answer("not json") == {"status": "crashed"}
