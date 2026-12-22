"""The recorded operation: what the scheduler, the state machine and the scenarios all emit.

An operation is a kind and JSON-able arguments. A run is fully described by its operation
list, which is what gets minimized and replayed. Operations name their inputs explicitly
(keys, run ids) so that a list with operations removed is still meaningful: an operation
whose target no longer exists is skipped when replayed.
"""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field
from typing import Any, TypedDict, Unpack

from tidewater.core.errors import UsageError
from tidewater.core.protocols import DeleteMode, StoreOp
from tidewater.core.types import OpKind
from tidewater.harness.faults import FaultKind
from tidewater.harness.workloads import (
    OP_ADVANCE,
    OP_APPEND,
    OP_ARM,
    OP_BRANCH,
    OP_COMMIT_STAGED,
    OP_DELETE,
    OP_READ,
    OP_STAGE,
    OP_START,
    OP_STEP,
    OP_TAG,
    OP_UPSERT,
)

OP_FINISH = "finish"
OP_MOVE_REF = "move-ref"
OP_DROP_REF = "drop-ref"
OP_ROLLBACK = "rollback"
OP_PLANT = "plant"
OP_DROP_FILES = "drop-files"
OP_NEIGHBOUR = "neighbour"
OP_HOSTILE = "hostile"
OP_DURING_LISTING = "during-listing"
VIA_DIRECT = "direct"
VIA_PYICEBERG = "pyiceberg"
KINDS: frozenset[str] = frozenset(
    {
        OP_APPEND,
        OP_DELETE,
        OP_UPSERT,
        OP_STAGE,
        OP_COMMIT_STAGED,
        OP_START,
        OP_STEP,
        OP_FINISH,
        OP_ADVANCE,
        OP_TAG,
        OP_BRANCH,
        OP_ARM,
        OP_READ,
        OP_MOVE_REF,
        OP_DROP_REF,
        OP_ROLLBACK,
        OP_PLANT,
        OP_DROP_FILES,
        OP_NEIGHBOUR,
        OP_HOSTILE,
        OP_DURING_LISTING,
    }
)
INTERLOPER_KINDS: frozenset[str] = frozenset(
    {OP_APPEND, OP_DELETE, OP_UPSERT, OP_COMMIT_STAGED, OP_TAG, OP_BRANCH, OP_MOVE_REF, OP_DROP_REF, OP_ROLLBACK}
)
"""What another client may do between a maintainer's load and its commit, or during its listing."""


@dataclass(frozen=True, slots=True)
class Op:
    kind: str
    args: Mapping[str, Any] = field(default_factory=dict)

    def __post_init__(self) -> None:
        if self.kind not in KINDS:
            raise UsageError(f"unknown operation kind {self.kind!r}")

    def to_json(self) -> dict[str, Any]:
        return {"kind": self.kind, "args": dict(self.args)}

    @staticmethod
    def from_json(raw: Mapping[str, Any]) -> Op:
        return Op(kind=str(raw["kind"]), args=dict(raw.get("args", {})))


class AppendOptions(TypedDict, total=False):
    """How an append is written. Row i goes to day ``days[i % len(days)]``."""

    days: Sequence[int]
    files: int
    writer: int
    via: str


def append(first_key: int, rows: int, **how: Unpack[AppendOptions]) -> Op:
    """Append ``rows`` rows with keys from ``first_key``."""
    args = {
        "first_key": first_key,
        "rows": rows,
        "days": list(how.get("days", (0,))),
        "files": how.get("files", 1),
        "writer": how.get("writer", 0),
        "via": how.get("via", VIA_DIRECT),
    }
    return Op(OP_APPEND, args)


def stage(staged: int, first_key: int, rows: int, *, days: Sequence[int] = (0,), files: int = 1) -> Op:
    """Write the files of an append and leave the commit for ``commit_staged``."""
    return Op(OP_STAGE, {"id": staged, "first_key": first_key, "rows": rows, "days": list(days), "files": files})


def commit_staged(staged: int) -> Op:
    return Op(OP_COMMIT_STAGED, {"id": staged})


def delete(keys: Sequence[int], *, mode: DeleteMode = DeleteMode.POSITION, writer: int = 0) -> Op:
    return Op(OP_DELETE, {"keys": list(keys), "mode": mode.value, "writer": writer})


def upsert(keys: Sequence[int], *, mode: DeleteMode = DeleteMode.POSITION, writer: int = 0) -> Op:
    return Op(OP_UPSERT, {"keys": list(keys), "mode": mode.value, "writer": writer})


def start(
    run: int,
    op: OpKind,
    *,
    engine: int = 0,
    partitions: Sequence[str] | None = None,
    options: Mapping[str, Any] | None = None,
) -> Op:
    """Start a maintenance run. Option names are those of ``tidewater.engine.config.EngineConfig``;
    ``older_than_age_ms`` is an age, as it is there."""
    return Op(
        OP_START,
        {
            "run": run,
            "op": op.value,
            "engine": engine,
            "partitions": list(partitions) if partitions is not None else None,
            "options": dict(options or {}),
        },
    )


def step(run: int) -> Op:
    """Advance a maintenance run by one phase."""
    return Op(OP_STEP, {"run": run})


def finish(run: int) -> Op:
    """Advance a maintenance run until it ends."""
    return Op(OP_FINISH, {"run": run})


def advance(ms: int, *, force: bool = False) -> Op:
    """Move the clock. Without ``force`` the world refuses a move that would leave in-flight
    work older than half the grace window (docs/adr/0032)."""
    return Op(OP_ADVANCE, {"ms": ms, "force": True} if force else {"ms": ms})


def _ref_args(name: str, back: int, max_age_ms: int | None) -> dict[str, Any]:
    args: dict[str, Any] = {"name": name, "back": back}
    if max_age_ms is not None:
        args["max_age_ms"] = max_age_ms
    return args


def tag(name: str, *, back: int = 0, max_age_ms: int | None = None) -> Op:
    """Tag the snapshot ``back`` commits behind the head of main. With ``max_age_ms`` the tag
    carries ``max-ref-age-ms``, so an expiry may remove it once its snapshot is that old."""
    return Op(OP_TAG, _ref_args(name, back, max_age_ms))


def branch(name: str, *, back: int = 0, max_age_ms: int | None = None) -> Op:
    return Op(OP_BRANCH, _ref_args(name, back, max_age_ms))


def move_ref(name: str, *, back: int = 0) -> Op:
    """Point an existing tag or branch at the snapshot ``back`` commits behind the head of main."""
    return Op(OP_MOVE_REF, {"name": name, "back": back})


def drop_ref(name: str) -> Op:
    return Op(OP_DROP_REF, {"name": name})


def rollback(back: int = 1) -> Op:
    """Move main ``back`` commits back. The model follows: the rows of that snapshot are live again."""
    return Op(OP_ROLLBACK, {"back": back})


def plant(name: str) -> Op:
    """Write a file under the table's data directory that no metadata references."""
    return Op(OP_PLANT, {"name": name})


def drop_files(partition: int = 0) -> Op:
    """A writer removes the data files of one partition and keeps the delete files that
    pointed into them. ``partition`` picks among the partitions that have delete files."""
    return Op(OP_DROP_FILES, {"partition": partition})


def neighbour(relation: str) -> Op:
    """Create another table whose location is ``nested`` in the table's, is ``containing`` it,
    or is the same (``clone``: registered from the table's current metadata file)."""
    return Op(OP_NEIGHBOUR, {"relation": relation})


def hostile(variant: str, *, file: int = 0) -> Op:
    """Leave an unreferenced snapshot that names a live data file under another spelling
    (``trailing-slash``, ``dot-dot``, ``scheme``) or a file ``outside`` the table location."""
    return Op(OP_HOSTILE, {"variant": variant, "file": file})


def _require_interloper(action: Op) -> None:
    if action.kind not in INTERLOPER_KINDS:
        raise UsageError(f"{action.kind!r} is not something another client does while a maintainer works")


def during_listing(action: Op, *, engine: int = 0) -> Op:
    """Another client does ``action`` while the maintainer's next listing runs: every object
    has been listed and the maintainer has not been told yet that the listing is complete."""
    _require_interloper(action)
    return Op(OP_DURING_LISTING, {"engine": engine, "action": action.to_json()})


class FaultOptions(TypedDict, total=False):
    """The parameters of a fault; all are optional.

    ``first_key`` and ``rows`` describe the append another writer commits when a conflict
    fault fires, or ``delete_keys`` the rows it deletes instead; ``skew_ms`` is the offset for
    clock skew.

    ``then`` lists the faults of the commit attempts that follow the one this fault fires on,
    in order. ``late_loads`` is how many loads of the maintainer do not see a late commit.
    ``action`` is what the other client does when a conflict fault fires, in place of the
    append: any operation of ``INTERLOPER_KINDS``; it need not conflict with the maintainer's
    commit. ``status`` is the HTTP status an applied commit is answered with in the engine tier."""

    engine: int
    count: int
    store_op: StoreOp | None
    path_part: str
    first_key: int
    rows: int
    skew_ms: int
    delete_keys: Sequence[int]
    then: Sequence[FaultKind]
    late_loads: int | None
    action: Op | None
    status: int | None


def _optional_fault_args(options: FaultOptions) -> dict[str, Any]:
    """The arguments an arm operation carries only when they were given."""
    action = options.get("action")
    if action is not None:
        _require_interloper(action)
    extra: dict[str, Any] = {}
    if options.get("then"):
        extra["then"] = [kind.value for kind in options["then"]]
    if options.get("late_loads") is not None:
        extra["late_loads"] = options["late_loads"]
    if action is not None:
        extra["action"] = action.to_json()
    if options.get("status") is not None:
        extra["status"] = options["status"]
    return extra


def arm(fault: FaultKind, **options: Unpack[FaultOptions]) -> Op:
    """Arm a fault on one maintainer."""
    store_op = options.get("store_op")
    args = {
        **_optional_fault_args(options),
        "fault": fault.value,
        "engine": options.get("engine", 0),
        "count": options.get("count", 1),
        "store_op": store_op.value if store_op is not None else None,
        "path_part": options.get("path_part", ""),
        "first_key": options.get("first_key", 0),
        "rows": options.get("rows", 1),
        "skew_ms": options.get("skew_ms", 0),
        "delete_keys": list(options.get("delete_keys", ())),
    }
    return Op(OP_ARM, args)


def read() -> Op:
    """Read every retained snapshot through every reader, whether or not anything changed."""
    return Op(OP_READ, {})
