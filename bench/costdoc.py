"""Shaping predicted and measured costs into ``CostOperation`` entries of ``evidence/cost.json``."""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from typing import Any

from bench.stats import median_abs
from tidewater.core.plan import Action
from tidewater.meter.cost import prediction_error
from tidewater.meter.meter import Requests

ERROR_FIELDS = ("class_a", "class_b", "bytes_written")


def predicted_requests(actions: Sequence[Action]) -> Requests:
    """The planner's estimates for the actions of one operation, summed."""
    return Requests(
        class_a=sum(action.cost.class_a for action in actions),
        class_b=sum(action.cost.class_b for action in actions),
        free_ops=sum(action.cost.free_ops for action in actions),
        bytes_read=sum(action.cost.bytes_read for action in actions),
        bytes_written=sum(action.cost.bytes_written for action in actions),
    )


def combined_payback(actions: Sequence[Action], price_table_id: str) -> float | None:
    """Payback of several actions taken together: total cost over total saving per read.

    One action's saving per full read is its cost divided by its payback. Actions without a
    payback save nothing and add only cost. None when no action saves anything.
    """
    cost = 0.0
    saving = 0.0
    for action in actions:
        dollars = float(action.cost.dollars.get(price_table_id, 0.0))
        cost += dollars
        if action.cost.payback_reads:
            saving += dollars / action.cost.payback_reads
    return cost / saving if saving > 0 else None


def operation_entry(  # noqa: PLR0913 - one argument per field of the published entry
    entry_id: str,
    label: str,
    op: str,
    scenario: str,
    tier: str,
    *,
    predicted: Requests,
    measured: Requests,
    minimum: Requests | None,
    payback_reads: float | None,
) -> dict[str, Any]:
    return {
        "id": entry_id,
        "label": label,
        "op": op,
        "scenario": scenario,
        "tier": tier,
        "predicted": predicted.to_dict(),
        "measured": measured.to_dict(),
        "minimum": minimum.to_dict() if minimum is not None else None,
        "payback_reads": payback_reads,
    }


def _requests(raw: Mapping[str, Any]) -> Requests:
    return Requests(
        class_a=int(raw["class_a"]),
        class_b=int(raw["class_b"]),
        free_ops=int(raw["free_ops"]),
        bytes_read=int(raw["bytes_read"]),
        bytes_written=int(raw["bytes_written"]),
    )


def prediction_errors(operations: Sequence[Mapping[str, Any]]) -> dict[str, float]:
    """Median absolute percent error per field over the operations where it is defined."""
    errors = [prediction_error(_requests(op["predicted"]), _requests(op["measured"])) for op in operations]
    found: dict[str, float] = {}
    for name in ERROR_FIELDS:
        middle = median_abs([error[name] for error in errors])
        if middle is not None:
            found[f"{name}_median_abs_pct"] = middle
    return found
