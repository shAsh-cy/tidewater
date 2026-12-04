import os
from pathlib import Path

import pytest

from tidewater.core.errors import ObjectNotFoundError, PermanentStoreError
from tidewater.core.protocols import ObjectStore
from tidewater.store.local import LocalStore, local_fs_path


def test_local_fs_path_accepts_the_three_local_forms() -> None:
    assert local_fs_path("/a/b") == "/a/b"
    assert local_fs_path("file:/a/b") == "/a/b"
    assert local_fs_path("file:///a/b") == "/a/b"
    assert local_fs_path("file://localhost/a/b") == "/a/b"


@pytest.mark.parametrize("bad", ["relative/x", "file://otherhost/a", "file:relative", "s3://b/k"])
def test_local_fs_path_rejects_non_local_locations(bad: str) -> None:
    with pytest.raises(PermanentStoreError):
        local_fs_path(bad)


def test_round_trip_with_uri_and_bare_path(tmp_path: Path) -> None:
    store = LocalStore()
    assert isinstance(store, ObjectStore)
    uri = f"file://{tmp_path}/t/data/a.bin"
    store.put(uri, b"hello world")
    assert store.get(uri) == b"hello world"
    assert store.get(f"{tmp_path}/t/data/a.bin") == b"hello world"
    assert store.get_range(uri, 6, 5) == b"world"
    assert store.get_range(uri, 6, 500) == b"world"
    assert store.get_range(uri, 600, 5) == b""
    assert store.exists(uri)
    info = store.head(uri)
    assert info.path == uri
    assert info.size_bytes == 11
    assert info.created_ms == (tmp_path / "t/data/a.bin").stat().st_mtime_ns // 1_000_000


def test_put_is_atomic_and_leaves_no_temp_file(tmp_path: Path) -> None:
    store = LocalStore()
    path = f"file://{tmp_path}/t/a.bin"
    store.put(path, b"one")
    store.put(path, b"two")
    assert store.get(path) == b"two"
    assert [child.name for child in (tmp_path / "t").iterdir()] == ["a.bin"]


def test_missing_objects_raise_not_found(tmp_path: Path) -> None:
    store = LocalStore()
    missing = f"file://{tmp_path}/nope"
    with pytest.raises(ObjectNotFoundError):
        store.get(missing)
    with pytest.raises(ObjectNotFoundError):
        store.get_range(missing, 0, 1)
    with pytest.raises(ObjectNotFoundError):
        store.head(missing)
    assert not store.exists(missing)
    store.delete(missing)


def test_negative_range_is_rejected(tmp_path: Path) -> None:
    store = LocalStore()
    with pytest.raises(PermanentStoreError):
        store.get_range(f"{tmp_path}/x", -1, 1)


def test_list_is_recursive_sorted_and_keeps_the_asked_form(tmp_path: Path) -> None:
    store = LocalStore()
    for name in ("t/b.bin", "t/sub/deep/c.bin", "t/a.bin", "t1/z.bin", "other/y.bin"):
        store.put(f"file://{tmp_path}/{name}", b"x" * len(name))
    as_uri = [info.path for info in store.list(f"file://{tmp_path}/t/")]
    assert as_uri == [f"file://{tmp_path}/t/{n}" for n in ("a.bin", "b.bin", "sub/deep/c.bin")]
    as_bare = [info.path for info in store.list(f"{tmp_path}/t/")]
    assert as_bare == [f"{tmp_path}/t/{n}" for n in ("a.bin", "b.bin", "sub/deep/c.bin")]
    sizes = {info.path: info.size_bytes for info in store.list(f"{tmp_path}/t/")}
    assert sizes[f"{tmp_path}/t/a.bin"] == len("t/a.bin")


def test_list_without_trailing_slash_is_a_string_prefix(tmp_path: Path) -> None:
    store = LocalStore()
    for name in ("t/a.bin", "t1/z.bin", "tfile", "other/y.bin"):
        store.put(f"{tmp_path}/{name}", b"x")
    found = [info.path for info in store.list(f"{tmp_path}/t")]
    assert found == [f"{tmp_path}/{n}" for n in ("t/a.bin", "t1/z.bin", "tfile")]


def test_list_of_missing_prefix_is_empty(tmp_path: Path) -> None:
    store = LocalStore()
    assert list(store.list(f"{tmp_path}/nothing/")) == []
    assert list(store.list(f"{tmp_path}/nothing/deeper")) == []


def test_delete_removes_the_object(tmp_path: Path) -> None:
    store = LocalStore()
    path = f"{tmp_path}/a"
    store.put(path, b"x")
    store.delete(path)
    assert not store.exists(path)


def test_os_errors_are_classified(tmp_path: Path) -> None:
    store = LocalStore()
    blocker = tmp_path / "file"
    blocker.write_bytes(b"x")
    with pytest.raises(PermanentStoreError):
        store.put(f"{blocker}/child", b"x")
    with pytest.raises(ObjectNotFoundError):
        store.get(f"{blocker}/child")
    directory = tmp_path / "dir"
    directory.mkdir()
    with pytest.raises(ObjectNotFoundError):
        store.get(str(directory))
    with pytest.raises(PermanentStoreError):
        store.delete(str(directory))


def test_unreadable_directory_fails_the_listing(tmp_path: Path) -> None:
    if os.geteuid() == 0:
        pytest.skip("root ignores directory permissions")
    store = LocalStore()
    store.put(f"{tmp_path}/t/locked/a", b"x")
    locked = tmp_path / "t" / "locked"
    locked.chmod(0)
    try:
        with pytest.raises(PermanentStoreError):
            list(store.list(f"{tmp_path}/t/"))
        with pytest.raises(PermanentStoreError):
            store.get(f"{tmp_path}/t/locked/a")
        with pytest.raises(PermanentStoreError):
            store.head(f"{tmp_path}/t/locked/a")
    finally:
        locked.chmod(0o755)
