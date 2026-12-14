import json

import pytest

from tidewater.core.canonical import canonical_json
from tidewater.core.errors import UsageError
from tidewater.core.plan import Action, CostEstimate, Plan, Requests
from tidewater.core.types import OpKind


def _plan() -> Plan:
    requests = Requests(class_a=3, class_b=7, bytes_read=100, bytes_written=90)
    cost = CostEstimate(requests, dollars={"r2": 0.1}, terms={"x": 1.0})
    action = Action(
        id="a1",
        op=OpKind.COMPACT,
        partition_path="ts_day=2026-12-01",
        inputs=("s3://b/t/data/1.parquet", "s3://b/t/data/2.parquet"),
        delete_inputs=("s3://b/t/data/d.parquet",),
        input_bytes=100,
        input_rows=10,
        params={"target_file_size_bytes": 64},
        cost=cost,
        reason="2 small files",
    )
    return Plan(table="ns.t", table_location="s3://b/t", starting_snapshot_id=7, created_at_ms=5, actions=(action,))


def test_plan_round_trips_and_hash_is_stable() -> None:
    plan = _plan()
    again = Plan.from_json(plan.to_json())
    assert again == plan
    assert again.sha256 == plan.sha256
    assert json.loads(plan.to_json())["sha256"] == plan.sha256


def test_plan_rejects_tampering() -> None:
    raw = json.loads(_plan().to_json())
    raw["actions"][0]["inputs"].append("s3://b/other/x.parquet")
    with pytest.raises(UsageError, match="hash"):
        Plan.from_json(json.dumps(raw))


def test_plan_rejects_unknown_version() -> None:
    raw = json.loads(_plan().to_json())
    raw["plan_version"] = 99
    with pytest.raises(UsageError, match="version"):
        Plan.from_json(json.dumps(raw))


def test_canonical_json_sorts_keys() -> None:
    assert canonical_json({"b": 1, "a": [2, 1]}) == '{"a":[2,1],"b":1}'
