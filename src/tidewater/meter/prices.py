"""Price tables: which billing class each store operation falls in, and what it costs.

The numbers live in ``price_tables.toml`` next to this module. Each table records its
source URL and the date it was checked against that page.
"""

from __future__ import annotations

import math
import tomllib
from collections.abc import Mapping
from dataclasses import dataclass, field
from importlib import resources
from typing import Any, Literal, cast

from tidewater.core.errors import UsageError
from tidewater.core.protocols import StoreOp

BillingClass = Literal["a", "b", "free"]

DEFAULT_CLASSES: Mapping[str, BillingClass] = {
    "put": "a",
    "copy": "a",
    "multipart": "a",
    "list": "a",
    "get": "b",
    "head": "b",
    "delete": "free",
}
"""The object-store convention: requests that change or list are Class A, reads are Class B,
deletes are free. Used to count requests by class when no price table is given."""

SUPPORTED_FORMAT_VERSION = 1
_BILLING_CLASSES: frozenset[str] = frozenset({"a", "b", "free"})
_MILLION = 1_000_000


@dataclass(frozen=True, slots=True)
class PriceTable:
    """One provider's request and storage prices.

    ``classes`` maps every ``StoreOp`` value to ``"a"``, ``"b"`` or ``"free"``.
    Prices are US dollars per million requests and per GB-month of storage.
    """

    id: str
    label: str
    source_url: str
    verified_on: str
    verify_before_use: bool
    class_a_per_million: float
    class_b_per_million: float
    storage_per_gb_month: float
    free_class_a: int
    free_class_b: int
    free_storage_gb_month: float
    classes: Mapping[str, BillingClass] = field(default_factory=dict)

    def classify(self, op: StoreOp) -> BillingClass:
        """Billing class of one store operation under this table."""
        return self.classes[op.value]

    def dollars(
        self,
        class_a: float,
        class_b: float,
        *,
        storage_gb_month: float = 0.0,
        apply_free_tier: bool = False,
        round_up_billing_units: bool = False,
    ) -> float:
        """Cost in US dollars of the given request counts and storage.

        With ``apply_free_tier`` the monthly free allowances are subtracted first, so the
        inputs must then be monthly totals. With ``round_up_billing_units`` each quantity is
        rounded up to the next whole billing unit (one million requests, one GB-month), which
        is how the provider invoices; the default prices fractions so small runs compare.
        """
        if apply_free_tier:
            class_a = max(0.0, class_a - self.free_class_a)
            class_b = max(0.0, class_b - self.free_class_b)
            storage_gb_month = max(0.0, storage_gb_month - self.free_storage_gb_month)
        units_a = class_a / _MILLION
        units_b = class_b / _MILLION
        if round_up_billing_units:
            units_a, units_b, storage_gb_month = (
                float(math.ceil(units_a)),
                float(math.ceil(units_b)),
                float(math.ceil(storage_gb_month)),
            )
        return (
            units_a * self.class_a_per_million
            + units_b * self.class_b_per_million
            + storage_gb_month * self.storage_per_gb_month
        )

    def to_report(self) -> dict[str, Any]:
        """The table in the shape of the report schema's ``PriceTable`` definition."""
        return {
            "id": self.id,
            "label": self.label,
            "source_url": self.source_url,
            "verified_on": self.verified_on,
            "verify_before_use": self.verify_before_use,
            "class_a_per_million": self.class_a_per_million,
            "class_b_per_million": self.class_b_per_million,
            "storage_per_gb_month": self.storage_per_gb_month,
            "free_class_a": self.free_class_a,
            "free_class_b": self.free_class_b,
            "free_storage_gb_month": self.free_storage_gb_month,
        }


def _parse_classes(table_id: str, raw: Mapping[str, Any]) -> dict[str, BillingClass]:
    classes: dict[str, BillingClass] = {}
    for op in StoreOp:
        value = raw.get(op.value)
        if value not in _BILLING_CLASSES:
            raise UsageError(f"price table {table_id!r}: operation {op.value!r} has no valid billing class")
        classes[op.value] = cast("BillingClass", value)
    unknown = sorted(set(raw) - {op.value for op in StoreOp})
    if unknown:
        raise UsageError(f"price table {table_id!r}: unknown operations {unknown}")
    return classes


def _parse_table(table_id: str, raw: Mapping[str, Any]) -> PriceTable:
    try:
        return PriceTable(
            id=table_id,
            label=str(raw["label"]),
            source_url=str(raw["source_url"]),
            verified_on=str(raw["verified_on"]),
            verify_before_use=bool(raw["verify_before_use"]),
            class_a_per_million=float(raw["class_a_per_million"]),
            class_b_per_million=float(raw["class_b_per_million"]),
            storage_per_gb_month=float(raw["storage_per_gb_month"]),
            free_class_a=int(raw["free_class_a"]),
            free_class_b=int(raw["free_class_b"]),
            free_storage_gb_month=float(raw["free_storage_gb_month"]),
            classes=_parse_classes(table_id, raw.get("classes", {})),
        )
    except KeyError as exc:
        raise UsageError(f"price table {table_id!r}: missing key {exc.args[0]!r}") from None


def parse_price_tables(text: str) -> dict[str, PriceTable]:
    """Parse the TOML text of a price table file into tables keyed by id."""
    try:
        raw = tomllib.loads(text)
    except tomllib.TOMLDecodeError as exc:
        raise UsageError(f"price tables are not valid TOML: {exc}") from None
    if raw.get("format_version") != SUPPORTED_FORMAT_VERSION:
        raise UsageError(f"unsupported price table format version: {raw.get('format_version')!r}")
    return {table_id: _parse_table(table_id, body) for table_id, body in raw.get("tables", {}).items()}


def load_price_tables() -> dict[str, PriceTable]:
    """Load the packaged ``price_tables.toml``."""
    text = resources.files("tidewater.meter").joinpath("price_tables.toml").read_text(encoding="utf-8")
    return parse_price_tables(text)


def load_price_table(table_id: str) -> PriceTable:
    """Load one packaged table by id, for example ``"r2"``."""
    tables = load_price_tables()
    if table_id not in tables:
        raise UsageError(f"unknown price table {table_id!r}; known: {sorted(tables)}")
    return tables[table_id]
