"""CostPredictor backed by the meter package's price model, so plans carry dollar figures."""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass, field

from tidewater.core.plan import CostEstimate
from tidewater.engine.cost import CompactionShape, DanglingShape, ExpireShape, OrphanShape
from tidewater.meter import cost as meter_cost
from tidewater.meter.prices import PriceTable, load_price_tables


def default_price_tables() -> tuple[PriceTable, ...]:
    """The packaged tables, R2 first: the first table classifies requests."""
    tables = load_price_tables()
    return (tables["r2"], *(t for name, t in sorted(tables.items()) if name != "r2"))


@dataclass(frozen=True, slots=True)
class PricedCostPredictor:
    """Delegates every prediction to ``tidewater.meter.cost``. No arithmetic lives here.

    With ``prices=()`` the estimate has request counts by class and no dollar figures.
    """

    prices: Sequence[PriceTable] = field(default_factory=default_price_tables)
    model: meter_cost.CostModel = field(default_factory=meter_cost.CostModel)

    def compaction(self, shape: CompactionShape) -> CostEstimate:
        return meter_cost.predict_compaction(shape, self.prices, self.model)

    def expire(self, shape: ExpireShape) -> CostEstimate:
        return meter_cost.predict_expire(shape, self.prices, self.model)

    def orphans(self, shape: OrphanShape) -> CostEstimate:
        return meter_cost.predict_orphans(shape, self.prices, self.model)

    def dangling(self, shape: DanglingShape) -> CostEstimate:
        return meter_cost.predict_dangling(shape, self.prices, self.model)


def unpriced_predictor() -> PricedCostPredictor:
    """The same model without price tables: what an engine context uses by default."""
    return PricedCostPredictor(prices=())
