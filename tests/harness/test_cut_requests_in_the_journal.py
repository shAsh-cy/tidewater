"""What a cut request leaves in the journal: a delete once, with the file it removed, or nothing."""

from __future__ import annotations

import socket
from types import SimpleNamespace
from typing import Any, cast

import pytest

from tests.harness.test_engine_evidence import LIVE, SyncedWorld
from tests.stack.fake_upstream import call, fake_upstream
from tests.stack.test_cut_requests import head
from tests.stack.test_own_listeners import cut_off_while_the_store_works, store_proxy
from tidewater.harness.invariants import i4_orphan_safety
from tidewater.stack.proxy import under

DELETE = "/b/wh/data/a.parquet"
MULTI_DELETE = b"<Delete><Object><Key>wh/data/a.parquet</Key></Object></Delete>"


def young(world: SyncedWorld) -> list[str]:
    found = i4_orphan_safety(1, world.journal.deletions, orphan_run=True, grace_ms=5000, in_flight={})
    return [path for violation in found for path in violation.paths]


def test_a_delete_repeated_after_it_was_cut_off_removes_the_file_once() -> None:
    """The first took effect. The repeat found nothing, so it does not count as a second file."""
    with fake_upstream() as upstream, store_proxy(upstream) as s3:
        world = SyncedWorld(s3)
        cut_off_while_the_store_works(upstream, s3, ("DELETE", DELETE, b""))
        world._sync()
        assert call(s3.ports["engine0"], "DELETE", DELETE).status == 200
        world._sync()
        world._sync()
    assert [deletion.created_ms for deletion in world.journal.deletions] == [LIVE.created_ms, None]
    assert young(world) == [LIVE.path]
    assert world._maintainers[0].tally.requests.free_ops == 2


@pytest.mark.parametrize("status", [404, 503])
def test_a_cut_request_that_the_store_refused_is_counted_and_deletes_nothing(status: int) -> None:
    with fake_upstream() as upstream, store_proxy(upstream) as s3:
        world = SyncedWorld(s3)
        world._links.warehouse = cast(Any, SimpleNamespace(bucket="status"))
        cut_off_while_the_store_works(upstream, s3, ("DELETE", f"/status/{status}", b""))
        world._sync()
    assert world._maintainers[0].tally.requests.free_ops == 1
    assert world.journal.deletions == []


def test_a_multi_object_delete_that_never_arrived_whole_is_not_in_the_journal() -> None:
    with fake_upstream() as upstream, store_proxy(upstream) as s3:
        world = SyncedWorld(s3)
        begun = s3.hold("engine0", under(""))
        with socket.create_connection(("127.0.0.1", s3.ports["engine0"]), timeout=10) as client:
            client.sendall(head("POST", "/b?delete", f"Content-Length: {len(MULTI_DELETE)}") + MULTI_DELETE[:-1])
            assert begun.wait_reached(10)
            begun.release()
            s3.hang_up("engine0")
        world._sync()
        assert world.journal.deletions == []
        assert call(s3.ports["engine0"], "POST", "/b?delete", MULTI_DELETE).status == 200
        world._sync()
    assert [deletion.path for deletion in world.journal.deletions] == [LIVE.path]
    assert young(world) == [LIVE.path]
