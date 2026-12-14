"""Applying a plan file (plan section 3.8).

The plan says what to work on; it proves nothing. The table is re-read, the plan is refused
when it no longer describes the table, and every operation derives its work again from
fresh metadata, narrowed to what the plan lists. The safety limits are those of the apply
invocation: a plan file cannot weaken them.
"""

from __future__ import annotations

from tidewater.core.errors import RefusedError
from tidewater.core.outcome import Outcome
from tidewater.core.plan import Plan
from tidewater.core.protocols import drive
from tidewater.engine.config import weaker_limits
from tidewater.engine.context import EngineContext
from tidewater.engine.engine import start_run
from tidewater.engine.planfile import check_applicable, planned_ops


def apply(
    ctx: EngineContext, plan: Plan, *, allow_delete: bool, accept_weaker_plan_limits: bool = False
) -> list[Outcome]:
    """Run the plan's operations in order and return one outcome per operation.

    The work settings (sizes, thresholds, retention, retries) are those recorded in the
    plan. The safety limits (``grace_ms``, ``max_delete_fraction``, ``unsafe_short_grace``),
    ``allow_delete`` and the plan age limit are those of ``ctx.config`` and the arguments:
    the caller's. A plan that records weaker limits than the caller's was made, or edited,
    to delete more than this run allows; it is refused unless
    ``accept_weaker_plan_limits`` is given, and then still runs with the caller's limits.
    Raises RefusedError for a stale plan or weaker limits and UsageError for a plan with an
    invalid config.
    """
    state = ctx.catalog.load(plan.table)
    check_applicable(plan, state, now_ms=ctx.clock.now_ms(), max_age_ms=ctx.config.plan_max_age_ms)
    weaker = weaker_limits(plan.config, ctx.config)
    if weaker and not accept_weaker_plan_limits:
        raise RefusedError(
            f"the plan records weaker safety limits than this run: {'; '.join(weaker)}. "
            "Give apply the limits it should run with, or accept the plan as it is explicitly; "
            "either way the limits of this run apply"
        )
    config = ctx.config.for_plan(plan.config, allow_delete=allow_delete)
    planned_ctx = ctx.with_config(config)
    return [drive(start_run(planned_ctx, plan.table, op, planned=plan)) for op in planned_ops(plan)]
