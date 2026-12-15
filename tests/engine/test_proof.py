from __future__ import annotations

import dataclasses
from typing import cast

from tests.engine.support import Env
from tests.support.tables import DAY1, SCHEMA, rows_on
from tidewater.core.protocols import ObjectStore, StoreOp
from tidewater.core.types import FileRef, ObjectInfo
from tidewater.core.units import DAY_MS
from tidewater.engine.deleter import Deleter, delete_permitted
from tidewater.engine.proof import (
    REASON_NOT_AUTHORIZED,
    REASON_OTHER_OBJECT,
    REASON_OUTSIDE,
    REASON_REACHABLE,
    REASON_SHARED_LOCATION,
    REASON_TOO_YOUNG,
    Claim,
    current_reach,
    is_authorized,
    older_than_grace,
    prove,
    reach_of,
    shared_location_problem,
    still_unreachable,
)


def table(env: Env) -> tuple[str, FileRef, str]:
    """A table with one live data file and one orphan that is four days old."""
    identifier = env.create_table(partitioned=False)
    live = env.append(identifier, rows_on(DAY1, [1, 2]))
    orphan = f"{env.location(identifier)}/data/orphan.parquet"
    env.store.put(orphan, b"12345")
    env.clock.advance(4 * DAY_MS)
    return identifier, live, orphan


def test_a_path_that_meets_all_four_conditions_survives(env: Env) -> None:
    identifier, _live, orphan = table(env)
    proof = prove(env.ctx(), identifier, Claim([orphan], [orphan], grace_ms=3 * DAY_MS))
    assert [info.path for info in proof.survivors] == [orphan]
    assert proof.survivors[0].size_bytes == 5
    assert proof.rejected == ()
    assert proof.missing == ()


def test_condition_one_the_path_must_be_in_the_plan_or_candidate_list(env: Env) -> None:
    identifier, _live, orphan = table(env)
    other = f"{env.location(identifier)}/data/other.parquet"
    proof = prove(env.ctx(), identifier, Claim([orphan], [other], grace_ms=3 * DAY_MS))
    assert proof.survivors == ()
    assert [(r.path, r.reason) for r in proof.rejected] == [(orphan, REASON_NOT_AUTHORIZED)]


def test_condition_two_the_path_must_be_unreachable_in_metadata_read_now(env: Env) -> None:
    identifier, live, orphan = table(env)
    metadata_file = env.state(identifier).metadata_location
    paths = [live.path, metadata_file, orphan]
    proof = prove(env.ctx(), identifier, Claim(paths, paths))
    assert [info.path for info in proof.survivors] == [orphan]
    assert [(r.path, r.reason) for r in proof.rejected] == [
        (live.path, REASON_REACHABLE),
        (metadata_file, REASON_REACHABLE),
    ]


def test_condition_three_an_orphan_must_be_older_than_the_grace_window(env: Env) -> None:
    identifier, _live, orphan = table(env)
    young = f"{env.location(identifier)}/data/young.parquet"
    env.store.put(young, b"x")
    paths = [orphan, young]
    proof = prove(env.ctx(), identifier, Claim(paths, paths, grace_ms=3 * DAY_MS))
    assert [info.path for info in proof.survivors] == [orphan]
    assert [(r.path, r.reason) for r in proof.rejected] == [(young, REASON_TOO_YOUNG)]
    assert len(prove(env.ctx(), identifier, Claim(paths, paths)).survivors) == 2


def test_condition_four_the_path_must_be_inside_the_table_location(env: Env) -> None:
    identifier, _live, orphan = table(env)
    neighbour = env.create_table("neighbour", partitioned=False)
    theirs = env.append(neighbour, rows_on(DAY1, [9])).path
    escaping = f"{env.location(identifier)}/data/../../neighbour/x.parquet"
    elsewhere = "s3://bucket/db/t/data/orphan.parquet"
    paths = [theirs, escaping, elsewhere, "not-a-location", orphan]
    proof = prove(env.ctx(), identifier, Claim(paths, paths))
    assert [info.path for info in proof.survivors] == [orphan]
    assert [r.reason for r in proof.rejected] == [REASON_OUTSIDE] * 4
    assert theirs in env.stored(neighbour)


def test_an_object_that_is_already_gone_is_missing_not_rejected(env: Env) -> None:
    identifier, _live, _orphan = table(env)
    gone = f"{env.location(identifier)}/data/gone.parquet"
    proof = prove(env.ctx(), identifier, Claim([gone], [gone]))
    assert (proof.survivors, proof.rejected, proof.missing) == ((), (), (gone,))


def test_no_paths_means_no_work(env: Env) -> None:
    identifier, _live, _orphan = table(env)
    env.meter.reset()
    assert prove(env.ctx(), identifier, Claim([], [])).survivors == ()
    assert env.meter.counts == {}


def test_single_rules() -> None:
    assert older_than_grace(created_ms=99, now_ms=1100, grace_ms=1000)
    assert not older_than_grace(created_ms=100, now_ms=1100, grace_ms=1000)
    assert not older_than_grace(created_ms=1100, now_ms=1100, grace_ms=0)
    assert is_authorized("file:///t/a", frozenset({"file:///t/a"}))
    assert not is_authorized("file:///t/b", frozenset({"file:///t/a"}))
    assert delete_permitted(allow_delete=True, own_writes=False)
    assert delete_permitted(allow_delete=False, own_writes=True)
    assert not delete_permitted(allow_delete=False, own_writes=False)


def test_a_reach_hint_is_reused_only_for_the_same_metadata_file(env: Env) -> None:
    identifier, live, _orphan = table(env)
    ctx = env.ctx()
    hint = reach_of(ctx, env.state(identifier))
    assert not still_unreachable(live.path, hint)
    env.meter.reset()
    _state, reach = current_reach(ctx, identifier, hint)
    assert reach is hint
    assert all(path.endswith(".metadata.json") for op, path in env.meter.paths if op is StoreOp.GET)

    added = env.append(identifier, rows_on(DAY1, [5]))
    _state, fresh = current_reach(ctx, identifier, hint)
    assert fresh is not hint
    assert added.path in fresh.paths
    proof = prove(ctx, identifier, Claim([added.path], [added.path], hint=hint))
    assert [r.reason for r in proof.rejected] == [REASON_REACHABLE]


# --- the deleter -------------------------------------------------------------------------


def test_deleter_writes_the_audit_line_and_deletes(env: Env) -> None:
    identifier, _live, orphan = table(env)
    deleter = Deleter(env.ctx(allow_delete=True), identifier, "run-9")
    report = deleter.delete(Claim([orphan], [orphan], grace_ms=3 * DAY_MS), why="orphan")
    assert report.deleted == (orphan,)
    assert report.bytes_deleted == 5
    assert orphan not in env.stored(identifier)
    (line,) = env.audit.lines(identifier)
    assert '"action":"delete-object"' in line
    assert '"run_id":"run-9"' in line
    assert orphan in line


def test_deleter_deletes_nothing_when_any_path_is_rejected(env: Env) -> None:
    identifier, live, orphan = table(env)
    deleter = Deleter(env.ctx(allow_delete=True), identifier, "run-9")
    env.meter.reset()
    report = deleter.delete(Claim([orphan, live.path], [orphan, live.path]), why="orphan")
    assert report.deleted == ()
    assert [r.path for r in report.rejected] == [live.path]
    assert "deletion proof rejected 1 path(s)" in report.rejection_summary()
    assert env.meter.counts.get(StoreOp.DELETE, 0) == 0
    assert orphan in env.stored(identifier)
    assert env.audit.lines(identifier) == []


def test_deleter_needs_allow_delete_except_for_the_runs_own_writes(env: Env) -> None:
    identifier, _live, orphan = table(env)
    deleter = Deleter(env.ctx(), identifier, "run-9")
    report = deleter.delete(Claim([orphan], [orphan]), why="orphan")
    assert report.deleted == ()
    assert report.would_delete == (orphan,)
    assert report.would_delete_bytes == 5
    assert orphan in env.stored(identifier)
    assert env.audit.lines(identifier) == []

    own = deleter.delete(Claim([orphan], [orphan]), why="uncommitted replacement file", own_writes=True)
    assert own.deleted == (orphan,)
    assert orphan not in env.stored(identifier)


def test_a_trailing_slash_alias_of_a_live_file_is_rejected(env: Env) -> None:
    """Security review H3: the alias normalized to a string no snapshot references, and the
    local store resolved it to the live file."""
    identifier, live, _orphan = table(env)
    for alias in (live.path + "/", live.path + "//", live.path.replace("/data/", "/data/./")):
        proof = prove(env.ctx(), identifier, Claim([alias], [alias]))
        assert proof.survivors == ()
        assert [(r.path, r.reason) for r in proof.rejected] == [(alias, REASON_OUTSIDE)]
    claim = Claim([live.path + "/"], [live.path + "/"])
    report = Deleter(env.ctx(allow_delete=True), identifier, "run").delete(claim, why="test")
    assert report.deleted == ()
    assert env.store.exists(live.path)


class AnswersForAnotherObject:
    """A store that canonicalizes: asked for one location, it reports the object it resolved it to."""

    def __init__(self, inner: ObjectStore, resolved: dict[str, str]) -> None:
        self._inner = inner
        self._resolved = resolved

    def head(self, path: str) -> ObjectInfo:
        return self._inner.head(self._resolved.get(path, path))

    def __getattr__(self, name: str) -> object:
        return getattr(self._inner, name)


def test_the_object_the_store_reports_must_be_the_one_that_was_proven(env: Env) -> None:
    identifier, live, orphan = table(env)
    store = AnswersForAnotherObject(env.store, {orphan: live.path})
    ctx = dataclasses.replace(env.ctx(), store=cast("ObjectStore", store))
    proof = prove(ctx, identifier, Claim([orphan], [orphan]))
    assert proof.survivors == ()
    assert [(r.path, r.reason) for r in proof.rejected] == [(orphan, REASON_OTHER_OBJECT)]


def test_no_path_survives_while_another_table_overlaps_the_location(env: Env) -> None:
    identifier, _live, orphan = table(env)
    env.raw_catalog.create_table("db.inner", SCHEMA, location=f"{env.location(identifier)}/data/inner")
    env.meter.reset()
    proof = prove(env.ctx(), identifier, Claim([orphan], [orphan], grace_ms=3 * DAY_MS))
    assert proof.survivors == ()
    assert [(r.path, r.reason) for r in proof.rejected] == [(orphan, f"{REASON_SHARED_LOCATION}: db.inner")]
    assert env.meter.counts.get(StoreOp.HEAD, 0) == 0
    state = env.state(identifier)
    assert shared_location_problem(env.ctx(), state) == f"{REASON_SHARED_LOCATION}: db.inner"
    assert shared_location_problem(env.ctx(), env.state("db.inner")) == f"{REASON_SHARED_LOCATION}: {identifier}"
