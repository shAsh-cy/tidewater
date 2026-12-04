"""Assembling plans and deciding whether a plan may still be applied (plan section 3.8)."""

from __future__ import annotations

from collections.abc import Sequence

from tidewater.core.errors import PathSafetyError, RefusedError
from tidewater.core.plan import Action, Plan
from tidewater.core.protocols import TableState
from tidewater.core.types import OpKind
from tidewater.engine.context import EngineContext
from tidewater.iceberg.metadata import MAIN_BRANCH
from tidewater.iceberg.paths import normalize_location

OP_ORDER: tuple[OpKind, ...] = (OpKind.COMPACT, OpKind.DANGLING, OpKind.EXPIRE, OpKind.ORPHANS)
"""The order operations are planned and applied in: rewrite, drop dangling deletes, expire
snapshots, then remove what nothing references any more."""


def head_snapshot_id(state: TableState) -> int | None:
    reference = state.metadata.refs.get(MAIN_BRANCH)
    return reference.snapshot_id if reference is not None else None


def assemble_plan(ctx: EngineContext, state: TableState, actions: Sequence[Action]) -> Plan:
    """A plan pinned to the current head of ``main``, recording every config value."""
    return Plan(
        table=state.identifier,
        table_location=state.metadata.location,
        starting_snapshot_id=head_snapshot_id(state),
        created_at_ms=ctx.clock.now_ms(),
        actions=tuple(actions),
        config=ctx.config.to_dict(),
    )


def actions_for(plan: Plan, op: OpKind) -> tuple[Action, ...]:
    return tuple(action for action in plan.actions if action.op is op)


def planned_ops(plan: Plan) -> tuple[OpKind, ...]:
    present = {action.op for action in plan.actions}
    return tuple(op for op in OP_ORDER if op in present)


def starting_snapshot_gone(plan: Plan, state: TableState) -> bool:
    return plan.starting_snapshot_id is not None and state.metadata.snapshot_by_id(plan.starting_snapshot_id) is None


def plan_too_old(plan: Plan, now_ms: int, max_age_ms: int) -> bool:
    return now_ms - plan.created_at_ms > max_age_ms


def location_changed(plan: Plan, state: TableState) -> bool:
    try:
        return normalize_location(plan.table_location) != normalize_location(state.metadata.location)
    except PathSafetyError:
        return True


def check_applicable(plan: Plan, state: TableState, *, now_ms: int, max_age_ms: int) -> None:
    """Raise RefusedError when the plan no longer describes this table."""
    if location_changed(plan, state):
        raise RefusedError(
            f"plan was made for location {plan.table_location}; the table is now at {state.metadata.location}"
        )
    if plan_too_old(plan, now_ms, max_age_ms):
        raise RefusedError(f"plan is {now_ms - plan.created_at_ms} ms old; the limit is {max_age_ms} ms. Plan again")
    if starting_snapshot_gone(plan, state):
        raise RefusedError(
            f"the plan's starting snapshot {plan.starting_snapshot_id} is no longer in the table metadata. Plan again"
        )
