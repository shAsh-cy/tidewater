"""The path guard paired with each store's own mapping from location strings to objects.

Reachability compares normalized strings, and a store turns a string into an object by its
own rule. A delete is only safe when the two agree: whenever the guard accepts two
spellings, they compare equal exactly when the store maps them to the same object
(security review H3, quality review M7).

The properties assert only on spellings the guard accepts and return on the others, so they
say nothing about a guard that refuses everything. ``test_the_guard_accepts_a_known_share``
counts the accepted spellings of a fixed set and fails when acceptance collapses.
"""

from __future__ import annotations

import os
from pathlib import Path

import pytest
from hypothesis import given, settings
from hypothesis import strategies as st

from tidewater.core.deterministic import ManualClock
from tidewater.core.errors import PathSafetyError, PermanentStoreError
from tidewater.iceberg.paths import PathGuard
from tidewater.store.decorators import VirtualClockStore
from tidewater.store.local import LocalStore, local_fs_path, object_fs_path
from tidewater.store.location import parse_location, same_object_key
from tidewater.store.memory import InMemoryStore
from tidewater.store.s3 import split_s3_location

_NAMES = st.sampled_from(
    ["a", "b", "data", "x.parquet", "..", ".", "", "%2e%2e", "%2F", "a b", "A", "é", "a\n", "c%41"]
)
_TAILS = st.lists(_NAMES, min_size=1, max_size=4).map("/".join)
_LOCAL_FORMS = st.sampled_from(["/w/t", "file:/w/t", "file:///w/t", "file://localhost/w/t", "FILE:///w//t", "/w//t/"])
_S3_FORMS = st.sampled_from(["s3://b/w/t", "s3a://b/w/t", "s3n://b/w/t", "S3://b/w/t", "s3://b/w/t/", "s3://b//w/t"])
_Spelling = tuple[str, str]


def accepted(guard: PathGuard, location: str) -> str | None:
    try:
        return guard.check(location)
    except PathSafetyError:
        return None


_LOCAL_ROOTS = ("/w/t", "file:/w/t", "file:///w/t", "file://localhost/w/t", "FILE:///w//t", "/w//t/")
_S3_ROOTS = ("s3://b/w/t", "s3a://b/w/t", "s3n://b/w/t", "S3://b/w/t", "s3://b/w/t/", "s3://b//w/t")
_PLAIN_TAILS = ("a", "b", "data", "x.parquet", "a b", "A", "é", "c%41")


_REFUSED_TAILS = ("..", ".", "", "%2e%2e", "%2F", "a\n")


@pytest.mark.parametrize(
    ("table", "roots", "taken_of_96"),
    [("file:///w/t", _LOCAL_ROOTS, 96), ("s3://b/w/t", _S3_ROOTS, 80)],
)
def test_the_guard_accepts_a_known_share(table: str, roots: tuple[str, ...], taken_of_96: int) -> None:
    """Every root spelling with every one- and two-segment tail of plain names. The local
    guard takes all of them; the S3 guard refuses the 16 with an uppercase scheme. A tail
    with a relative, empty, encoded or control segment is refused under every root."""
    guard = PathGuard(table)
    tails = [*_PLAIN_TAILS, *(f"data/{name}" for name in _PLAIN_TAILS)]
    spellings = [f"{root}/{tail}" for root in roots for tail in tails]
    assert len(spellings) == 96
    assert sum(1 for spelling in spellings if accepted(guard, spelling) is not None) == taken_of_96
    refused = [f"{root}/{tail}" for root in roots for tail in _REFUSED_TAILS]
    assert [spelling for spelling in refused if accepted(guard, spelling) is not None] == []


@given(first=st.tuples(_LOCAL_FORMS, _TAILS), second=st.tuples(_LOCAL_FORMS, _TAILS))
@settings(max_examples=400, deadline=None)
def test_guard_and_local_store_agree_on_which_spellings_are_one_file(first: _Spelling, second: _Spelling) -> None:
    guard = PathGuard("file:///w/t")
    one, two = (f"{root}/{tail}" for root, tail in (first, second))
    checked_one, checked_two = accepted(guard, one), accepted(guard, two)
    if checked_one is None or checked_two is None:
        return
    # What the guard accepts, the store takes as an object, without rewriting it.
    file_one, file_two = object_fs_path(one), object_fs_path(two)
    assert os.path.normpath(file_one) == file_one
    assert (checked_one == checked_two) == (file_one == file_two)


@given(first=st.tuples(_LOCAL_FORMS, _TAILS), second=st.tuples(_LOCAL_FORMS, _TAILS))
@settings(max_examples=400, deadline=None)
def test_guard_and_virtual_clock_store_agree_on_which_spellings_are_one_object(
    first: _Spelling, second: _Spelling
) -> None:
    guard = PathGuard("file:///w/t")
    one, two = (f"{root}/{tail}" for root, tail in (first, second))
    checked_one, checked_two = accepted(guard, one), accepted(guard, two)
    if checked_one is None or checked_two is None:
        return
    assert (checked_one == checked_two) == (same_object_key(one) == same_object_key(two))
    assert (checked_one == checked_two) == (local_fs_path(one) == local_fs_path(two))


@given(first=st.tuples(_S3_FORMS, _TAILS), second=st.tuples(_S3_FORMS, _TAILS))
@settings(max_examples=400, deadline=None)
def test_guard_and_s3_store_agree_on_which_spellings_are_one_key(first: _Spelling, second: _Spelling) -> None:
    guard = PathGuard("s3://b/w/t")
    one, two = (f"{root}/{tail}" for root, tail in (first, second))
    checked_one, checked_two = accepted(guard, one), accepted(guard, two)
    if checked_one is None or checked_two is None:
        return
    try:
        key_one, key_two = split_s3_location(one)[1:], split_s3_location(two)[1:]
    except PermanentStoreError:
        return  # the store refuses the spelling (an uppercase scheme): nothing is mapped
    assert (checked_one == checked_two) == (key_one == key_two)
    assert same_object_key(one) == checked_one


@given(tail=_TAILS)
@settings(max_examples=200, deadline=None)
def test_what_the_guard_accepts_never_ends_in_a_slash_or_holds_a_relative_segment(tail: str) -> None:
    for table in ("file:///w/t", "s3://b/w/t"):
        checked = accepted(PathGuard(table), f"{table}/{tail}")
        if checked is None:
            continue
        segments = parse_location(checked).path.split("/")
        assert segments[-1] != ""
        assert ".." not in segments
        assert "." not in segments
        assert "%2e" not in checked.lower()
        assert "%2f" not in checked.lower()
        assert all(ord(character) >= 32 for character in checked)


@pytest.mark.parametrize("alias", ["{file}/", "{file}//", "{dir}/./x.parquet", "{dir}//x.parquet/"])
def test_an_alias_of_a_live_file_is_refused_by_the_guard_and_by_the_local_store(tmp_path: Path, alias: str) -> None:
    """Security review H3: ``x.parquet/`` normalized to another string than ``x.parquet`` and
    was "unreachable", while the local store opened and unlinked the live file."""
    store = LocalStore()
    table = f"file://{tmp_path}/t"
    live = f"{table}/data/x.parquet"
    store.put(live, b"live")
    spelled = alias.format(file=live, dir=f"{table}/data")
    with pytest.raises(PathSafetyError):
        PathGuard(table).check(spelled)
    for call in (store.head, store.get, store.exists, store.delete):
        with pytest.raises(PermanentStoreError, match="rewrite"):
            call(spelled)
    with pytest.raises(PermanentStoreError, match="rewrite"):
        store.put(spelled, b"other")
    with pytest.raises(PermanentStoreError, match="rewrite"):
        store.get_range(spelled, 0, 1)
    assert store.get(live) == b"live"


@pytest.mark.parametrize(
    ("written", "asked"),
    [
        ("file://localhost{dir}/x", "{dir}/x"),
        ("{dir}//y", "{dir}/y"),
        ("file:{dir}/z", "file://{dir}/z"),
    ],
)
def test_virtual_creation_time_is_found_under_every_spelling(tmp_path: Path, written: str, asked: str) -> None:
    """Quality review M7: three parsers disagreed, so ``head`` fell back to the file's mtime."""
    clock = ManualClock(1_000)
    store = VirtualClockStore(LocalStore(), clock)
    store.put(written.format(dir=tmp_path), b"x")
    clock.advance(5_000)
    assert store.head(asked.format(dir=tmp_path)).created_ms == 1_000
    assert {info.created_ms for info in store.list(f"{tmp_path}/")} == {1_000}


def test_in_memory_paths_that_are_not_locations_keep_their_own_clock_key() -> None:
    store = VirtualClockStore(InMemoryStore(ManualClock(5)), ManualClock(1_000))
    store.put("plain-key", b"x")
    assert store.head("plain-key").created_ms == 1_000
    assert same_object_key("plain-key") == "plain-key"
