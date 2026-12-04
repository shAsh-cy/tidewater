"""Applying a plan file (plan section 3.8).

The plan says what to work on; it proves nothing. The table is re-read, the plan is refused
when it no longer describes the table, and every operation derives its work again from
fresh metadata, narrowed to what the plan lists.
"""

from __future__ import annotations

from tidewater.core.outcome import Outcome
from tidewater.core.plan import Plan
from tidewater.engine.config import EngineConfig
from tidewater.engine.context import EngineContext
from tidewater.engine.engine import start_run
from tidewater.engine.planfile import check_applicable, planned_ops
from tidewater.engine.run import drive


def apply(ctx: EngineContext, plan: Plan, *, allow_delete: bool) -> list[Outcome]:
    """Run the plan's operations in order and return one outcome per operation.

    The work runs with the config recorded in the plan; only ``allow_delete`` comes from the
    caller. The age limit is the caller's ``plan_max_age_ms``.
    Raises RefusedError for a stale plan and UsageError for a plan with an invalid config.
    """
    state = ctx.catalog.load(plan.table)
    check_applicable(plan, state, now_ms=ctx.clock.now_ms(), max_age_ms=ctx.config.plan_max_age_ms)
    config = EngineConfig.from_options({**plan.config, "allow_delete": allow_delete})
    planned_ctx = ctx.with_config(config)
    return [drive(start_run(planned_ctx, plan.table, op, planned=plan)) for op in planned_ops(plan)]
