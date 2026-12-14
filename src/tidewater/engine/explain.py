"""A plan as readable lines: every decision with its cost terms and payback."""

from __future__ import annotations

from tidewater.core.plan import Action, Plan
from tidewater.core.types import OpKind


def _cost_lines(action: Action) -> list[str]:
    cost = action.cost
    sent = cost.requests
    lines = [
        f"    requests: class A {sent.class_a}, class B {sent.class_b}, free {sent.free_ops}",
        f"    bytes: read {sent.bytes_read}, written {sent.bytes_written}",
    ]
    lines.extend(f"    term {name}: {cost.terms[name]:g}" for name in sorted(cost.terms))
    lines.extend(f"    cost {name}: {cost.dollars[name]:.6f} USD" for name in sorted(cost.dollars))
    if cost.payback_reads is None and action.op is OpKind.COMPACT and not cost.dollars:
        lines.append("    payback: not computed; it is a ratio of dollars and no price table was given")
    elif cost.payback_reads is None:
        lines.append("    payback: none; a scan needs no fewer requests afterwards")
    else:
        lines.append(f"    payback: after {cost.payback_reads:.1f} scan(s) of these files")
    return lines


def _action_lines(action: Action) -> list[str]:
    where = f" in partition {action.partition_path}" if action.partition_path else ""
    lines = [
        f"{action.id}: {action.op.value}{where}",
        f"    why: {action.reason}",
        f"    inputs: {len(action.inputs)} ({action.input_bytes} bytes, {action.input_rows} rows), "
        f"{len(action.delete_inputs)} delete file(s)",
    ]
    return lines + _cost_lines(action)


def explain(plan: Plan) -> list[str]:
    start = "none (empty table)" if plan.starting_snapshot_id is None else str(plan.starting_snapshot_id)
    lines = [
        f"plan {plan.sha256} for {plan.table} at {plan.table_location}",
        f"starting snapshot: {start}; created at {plan.created_at_ms} ms; {len(plan.actions)} action(s)",
    ]
    if not plan.actions:
        lines.append("nothing to do")
    for action in plan.actions:
        lines.extend(_action_lines(action))
    return lines
