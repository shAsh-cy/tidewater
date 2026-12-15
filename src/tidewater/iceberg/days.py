"""A table partitioned by the day of its timestamp column.

The workloads of the harness, the tables of the benchmarks and the tables of the tests all
have this layout: the timestamp is field 2, and the partition field ``ts_day`` is its day.
"""

from __future__ import annotations

import datetime as dt

from pyiceberg.partitioning import PartitionField, PartitionSpec
from pyiceberg.transforms import DayTransform

from tidewater.iceberg.datafile import PartitionTarget

DAY_FIELD_NAME = "ts_day"
TIMESTAMP_FIELD_ID = 2
DAY_SPEC = PartitionSpec(
    PartitionField(source_id=TIMESTAMP_FIELD_ID, field_id=1000, transform=DayTransform(), name=DAY_FIELD_NAME)
)
_EPOCH = dt.date(1970, 1, 1)


def day_ordinal(day: dt.date) -> int:
    """The partition value of ``day``: days since 1970-01-01."""
    return (day - _EPOCH).days


def day_target(day: dt.date) -> PartitionTarget:
    """Where a file of ``day`` belongs in a table with ``DAY_SPEC`` as its spec 0."""
    return PartitionTarget(
        spec_id=0, partition=(day_ordinal(day),), partition_path=f"{DAY_FIELD_NAME}={day.isoformat()}"
    )
