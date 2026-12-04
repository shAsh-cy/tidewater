"""CostPredictor backed by the meter package's price model, so plans carry dollar figures."""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass, field

from tidewater.core.plan import CostEstimate
from tidewater.engine.cost import CompactionShape, MetadataShape
from tidewater.meter import cost as meter_cost
from tidewater.meter.prices import PriceTable, load_price_tables


def default_price_tables() -> tuple[PriceTable, ...]:
    """The packaged tables, R2 first: the first table classifies requests."""
    tables = load_price_tables()
    return (tables["r2"], *(t for name, t in sorted(tables.items()) if name != "r2"))


@dataclass(frozen=True, slots=True)
class PricedCostPredictor:
    """Delegates every prediction to ``tidewater.meter.cost``. No arithmetic lives here."""

    prices: Sequence[PriceTable] = field(default_factory=default_price_tables)
    model: meter_cost.CostModel = field(default_factory=meter_cost.CostModel)

    def compaction(self, shape: CompactionShape) -> CostEstimate:
        priced = meter_cost.CompactionShape(
            input_files=shape.input_files,
            input_bytes=shape.input_bytes,
            delete_files=shape.delete_files,
            delete_bytes=shape.delete_bytes,
            output_files=shape.output_files,
            output_bytes=shape.output_bytes,
            manifests_read=shape.manifests_read,
            manifests_written=shape.manifests_written,
        )
        return meter_cost.predict_compaction(priced, self.prices, self.model)

    def expire(self, shape: MetadataShape) -> CostEstimate:
        priced = meter_cost.ExpireShape(
            manifest_lists_read=shape.files_read,
            manifests_read=shape.manifests_read,
            files_deleted=shape.deleted_objects,
        )
        return meter_cost.predict_expire(priced, self.prices, self.model)

    def orphans(self, shape: MetadataShape) -> CostEstimate:
        return meter_cost.predict_orphans(
            shape.listed_objects,
            shape.manifests_read,
            shape.deleted_objects,
            self.prices,
            self.model,
            manifest_lists_read=max(1, shape.files_read),
        )

    def dangling(self, shape: MetadataShape) -> CostEstimate:
        priced = meter_cost.DanglingShape(
            manifests_read=shape.manifests_read,
            manifests_written=shape.manifests_written,
        )
        return meter_cost.predict_dangling(priced, self.prices, self.model)
