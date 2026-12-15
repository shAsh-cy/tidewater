"""Request budgets: the exact object-store requests and catalog round trips of each operation.

Every test runs one operation on a small fixed table and compares what it issued with a
literal budget. The numbers are the regression guard for "minimal API calls": a change that
adds one request anywhere fails here. Beside each number stands the computed minimum, which
reads each immutable object once per operation and loads the table once per phase that
needs fresh state. Where the budget is above the minimum the comment says why.

Requests are counted by class as the meter names them (GET, HEAD, PUT, LIST, DELETE) and by
kind of object. The catalog's own reads and writes of ``metadata.json`` are left out: they
are the catalog's requests, and the catalog is counted by its round trips instead.
"""

from __future__ import annotations

import re
from collections import Counter
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field
from typing import Any

from pyiceberg.table.update import TableRequirement, TableUpdate

from tests.engine.support import Env, finish
from tests.support.tables import DAY1, DAY2, rows_on
from tidewater.core.errors import PermanentStoreError
from tidewater.core.outcome import Outcome, OutcomeKind
from tidewater.core.protocols import Catalog, StoreOp, TableState
from tidewater.core.types import OpKind, SnapshotChange
from tidewater.core.units import DAY_MS
from tidewater.iceberg.days import day_target
from tidewater.store.decorators import FaultyStore

DAY3 = DAY2.replace(day=3)
_MANIFEST = re.compile(r"-m\d+\.avro$")


def kind_of(path: str) -> str:
    name = path.rsplit("/", 1)[-1]
    if name.startswith("snap-"):
        return "manifest-list"
    if _MANIFEST.search(name):
        return "manifest"
    if name.endswith(".metadata.json"):
        return "catalog-metadata"
    if name.startswith(("posdel-", "eqdel-")):
        return "delete-file"
    if name.endswith(".parquet"):
        return "data-file"
    return "prefix"


@dataclass
class CountingCatalog:
    """Counts the round trips an operation makes through the Catalog protocol."""

    inner: Catalog
    calls: Counter[str] = field(default_factory=Counter)

    def load(self, identifier: str) -> TableState:
        self.calls["catalog load"] += 1
        return self.inner.load(identifier)

    def commit(
        self, identifier: str, requirements: Sequence[TableRequirement], updates: Sequence[TableUpdate]
    ) -> TableState:
        self.calls["catalog commit"] += 1
        return self.inner.commit(identifier, requirements, updates)

    def table_locations(self) -> Mapping[str, str]:
        self.calls["catalog table_locations"] += 1
        return self.inner.table_locations()


def spent(env: Env, identifier: str, op: OpKind, **options: Any) -> tuple[Outcome, dict[str, int]]:
    """Run ``op`` to its end and return its outcome and everything it issued."""
    catalog = CountingCatalog(env.catalog)
    env.meter.reset()
    _phases, outcome = finish(env.start(identifier, op, env.ctx(catalog=catalog, **options)))
    requests = Counter(f"{store_op.value.upper()} {kind_of(path)}" for store_op, path in env.meter.paths)
    for name in [name for name in requests if name.endswith("catalog-metadata")]:
        del requests[name]
    return outcome, dict(requests + catalog.calls)


def one_manifest_per_day(env: Env, days: Sequence[Any], files: int = 4) -> str:
    """A table with ``files`` small data files per day, each day appended in one commit."""
    identifier = env.create_table()
    key = 0
    for day in days:
        refs = []
        for _ in range(files):
            refs.append(env.data_file(identifier, rows_on(day, range(key, key + 5)), day_target(day)))
            key += 5
        env.commit(identifier, SnapshotChange(operation="append", add=tuple(refs)))
    return identifier


def test_one_compaction_group(env: Env) -> None:
    identifier = one_manifest_per_day(env, [DAY1])
    outcome, requests = spent(env, identifier, OpKind.COMPACT)

    assert outcome.kind is OutcomeKind.COMMITTED
    assert len(outcome.groups) == 1
    assert requests == {
        # Minimum 2: PLAN and COMMIT need fresh state. The third is the VALIDATE phase's
        # own load, kept so that the phase checks the head of its own moment (docs/adr/0100).
        "catalog load": 3,
        "catalog commit": 1,  # minimum 1
        "GET manifest-list": 1,  # minimum 1: PLAN reads it, COMMIT builds on the same list
        # Minimum 1. PLAN reads the manifest and does not keep it; COMMIT reads it again to
        # rewrite it. Keeping every parsed manifest of the table for the run would trade
        # memory in the size of the metadata for this one request per group.
        "GET manifest": 2,
        "GET data-file": 4,  # minimum 4: one per input file
        "PUT data-file": 1,  # minimum 1: one output file
        "PUT manifest": 2,  # minimum 2: the rewritten manifest and the one for the new file
        "PUT manifest-list": 1,  # minimum 1
    }


def test_three_groups_in_three_manifests(env: Env) -> None:
    identifier = one_manifest_per_day(env, [DAY1, DAY2, DAY3])
    outcome, requests = spent(env, identifier, OpKind.COMPACT)

    assert outcome.kind is OutcomeKind.COMMITTED
    assert len(outcome.groups) == 3
    assert requests == {
        "catalog load": 7,  # 1 for PLAN, then 2 per group (VALIDATE and COMMIT); minimum 4
        "catalog commit": 3,  # minimum 3
        # Minimum 3: the starting list once, and the list of each of the run's first two
        # commits once, read by the next group's validation and reused by its commit.
        "GET manifest-list": 3,
        # 3 in PLAN, 1 per group in COMMIT (the manifest that holds the group, see the test
        # above), and 2 for each of the run's first two commits when the next group
        # validates against them. Minimum 7: without the second read of the group's manifest.
        "GET manifest": 10,
        "GET data-file": 12,  # minimum 12
        "PUT data-file": 3,  # minimum 3
        "PUT manifest": 6,  # minimum 6: two per commit
        "PUT manifest-list": 3,  # minimum 3
    }


def test_two_groups_in_one_shared_manifest(env: Env) -> None:
    identifier = env.create_table()
    refs = [
        env.data_file(identifier, rows_on(day, range(start, start + 5)), day_target(day))
        for start, day in ((0, DAY1), (5, DAY1), (10, DAY1), (15, DAY1), (20, DAY2), (25, DAY2), (30, DAY2), (35, DAY2))
    ]
    env.commit(identifier, SnapshotChange(operation="append", add=tuple(refs)))
    outcome, requests = spent(env, identifier, OpKind.COMPACT)

    assert outcome.kind is OutcomeKind.COMMITTED
    assert len(outcome.groups) == 2
    assert requests == {
        "catalog load": 5,  # 1 for PLAN, then 2 per group; minimum 3
        "catalog commit": 2,  # minimum 2
        "GET manifest-list": 2,  # minimum 2: the starting list and the first commit's list
        # 1 in PLAN, 1 in the first COMMIT (the shared manifest again), 2 when the second
        # group validates against the first commit. The second COMMIT rewrites a manifest
        # that validation has just read and does not fetch it again. Minimum 3.
        "GET manifest": 4,
        "GET data-file": 8,  # minimum 8
        "PUT data-file": 2,  # minimum 2
        "PUT manifest": 4,  # minimum 4
        "PUT manifest-list": 2,  # minimum 2
    }


def test_one_compaction_group_with_an_unscoped_position_delete(env: Env) -> None:
    identifier = env.create_table()
    files = [env.append_day(identifier, DAY1, range(start, start + 5)) for start in (0, 5, 10, 15)]
    env.delete_positions_in(identifier, {files[0].path: [0], files[1].path: [1]}, files[0])
    outcome, requests = spent(env, identifier, OpKind.COMPACT)

    assert outcome.kind is OutcomeKind.COMMITTED
    assert len(outcome.groups) == 1
    assert requests == {
        "catalog load": 3,  # minimum 2, see test_one_compaction_group
        "catalog commit": 1,  # minimum 1
        "GET manifest-list": 1,  # minimum 1
        # 5 in PLAN (four appends and the delete), then COMMIT reads again the manifests it
        # rewrites: every one of the five holds a removed file. Minimum 5.
        "GET manifest": 10,
        "GET delete-file": 1,  # minimum 1: read once to learn its targets and its positions
        "GET data-file": 4,  # minimum 4
        "PUT data-file": 1,  # minimum 1
        # Minimum 1. The four data manifests and the delete manifest lose their only entry
        # and are rewritten with a DELETED entry each, as the spec asks for a removed file.
        "PUT manifest": 6,
        "PUT manifest-list": 1,  # minimum 1
    }


def test_one_expiry(env: Env) -> None:
    identifier = env.create_table()
    for start in (0, 5, 10, 15):
        env.append_day(identifier, DAY1, range(start, start + 5))
    env.clock.advance(10 * DAY_MS)
    outcome, requests = spent(
        env, identifier, OpKind.EXPIRE, retain_last=2, older_than_age_ms=DAY_MS, allow_delete=True
    )

    assert outcome.kind is OutcomeKind.COMMITTED
    assert len(outcome.files_deleted) == 2
    assert requests == {
        # PLAN selects, COMMIT loads for the attempt, and the deletion proof loads the table
        # again before it deletes (plan section 3.8). Minimum 3.
        "catalog load": 3,
        "catalog commit": 1,  # minimum 1
        "catalog table_locations": 1,  # minimum 1: the proof's check for overlapping tables
        "GET manifest-list": 4,  # minimum 4: two expired snapshots and two retained ones
        "GET manifest": 4,  # minimum 4: each manifest once, though both sides reference it
        "HEAD manifest-list": 2,  # minimum 2: the proof looks at each object it deletes
        "DELETE manifest-list": 2,  # minimum 2: the manifest lists of the expired snapshots
    }


def test_one_orphan_scan(env: Env) -> None:
    identifier = env.create_table()
    for start in (0, 5, 10):
        env.append_day(identifier, DAY1, range(start, start + 5))
    for number in range(2):
        env.store.put(f"{env.location(identifier)}/data/orphan-{number}.parquet", b"left behind")
    env.clock.advance(4 * DAY_MS)
    outcome, requests = spent(env, identifier, OpKind.ORPHANS, allow_delete=True, max_delete_fraction=1.0)

    assert outcome.kind is OutcomeKind.COMMITTED
    assert len(outcome.files_deleted) == 2
    assert requests == {
        # Before the listing (for the location), after it (for reachability) and in the
        # deletion proof. Minimum 3: each of them is there by design (plan section 3.7).
        "catalog load": 3,
        "catalog table_locations": 1,  # minimum 1: checked once, by the proof
        "LIST prefix": 1,  # minimum 1: one page
        "GET manifest-list": 3,  # minimum 3: every snapshot is walked
        "GET manifest": 3,  # minimum 3
        "HEAD data-file": 2,  # minimum 2: one per orphan
        "DELETE data-file": 2,  # minimum 2
    }


def test_one_dangling_delete_pass(env: Env) -> None:
    identifier = env.create_table()
    gone = env.append_day(identifier, DAY1, range(0, 5))
    env.append_day(identifier, DAY1, range(5, 10))
    env.delete_positions(identifier, gone, [0, 1])
    env.commit(identifier, SnapshotChange(operation="delete", remove=(gone.path,)))
    outcome, requests = spent(env, identifier, OpKind.DANGLING)

    assert outcome.kind is OutcomeKind.COMMITTED
    assert len(outcome.files_removed) == 1
    assert requests == {
        "catalog load": 3,  # PLAN, VALIDATE and COMMIT; minimum 2, see test_one_compaction_group
        "catalog commit": 1,  # minimum 1
        "GET manifest-list": 1,  # minimum 1
        # 3 in PLAN: the manifest of the live data file, the delete manifest, and the manifest
        # whose only entry is the removed data file (its counts in the manifest list say it
        # holds nothing live, but the plan does not take metadata's word for that). Then the
        # delete manifest again in COMMIT, because the plan keeps no parsed manifest. Minimum 3.
        "GET manifest": 4,
        "PUT manifest": 1,  # minimum 1: the delete manifest without the dropped entry
        "PUT manifest-list": 1,  # minimum 1
    }


def test_a_dangling_delete_pass_after_a_concurrent_append(env: Env) -> None:
    identifier = env.create_table()
    gone = env.append_day(identifier, DAY1, range(0, 5))
    env.append_day(identifier, DAY1, range(5, 10))
    env.delete_positions(identifier, gone, [0, 1])
    env.commit(identifier, SnapshotChange(operation="delete", remove=(gone.path,)))
    catalog = CountingCatalog(env.catalog)
    run = env.start(identifier, OpKind.DANGLING, env.ctx(catalog=catalog))
    run.step()
    env.append_day(identifier, DAY2, range(10, 15))
    env.meter.reset()
    catalog.calls.clear()
    _phases, outcome = finish(run)
    requests = Counter(f"{store_op.value.upper()} {kind_of(path)}" for store_op, path in env.meter.paths)

    assert outcome.kind is OutcomeKind.COMMITTED
    assert {name: count for name, count in requests.items() if not name.endswith("catalog-metadata")} == {
        # The appended snapshot is read once: its list and its one manifest serve the
        # check for revived deletes, the committer's validation, both of them again in
        # COMMIT, and the list also the build. Minimum 1 and 1, plus the delete manifest
        # that COMMIT rewrites (read in PLAN, before the counting starts here).
        "GET manifest-list": 1,
        "GET manifest": 2,
        "PUT manifest": 1,
        "PUT manifest-list": 1,
    }
    assert dict(catalog.calls) == {"catalog load": 2, "catalog commit": 1}


class DeniedManifestWrites:
    """A fault policy: the store refuses every manifest write, so no group can commit."""

    def before(self, op: StoreOp, path: str) -> None:
        if op is StoreOp.PUT and kind_of(path) == "manifest":
            raise PermanentStoreError("scripted: access denied")


def test_three_groups_that_all_fail_to_commit(env: Env) -> None:
    identifier = one_manifest_per_day(env, [DAY1, DAY2, DAY3])
    denied = FaultyStore(env.store, DeniedManifestWrites())
    outcome, requests = spent(env, identifier, OpKind.COMPACT, store=denied)

    assert outcome.kind is OutcomeKind.FAILED
    assert [group.kind for group in outcome.groups] == [OutcomeKind.FAILED] * 3
    assert len(env.view(identifier).data_files) == 12
    assert requests == {
        # 1 for PLAN, then per group VALIDATE, COMMIT and the deletion proof of its cleanup.
        # Minimum 7: without the VALIDATE load (docs/adr/0100).
        "catalog load": 10,
        "catalog table_locations": 3,  # minimum 3: every proof checks for overlapping tables
        # 1 in PLAN and 3 when the first cleanup walks the three snapshots for its proof.
        # The second and third cleanup reuse that walk, because the table has not moved.
        # Minimum 3: the walk could take the head's list from the plan.
        "GET manifest-list": 4,
        # 3 in PLAN, 1 per group in COMMIT before the write that fails, 3 in the one walk.
        # Minimum 3: each manifest once.
        "GET manifest": 9,
        "GET data-file": 12,  # minimum 12
        "PUT data-file": 3,  # minimum 3: the write precedes the commit that fails
        "HEAD data-file": 3,  # minimum 3: the proof looks at each object it deletes
        "DELETE data-file": 3,  # minimum 3: the uncommitted replacement of each group
        # The committer deletes the manifest whose write was refused: a refused or timed out
        # PUT may still have stored the object. Minimum 3 for that reason.
        "DELETE manifest": 3,
    }
