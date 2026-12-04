from __future__ import annotations

import pytest

from tidewater.core.errors import UsageError
from tidewater.core.protocols import StoreOp
from tidewater.meter.prices import load_price_table, load_price_tables, parse_price_tables
from tidewater.report.validate import load_schema

VALID = """
format_version = 1
[tables.x]
label = "X"
source_url = "https://example.invalid/"
verified_on = "never"
verify_before_use = true
class_a_per_million = 10.0
class_b_per_million = 1.0
storage_per_gb_month = 0.5
free_class_a = 100
free_class_b = 1000
free_storage_gb_month = 2
[tables.x.classes]
put = "a"
copy = "a"
multipart = "a"
list = "a"
get = "b"
head = "b"
delete = "free"
"""


def test_packaged_r2_table_matches_published_numbers() -> None:
    r2 = load_price_table("r2")
    assert (r2.class_a_per_million, r2.class_b_per_million, r2.storage_per_gb_month) == (4.50, 0.36, 0.015)
    assert (r2.free_class_a, r2.free_class_b, r2.free_storage_gb_month) == (1_000_000, 10_000_000, 10)
    assert r2.verify_before_use is False
    assert r2.source_url == "https://developers.cloudflare.com/r2/pricing/"


def test_r2_classes() -> None:
    r2 = load_price_table("r2")
    assert [r2.classify(op) for op in (StoreOp.PUT, StoreOp.COPY, StoreOp.MULTIPART, StoreOp.LIST)] == ["a"] * 4
    assert [r2.classify(op) for op in (StoreOp.GET, StoreOp.HEAD)] == ["b", "b"]
    assert r2.classify(StoreOp.DELETE) == "free"


def test_s3_table_stays_marked_unverified() -> None:
    assert load_price_tables()["s3"].verify_before_use is True


def test_dollars_without_free_tier() -> None:
    r2 = load_price_table("r2")
    assert r2.dollars(1_000_000, 1_000_000) == pytest.approx(4.86)
    assert r2.dollars(0, 0, storage_gb_month=100.0) == pytest.approx(1.5)


def test_dollars_with_free_tier() -> None:
    r2 = load_price_table("r2")
    assert r2.dollars(1_000_000, 10_000_000, storage_gb_month=10.0, apply_free_tier=True) == 0.0
    assert r2.dollars(3_000_000, 10_000_000, storage_gb_month=12.0, apply_free_tier=True) == pytest.approx(9.03)
    assert r2.dollars(5, 5, apply_free_tier=True) == 0.0


def test_dollars_rounding_up_to_billing_units() -> None:
    r2 = load_price_table("r2")
    assert r2.dollars(1_000_001, 1, storage_gb_month=1.1, round_up_billing_units=True) == pytest.approx(
        2 * 4.50 + 0.36 + 2 * 0.015
    )


def test_to_report_matches_schema_definition() -> None:
    schema = load_schema()["definitions"]["PriceTable"]
    report = load_price_table("r2").to_report()
    assert set(report) == set(schema["properties"])
    assert set(schema["required"]) <= set(report)


def test_unknown_table_id() -> None:
    with pytest.raises(UsageError, match="unknown price table"):
        load_price_table("nope")


def test_parse_valid_table() -> None:
    table = parse_price_tables(VALID)["x"]
    assert table.dollars(200, 2000, storage_gb_month=4, apply_free_tier=True) == pytest.approx(
        100 * 10 / 1e6 + 1000 * 1 / 1e6 + 2 * 0.5
    )


@pytest.mark.parametrize(
    ("old", "new", "message"),
    [
        ("format_version = 1", "format_version = 9", "format version"),
        ('label = "X"\n', "", "missing key 'label'"),
        ('delete = "free"', 'delete = "c"', "no valid billing class"),
        ('delete = "free"', 'delete = "free"\nrename = "a"', "unknown operations"),
        ("format_version = 1", "format_version = = 1", "not valid TOML"),
    ],
)
def test_parse_rejects_bad_tables(old: str, new: str, message: str) -> None:
    with pytest.raises(UsageError, match=message):
        parse_price_tables(VALID.replace(old, new))
