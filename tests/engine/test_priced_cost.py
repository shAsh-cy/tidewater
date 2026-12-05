from tidewater.engine.cost import CompactionShape, MetadataShape
from tidewater.engine.priced_cost import PricedCostPredictor, default_price_tables


def test_r2_is_the_classifying_table() -> None:
    assert default_price_tables()[0].id == "r2"


def test_compaction_estimate_carries_dollars_for_every_table() -> None:
    shape = CompactionShape(
        input_files=20,
        input_bytes=20_000_000,
        delete_files=3,
        delete_bytes=30_000,
        output_files=1,
        output_bytes=19_000_000,
        manifests_read=4,
        manifests_written=2,
    )
    estimate = PricedCostPredictor().compaction(shape)
    assert estimate.class_a >= 3
    assert estimate.class_b >= 27
    assert set(estimate.dollars) >= {"r2", "s3"}
    assert estimate.dollars["r2"] > 0
    assert estimate.payback_reads is not None


def test_metadata_operations_are_priced() -> None:
    predictor = PricedCostPredictor()
    expire = predictor.expire(MetadataShape(manifests_read=5, files_read=2, deleted_objects=7))
    assert (expire.class_a, expire.class_b, expire.free_ops) == (0, 14, 7)
    orphans = predictor.orphans(MetadataShape(manifests_read=5, listed_objects=2500, deleted_objects=4))
    assert orphans.class_a == 3
    assert orphans.free_ops == 4
    dangling = predictor.dangling(MetadataShape(manifests_read=3, manifests_written=1))
    assert (dangling.class_a, dangling.class_b) == (2, 4)
