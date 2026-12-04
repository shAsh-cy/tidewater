"""Plan files: operations, inputs, predicted cost, starting snapshot and a content hash."""

from __future__ import annotations

import hashlib
import json
from collections.abc import Mapping
from dataclasses import dataclass, field
from typing import Any

from tidewater.core.errors import UsageError
from tidewater.core.types import OpKind

PLAN_VERSION = 1


@dataclass(frozen=True, slots=True)
class CostEstimate:
    """Predicted storage cost of one action. ``terms`` names every term of the cost model."""

    class_a: int = 0
    class_b: int = 0
    free_ops: int = 0
    bytes_read: int = 0
    bytes_written: int = 0
    dollars: Mapping[str, float] = field(default_factory=dict)
    payback_reads: float | None = None
    terms: Mapping[str, float] = field(default_factory=dict)

    def to_dict(self) -> dict[str, Any]:
        return {
            "class_a": self.class_a,
            "class_b": self.class_b,
            "free_ops": self.free_ops,
            "bytes_read": self.bytes_read,
            "bytes_written": self.bytes_written,
            "dollars": dict(self.dollars),
            "payback_reads": self.payback_reads,
            "terms": dict(self.terms),
        }

    @staticmethod
    def from_dict(raw: Mapping[str, Any]) -> CostEstimate:
        return CostEstimate(
            class_a=int(raw["class_a"]),
            class_b=int(raw["class_b"]),
            free_ops=int(raw["free_ops"]),
            bytes_read=int(raw["bytes_read"]),
            bytes_written=int(raw["bytes_written"]),
            dollars=dict(raw["dollars"]),
            payback_reads=raw["payback_reads"],
            terms=dict(raw["terms"]),
        )


@dataclass(frozen=True, slots=True)
class Action:
    """One planned unit of work: one partition group, one expiry, one cleanup pass."""

    id: str
    op: OpKind
    partition_path: str | None
    inputs: tuple[str, ...]
    delete_inputs: tuple[str, ...] = ()
    input_bytes: int = 0
    input_rows: int = 0
    params: Mapping[str, Any] = field(default_factory=dict)
    cost: CostEstimate = field(default_factory=CostEstimate)
    reason: str = ""

    def to_dict(self) -> dict[str, Any]:
        return {
            "id": self.id,
            "op": self.op.value,
            "partition_path": self.partition_path,
            "inputs": list(self.inputs),
            "delete_inputs": list(self.delete_inputs),
            "input_bytes": self.input_bytes,
            "input_rows": self.input_rows,
            "params": dict(self.params),
            "cost": self.cost.to_dict(),
            "reason": self.reason,
        }

    @staticmethod
    def from_dict(raw: Mapping[str, Any]) -> Action:
        return Action(
            id=str(raw["id"]),
            op=OpKind(raw["op"]),
            partition_path=raw["partition_path"],
            inputs=tuple(raw["inputs"]),
            delete_inputs=tuple(raw["delete_inputs"]),
            input_bytes=int(raw["input_bytes"]),
            input_rows=int(raw["input_rows"]),
            params=dict(raw["params"]),
            cost=CostEstimate.from_dict(raw["cost"]),
            reason=str(raw["reason"]),
        )


@dataclass(frozen=True, slots=True)
class Plan:
    """A dry-run result. The plan never authorizes a delete by itself (section 3.8)."""

    table: str
    table_location: str
    starting_snapshot_id: int | None
    created_at_ms: int
    actions: tuple[Action, ...]
    config: Mapping[str, Any] = field(default_factory=dict)
    plan_version: int = PLAN_VERSION

    def body(self) -> dict[str, Any]:
        return {
            "plan_version": self.plan_version,
            "table": self.table,
            "table_location": self.table_location,
            "starting_snapshot_id": self.starting_snapshot_id,
            "created_at_ms": self.created_at_ms,
            "config": dict(self.config),
            "actions": [a.to_dict() for a in self.actions],
        }

    @property
    def sha256(self) -> str:
        return hashlib.sha256(canonical_json(self.body()).encode()).hexdigest()

    def to_json(self) -> str:
        return canonical_json({**self.body(), "sha256": self.sha256})

    @staticmethod
    def from_json(text: str) -> Plan:
        raw = json.loads(text)
        if raw.get("plan_version") != PLAN_VERSION:
            raise UsageError(f"unsupported plan version: {raw.get('plan_version')!r}")
        plan = Plan(
            table=str(raw["table"]),
            table_location=str(raw["table_location"]),
            starting_snapshot_id=raw["starting_snapshot_id"],
            created_at_ms=int(raw["created_at_ms"]),
            actions=tuple(Action.from_dict(a) for a in raw["actions"]),
            config=dict(raw["config"]),
        )
        if raw.get("sha256") != plan.sha256:
            raise UsageError("plan file hash does not match its content")
        return plan


def canonical_json(value: Any) -> str:
    """Canonical JSON: sorted keys, no insignificant whitespace, UTF-8."""
    return json.dumps(value, sort_keys=True, separators=(",", ":"), ensure_ascii=False)
