"""Workload profiles, the table they write to, and the rows they write.

A row is a pure function of its key, its revision and its day, so the same seed always gives
the same bytes. Rows are built with Arrow compute, never row by row.
"""

from __future__ import annotations

import decimal
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from types import MappingProxyType

import pyarrow as pa
import pyarrow.compute as pc
from pyiceberg.partitioning import PartitionField, PartitionSpec
from pyiceberg.schema import Schema
from pyiceberg.transforms import DayTransform
from pyiceberg.types import DecimalType, IntegerType, LongType, NestedField, StringType, StructType, TimestampType

from tidewater.core.errors import UsageError
from tidewater.harness.canonical import CANONICAL_SCHEMA

SECONDS_PER_DAY = 86_400
MS_PER_DAY = SECONDS_PER_DAY * 1000
MS_PER_HOUR = 3_600_000
MS_PER_MINUTE = 60_000
BASE_DAY = 20_423
"""Day ordinal (days since 1970-01-01) of 2025-12-01, the first partition a workload writes."""
PARTITION_FIELD_NAME = "ts_day"
TABLE_PROPERTIES: Mapping[str, str] = MappingProxyType({"format-version": "2"})

OP_APPEND = "append"
OP_DELETE = "delete"
OP_UPSERT = "upsert"
OP_STAGE = "stage"
OP_COMMIT_STAGED = "commit-staged"
OP_START = "start"
OP_STEP = "step"
OP_ADVANCE = "advance"
OP_TAG = "tag"
OP_BRANCH = "branch"
OP_ARM = "arm"
OP_READ = "read"


def table_schema() -> Schema:
    """Key, timestamp (partition source), string, decimal, nested struct and revision."""
    return Schema(
        NestedField(1, "k", LongType(), required=True),
        NestedField(2, "ts", TimestampType(), required=True),
        NestedField(3, "name", StringType(), required=False),
        NestedField(4, "amount", DecimalType(12, 2), required=False),
        NestedField(
            5,
            "meta",
            StructType(
                NestedField(6, "source", StringType(), required=False),
                NestedField(7, "rank", IntegerType(), required=False),
            ),
            required=False,
        ),
        NestedField(8, "rev", IntegerType(), required=True),
    )


def partition_spec() -> PartitionSpec:
    return PartitionSpec(
        PartitionField(source_id=2, field_id=1000, transform=DayTransform(), name=PARTITION_FIELD_NAME)
    )


def _mod(values: pa.Array, modulus: int) -> pa.Array:
    """Remainder for non-negative int64 values (Arrow has no modulo kernel)."""
    return pc.subtract(values, pc.multiply(pc.divide(values, modulus), modulus))


def _text(prefix: str, values: pa.Array) -> pa.Array:
    return pc.binary_join_element_wise(pa.scalar(prefix), values.cast(pa.string()), "")


def build_rows(keys: Sequence[int], revs: Sequence[int], days: Sequence[int]) -> pa.Table:
    """Rows in the canonical schema for parallel lists of key, revision and day ordinal."""
    if not len(keys) == len(revs) == len(days):
        raise UsageError("keys, revisions and days must have the same length")
    k = pa.array(keys, pa.int64())
    rev = pa.array(revs, pa.int64())
    day = pa.array(days, pa.int64())
    seconds = pc.add(pc.multiply(day, SECONDS_PER_DAY), _mod(pc.multiply(k, 7919), SECONDS_PER_DAY))
    name = pc.binary_join_element_wise(_text("row-", k), _text("r", rev), "-")
    name = pc.if_else(pc.equal(_mod(k, 11), 0), pa.scalar(None, pa.string()), name)
    cents = _mod(pc.add(pc.multiply(k, 37), pc.multiply(rev, 101)), 1_000_000)
    amount = pc.multiply(cents.cast(pa.decimal128(19, 0)), pa.scalar(decimal.Decimal("0.01")))
    meta = pa.StructArray.from_arrays(
        [_text("src-", _mod(k, 5)), _mod(pc.add(k, rev), 97).cast(pa.int32())], names=["source", "rank"]
    )
    return pa.table(
        {
            "k": k,
            "ts": pc.multiply(seconds, 1_000_000).cast(pa.timestamp("us")),
            "name": name,
            "amount": amount.cast(pa.decimal128(12, 2)),
            "meta": meta,
            "rev": rev.cast(pa.int32()),
        },
        schema=CANONICAL_SCHEMA,
    )


def day_ordinals(rows: pa.Table) -> pa.Array:
    """The day ordinal of every row's timestamp, which is its partition value."""
    return rows.column("ts").combine_chunks().cast(pa.date32()).cast(pa.int32())


@dataclass(frozen=True, slots=True)
class Profile:
    """Shape of one workload. Ranges are inclusive. Weights drive the seeded scheduler."""

    name: str
    weights: Mapping[str, int]
    files_per_commit: tuple[int, int]
    partitions_per_commit: tuple[int, int]
    rows_per_file: tuple[int, int]
    keys_per_change: tuple[int, int]
    equality_delete_percent: int
    large_batch_percent: int = 0
    large_batch_rows: int = 0
    day_span: int = 8


_MAINTENANCE_WEIGHTS: Mapping[str, int] = MappingProxyType(
    {OP_START: 10, OP_STEP: 30, OP_ADVANCE: 6, OP_TAG: 1, OP_BRANCH: 1, OP_ARM: 4, OP_STAGE: 2, OP_COMMIT_STAGED: 3}
)


def _profile(name: str, writer_weights: Mapping[str, int], **shape: int | tuple[int, int]) -> Profile:
    weights = MappingProxyType({**_MAINTENANCE_WEIGHTS, **writer_weights})
    return Profile(name=name, weights=weights, **shape)  # type: ignore[arg-type]  # shape keys are the Profile fields


PROFILES: Mapping[str, Profile] = MappingProxyType(
    {
        "microbatch": _profile(
            "microbatch",
            {OP_APPEND: 40, OP_DELETE: 2, OP_UPSERT: 0},
            files_per_commit=(1, 50),
            partitions_per_commit=(1, 8),
            rows_per_file=(1, 3),
            keys_per_change=(1, 4),
            equality_delete_percent=0,
        ),
        "cdc": _profile(
            "cdc",
            {OP_APPEND: 12, OP_DELETE: 14, OP_UPSERT: 16},
            files_per_commit=(1, 3),
            partitions_per_commit=(1, 3),
            rows_per_file=(2, 8),
            keys_per_change=(1, 6),
            equality_delete_percent=35,
        ),
        "mixed": _profile(
            "mixed",
            {OP_APPEND: 22, OP_DELETE: 9, OP_UPSERT: 9},
            files_per_commit=(1, 12),
            partitions_per_commit=(1, 4),
            rows_per_file=(1, 6),
            keys_per_change=(1, 6),
            equality_delete_percent=25,
            large_batch_percent=5,
            large_batch_rows=400,
        ),
    }
)


def profile_named(name: str) -> Profile:
    try:
        return PROFILES[name]
    except KeyError:
        raise UsageError(f"unknown workload profile {name!r}; known: {', '.join(sorted(PROFILES))}") from None
