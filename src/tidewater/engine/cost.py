"""The cost calls the planner needs.

There is one cost vocabulary, the meter's (docs/adr/0078): every operation describes what it
will read, write, list and delete as one of the shapes in ``tidewater.meter.cost`` and hands
it to a ``CostPredictor``. The planner does no cost arithmetic and this package defines no
shape of its own. ``engine.priced_cost.PricedCostPredictor`` is the implementation, with
price tables for dollar figures or without them for request counts only.
"""

from __future__ import annotations

from typing import Protocol

from tidewater.core.plan import CostEstimate
from tidewater.meter.cost import CompactionShape, DanglingShape, ExpireShape, OrphanShape

__all__ = ["CompactionShape", "CostPredictor", "DanglingShape", "ExpireShape", "OrphanShape"]


class CostPredictor(Protocol):
    def compaction(self, shape: CompactionShape) -> CostEstimate: ...

    def expire(self, shape: ExpireShape) -> CostEstimate: ...

    def orphans(self, shape: OrphanShape) -> CostEstimate: ...

    def dangling(self, shape: DanglingShape) -> CostEstimate: ...
