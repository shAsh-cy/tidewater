from tidewater.engine.context import EngineContext
from tidewater.engine.cost import CompactionShape, DanglingShape, ExpireShape, OrphanShape
from tidewater.engine.priced_cost import PricedCostPredictor, default_price_tables, unpriced_predictor
from tidewater.meter import cost as meter_cost

SHAPE = CompactionShape(
    input_files=20,
    input_bytes=20_000_000,
    delete_files=3,
    delete_bytes=30_000,
    output_files=1,
    output_bytes=19_000_000,
    manifests_read=4,
    manifests_written=2,
)


def test_r2_is_the_classifying_table() -> None:
    assert default_price_tables()[0].id == "r2"


def test_the_engine_has_no_shape_of_its_own() -> None:
    """Quality review M3: two CompactionShape types were copied field by field."""
    assert CompactionShape is meter_cost.CompactionShape
    assert ExpireShape is meter_cost.ExpireShape
    assert OrphanShape is meter_cost.OrphanShape
    assert DanglingShape is meter_cost.DanglingShape


def test_compaction_estimate_carries_dollars_for_every_table() -> None:
    estimate = PricedCostPredictor().compaction(SHAPE)
    assert estimate.requests.class_a == 1 + 2 + 1
    assert estimate.requests.class_b == 20 + 3 + 1 + 4
    assert set(estimate.dollars) >= {"r2", "s3"}
    assert estimate.dollars["r2"] > 0
    assert estimate.payback_reads is not None
    assert estimate == meter_cost.predict_compaction(SHAPE, default_price_tables(), meter_cost.CostModel())


def test_metadata_operations_are_priced() -> None:
    predictor = PricedCostPredictor()
    expire = predictor.expire(ExpireShape(manifest_lists_read=2, manifests_read=5, files_deleted=7))
    assert (expire.requests.class_a, expire.requests.class_b, expire.requests.free_ops) == (0, 14, 7)
    orphans = predictor.orphans(OrphanShape(objects_listed=2500, manifests_read=5, files_deleted=4))
    assert (orphans.requests.class_a, orphans.requests.class_b, orphans.requests.free_ops) == (3, 1 + 5 + 4, 4)
    dangling = predictor.dangling(DanglingShape(manifests_read=3, manifests_written=1, delete_files_read=2))
    assert (dangling.requests.class_a, dangling.requests.class_b) == (2, 1 + 3 + 2)


def test_the_default_predictor_is_the_same_model_without_prices() -> None:
    unpriced = unpriced_predictor()
    assert isinstance(unpriced, PricedCostPredictor)
    assert unpriced.prices == ()
    priced = PricedCostPredictor().compaction(SHAPE)
    counted = unpriced.compaction(SHAPE)
    assert (counted.requests.class_a, counted.requests.class_b, counted.terms) == (
        priced.requests.class_a,
        priced.requests.class_b,
        priced.terms,
    )
    assert (counted.dollars, counted.payback_reads) == ({}, None)
    default = EngineContext.__dataclass_fields__["cost"].default_factory
    assert default is unpriced_predictor
