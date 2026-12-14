"""Everything an engine operation needs, constructed at the edge and passed in."""

from __future__ import annotations

import dataclasses
from dataclasses import dataclass, field

from tidewater.core.protocols import Catalog, Clock, IdSource, Meter, ObjectStore
from tidewater.engine.audit import AuditLog, MemoryAuditLog
from tidewater.engine.config import EngineConfig
from tidewater.engine.cost import CostPredictor
from tidewater.engine.priced_cost import unpriced_predictor
from tidewater.iceberg.committer import CommitSettings, Committer
from tidewater.iceberg.metadata import SnapshotMemo


@dataclass(frozen=True, slots=True)
class EngineContext:
    """The collaborators of one engine. Nothing here is built inside the engine.

    ``cost`` defaults to the cost model without price tables (request counts only) and ``audit`` to an in-memory chain;
    the command line passes the price model and a file-backed log.
    """

    catalog: Catalog
    store: ObjectStore
    clock: Clock
    ids: IdSource
    meter: Meter
    config: EngineConfig = field(default_factory=EngineConfig)
    cost: CostPredictor = field(default_factory=unpriced_predictor)
    audit: AuditLog = field(default_factory=MemoryAuditLog)

    def with_config(self, config: EngineConfig) -> EngineContext:
        return dataclasses.replace(self, config=config)

    def committer(self, catalog: Catalog | None = None, memo: SnapshotMemo | None = None) -> Committer:
        """A committer over this context's collaborators, optionally through another catalog
        facade and with a memo the caller also reads from."""
        return Committer(
            catalog if catalog is not None else self.catalog,
            self.store,
            self.clock,
            self.ids,
            self.meter,
            CommitSettings(retry=self.config.retry_policy()),
            memo if memo is not None else SnapshotMemo(),
        )
