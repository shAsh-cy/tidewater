"""Tidewater's reference maintenance engine behind core.protocols.MaintenanceEngine."""

from __future__ import annotations

from collections.abc import Sequence

import tidewater
from tidewater.core.errors import UsageError
from tidewater.core.plan import Plan
from tidewater.core.protocols import MaintenanceRequest
from tidewater.core.types import OpKind
from tidewater.engine.compaction import CompactionOperation
from tidewater.engine.config import EngineConfig
from tidewater.engine.context import EngineContext
from tidewater.engine.dangling import DanglingOperation
from tidewater.engine.expiry import ExpiryOperation
from tidewater.engine.orphans import OrphanOperation
from tidewater.engine.run import Operation, PhasedRun


def start_run(
    ctx: EngineContext,
    identifier: str,
    op: OpKind,
    *,
    planned: Plan | None = None,
    partitions: Sequence[str] | None = None,
) -> PhasedRun:
    """A phased run of one operation. With ``planned`` it executes that plan's actions for
    ``op``, re-deriving everything from the table as it is now; without, it plans first.

    Raises UsageError when ``partitions`` is given for an operation other than compaction:
    expiry, orphan cleanup and dangling-delete removal have no per-partition form here, and
    acting on the whole table would be more than was asked for."""
    if partitions is not None and op is not OpKind.COMPACT:
        raise UsageError(
            f"{op.value} acts on the whole table and cannot be restricted to partitions; "
            "only compact takes a partition filter"
        )
    run_id = ctx.ids.uuid()
    operation: Operation
    if op is OpKind.COMPACT:
        operation = CompactionOperation(ctx, identifier, run_id, planned, partitions)
    elif op is OpKind.EXPIRE:
        operation = ExpiryOperation(ctx, identifier, run_id, planned)
    elif op is OpKind.ORPHANS:
        operation = OrphanOperation(ctx, identifier, run_id, planned)
    else:
        operation = DanglingOperation(ctx, identifier, run_id, planned)
    return PhasedRun(operation, ctx.meter)


class TidewaterEngine:
    """On format v3 tables expiry and orphan cleanup work; compaction and dangling-delete
    removal end with outcome kind ``refused`` (docs/adr/0005)."""

    name = "tidewater"
    version = tidewater.__version__

    def __init__(self, ctx: EngineContext) -> None:
        self._ctx = ctx

    def capabilities(self) -> frozenset[OpKind]:
        return frozenset({OpKind.COMPACT, OpKind.EXPIRE, OpKind.ORPHANS, OpKind.DANGLING})

    def start(self, request: MaintenanceRequest) -> PhasedRun:
        """Raises UsageError for unknown or invalid options and for a partition filter on an
        operation that cannot honour it."""
        config = EngineConfig.from_options(request.options, base=self._ctx.config)
        return start_run(self._ctx.with_config(config), request.table, request.op, partitions=request.partitions)
