"""The recorded operation: what the scheduler, the state machine and the scenarios all emit.

An operation is a kind and JSON-able arguments. A run is fully described by its operation
list, which is what gets minimized and replayed. Operations name their inputs explicitly
(keys, run ids) so that a list with operations removed is still meaningful: an operation
whose target no longer exists is skipped when replayed.
"""

from __future__ import annotations

import json
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field
from typing import Any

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
    }
)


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


def dump_ops(ops: Sequence[Op]) -> str:
    return json.dumps([op.to_json() for op in ops], sort_keys=True, indent=1)


def load_ops(text: str) -> list[Op]:
    return [Op.from_json(raw) for raw in json.loads(text)]


def append(
    first_key: int,
    rows: int,
    *,
    days: Sequence[int] = (0,),
    files: int = 1,
    writer: int = 0,
    via: str = VIA_DIRECT,
) -> Op:
    """Append ``rows`` rows with keys from ``first_key``. Row i goes to day ``days[i % len(days)]``."""
    return Op(
        OP_APPEND,
        {"first_key": first_key, "rows": rows, "days": list(days), "files": files, "writer": writer, "via": via},
    )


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
    ``older_than_ms`` is an age, as it is there."""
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


def tag(name: str, *, back: int = 0) -> Op:
    """Tag the snapshot ``back`` commits behind the head of main."""
    return Op(OP_TAG, {"name": name, "back": back})


def branch(name: str, *, back: int = 0) -> Op:
    return Op(OP_BRANCH, {"name": name, "back": back})


def arm(  # noqa: PLR0913 - one keyword per fault parameter; all but the kind are optional
    fault: FaultKind,
    *,
    engine: int = 0,
    count: int = 1,
    store_op: StoreOp | None = None,
    path_part: str = "",
    first_key: int = 0,
    rows: int = 1,
    skew_ms: int = 0,
    delete_keys: Sequence[int] = (),
) -> Op:
    """Arm a fault on one maintainer. ``first_key`` and ``rows`` describe the append another
    writer commits when a conflict fault fires, or ``delete_keys`` the rows it deletes instead;
    ``skew_ms`` is the offset for clock skew."""
    return Op(
        OP_ARM,
        {
            "fault": fault.value,
            "engine": engine,
            "count": count,
            "store_op": store_op.value if store_op is not None else None,
            "path_part": path_part,
            "first_key": first_key,
            "rows": rows,
            "skew_ms": skew_ms,
            "delete_keys": list(delete_keys),
        },
    )


def read() -> Op:
    """Read every retained snapshot through every reader, whether or not anything changed."""
    return Op(OP_READ, {})
