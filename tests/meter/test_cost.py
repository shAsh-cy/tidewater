from __future__ import annotations

import pytest
from hypothesis import given
from hypothesis import strategies as st

from tidewater.core.errors import UsageError
from tidewater.core.plan import CostEstimate, Requests
from tidewater.core.units import MIB
from tidewater.meter.cost import (
    CompactionShape,
    CostModel,
    DanglingShape,
    ExpireShape,
    OrphanShape,
    list_requests,
    minimum_requests,
    payback_reads,
    predict_compaction,
    predict_dangling,
    predict_expire,
    predict_orphans,
    prediction_error,
    read_requests,
    write_requests,
)
from tidewater.meter.prices import load_price_tables
from tidewater.report.validate import load_schema
from tidewater.store.decorators import LIST_PAGE_SIZE

TABLES = load_price_tables()
R2 = TABLES["r2"]
PRICES = [R2, TABLES["s3"]]
MODEL = CostModel()
FRAGMENTED = CompactionShape(
    input_files=100,
    input_bytes=100 * MIB,
    delete_files=10,
    delete_bytes=MIB,
    output_files=1,
    output_bytes=100 * MIB,
    manifests_read=3,
    manifests_written=1,
)


def test_coefficients_match_report_schema() -> None:
    schema = load_schema()["definitions"]["Cost"]["properties"]["coefficients"]
    coefficients = MODEL.to_coefficients()
    assert set(schema["required"]) <= set(coefficients)
    assert set(coefficients) <= set(schema["properties"])


def test_model_rejects_non_positive_sizes() -> None:
    with pytest.raises(UsageError):
        CostModel(list_page_size=0)


def test_read_requests() -> None:
    assert read_requests(0, 0, MODEL) == 0
    assert read_requests(10, 10 * MIB, MODEL) == 10
    assert read_requests(1, 100 * MIB, MODEL) == 4
    assert read_requests(10, MIB, CostModel(requests_per_file_read=2.5)) == 25


def test_write_requests() -> None:
    assert write_requests(0, 0, MODEL) == (0, 0)
    assert write_requests(3, 3 * MIB, MODEL) == (3, 0)
    assert write_requests(1, 100 * MIB, MODEL) == (0, 7 + 2)
    assert write_requests(2, 200 * MIB, MODEL) == (0, 2 * 9)


def test_list_requests() -> None:
    assert [list_requests(n, MODEL) for n in (0, 1, 1000, 1001, 2500)] == [1, 1, 1, 2, 3]


def test_predict_compaction_terms_and_classes() -> None:
    estimate = predict_compaction(FRAGMENTED, PRICES, MODEL)
    assert estimate.terms == {
        "data_file_gets": 100,
        "delete_file_gets": 10,
        "manifest_list_gets": 1,
        "manifest_gets": 3,
        "output_puts": 0,
        "output_multipart_requests": 9,
        "manifest_puts": 1,
        "manifest_list_puts": 1,
    }
    assert (estimate.requests.class_a, estimate.requests.class_b, estimate.requests.free_ops) == (11, 114, 0)
    assert estimate.requests.bytes_read == 101 * MIB + 4 * 8192
    assert estimate.requests.bytes_written == 100 * MIB + 2 * 8192
    assert estimate.dollars["r2"] == pytest.approx(11 * 4.5e-6 + 114 * 0.36e-6)
    assert estimate.dollars["s3"] == pytest.approx(11 * 5e-6 + 114 * 0.4e-6)
    assert CostEstimate.from_dict(estimate.to_dict()) == estimate


def test_predict_compaction_that_writes_nothing() -> None:
    shape = CompactionShape(0, 0, 0, 0, 0, 0, manifests_read=2, manifests_written=0)
    estimate = predict_compaction(shape, PRICES, MODEL)
    assert (estimate.requests.class_a, estimate.requests.class_b) == (0, 3)
    assert estimate.payback_reads is None


def test_without_a_price_table_the_same_model_counts_requests_and_gives_no_dollars() -> None:
    """Quality review M3: the unpriced prediction is the priced one with nothing to multiply by."""
    shape = ExpireShape(manifest_lists_read=5, manifests_read=12, files_deleted=40)
    priced, unpriced = predict_expire(shape, PRICES, MODEL), predict_expire(shape, [], MODEL)
    assert (unpriced.requests.class_a, unpriced.requests.class_b, unpriced.requests.free_ops) == (0, 57, 40)
    assert (unpriced.requests.class_a, unpriced.requests.class_b, unpriced.requests.free_ops, unpriced.terms) == (
        priced.requests.class_a,
        priced.requests.class_b,
        priced.requests.free_ops,
        priced.terms,
    )
    assert unpriced.dollars == {}
    compaction = predict_compaction(FRAGMENTED, [], MODEL)
    assert compaction.terms == predict_compaction(FRAGMENTED, PRICES, MODEL).terms
    assert compaction.requests.class_a == predict_compaction(FRAGMENTED, PRICES, MODEL).requests.class_a
    assert compaction.payback_reads is None
    assert predict_orphans(OrphanShape(2500, 7, 30), [], MODEL).requests.class_a == 3
    assert predict_dangling(DanglingShape(4, 2), [], MODEL).requests.class_b == 5


def test_the_list_page_size_is_the_counting_stores() -> None:
    assert CostModel().list_page_size == LIST_PAGE_SIZE


def test_payback_reads() -> None:
    saved = 110 - 4
    cost = 11 * 4.5e-6 + 114 * 0.36e-6
    expected = cost / (saved * 0.36e-6)
    assert payback_reads(FRAGMENTED, R2, MODEL) == pytest.approx(expected)
    assert predict_compaction(FRAGMENTED, PRICES, MODEL).payback_reads == pytest.approx(expected)


def test_payback_is_none_when_nothing_is_saved() -> None:
    same = CompactionShape(4, 4 * MIB, 0, 0, 4, 4 * MIB, 1, 1)
    assert payback_reads(same, R2, MODEL) is None


def test_predict_expire() -> None:
    estimate = predict_expire(ExpireShape(manifest_lists_read=5, manifests_read=12, files_deleted=40), PRICES, MODEL)
    assert (estimate.requests.class_a, estimate.requests.class_b, estimate.requests.free_ops) == (0, 57, 40)
    assert estimate.terms == {"manifest_list_gets": 5, "manifest_gets": 12, "proof_heads": 40, "deletes": 40}
    assert estimate.requests.bytes_read == 17 * 8192


def test_predict_orphans_counts_list_pages_as_class_a() -> None:
    estimate = predict_orphans(OrphanShape(2500, 7, 30), PRICES, MODEL)
    assert estimate.terms == {
        "list_pages": 3,
        "manifest_list_gets": 1,
        "manifest_gets": 7,
        "proof_heads": 30,
        "deletes": 30,
    }
    assert (estimate.requests.class_a, estimate.requests.class_b, estimate.requests.free_ops) == (3, 38, 30)
    assert estimate.dollars["r2"] == pytest.approx(3 * 4.5e-6 + 38 * 0.36e-6)
    assert predict_orphans(OrphanShape(0, 0, 0, manifest_lists_read=0), PRICES, MODEL).requests.class_a == 1


def test_predict_dangling() -> None:
    estimate = predict_dangling(DanglingShape(manifests_read=4, manifests_written=2), PRICES, MODEL)
    assert (estimate.requests.class_a, estimate.requests.class_b, estimate.requests.free_ops) == (3, 5, 0)
    reading = predict_dangling(DanglingShape(manifests_read=4, manifests_written=2, delete_files_read=6), PRICES, MODEL)
    assert (reading.requests.class_a, reading.requests.class_b, reading.terms["delete_file_gets"]) == (3, 11, 6)
    nothing = predict_dangling(DanglingShape(manifests_read=4, manifests_written=0), PRICES, MODEL)
    assert (nothing.requests.class_a, nothing.requests.bytes_written) == (0, 0)


def test_minimum_requests() -> None:
    assert minimum_requests(FRAGMENTED, R2, MODEL) == Requests(class_a=3, class_b=112)
    assert minimum_requests(CompactionShape(0, 0, 0, 0, 0, 0, 1, 0), R2, MODEL) == Requests()
    assert minimum_requests(ExpireShape(2, 3, 9), R2, MODEL) == Requests(class_b=5, free_ops=9)
    assert minimum_requests(OrphanShape(1500, 3, 9), R2, MODEL) == Requests(class_a=2, class_b=4, free_ops=9)
    assert minimum_requests(DanglingShape(3, 1), R2, MODEL) == Requests(class_a=2, class_b=4)
    assert minimum_requests(DanglingShape(3, 0), R2, MODEL) == Requests(class_b=4)


def test_prediction_error_is_signed_percent() -> None:
    predicted = Requests(class_a=11, class_b=90, free_ops=0, bytes_read=0, bytes_written=5)
    measured = Requests(class_a=10, class_b=100, free_ops=0, bytes_read=0, bytes_written=0)
    assert prediction_error(predicted, measured) == {
        "class_a": pytest.approx(10.0),
        "class_b": pytest.approx(-10.0),
        "free_ops": 0.0,
        "bytes_read": 0.0,
        "bytes_written": None,
    }
    assert prediction_error(measured, measured)["class_a"] == 0.0


shapes = st.builds(
    CompactionShape,
    input_files=st.integers(0, 5000),
    input_bytes=st.integers(0, 1 << 36),
    delete_files=st.integers(0, 500),
    delete_bytes=st.integers(0, 1 << 30),
    output_files=st.integers(0, 500),
    output_bytes=st.integers(0, 1 << 36),
    manifests_read=st.integers(1, 50),
    manifests_written=st.integers(1, 5),
)


@given(shapes)
def test_prediction_is_never_below_the_minimum(shape: CompactionShape) -> None:
    estimate = predict_compaction(shape, PRICES, MODEL)
    minimum = minimum_requests(shape, R2, MODEL)
    assert estimate.requests.class_a >= minimum.class_a
    assert estimate.requests.class_b >= minimum.class_b
    assert sum(estimate.terms.values()) == estimate.requests.class_a + estimate.requests.class_b
    assert estimate.payback_reads is None or estimate.payback_reads > 0
