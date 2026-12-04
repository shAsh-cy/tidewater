"""The one place where rows are put into a comparable form and compared.

Every reader result and every model state goes through ``canonicalize``: columns in schema
order, one Arrow type per column, rows sorted by key. Two canonical tables hold the same
rows exactly when ``Table.equals`` says so; the slower row-by-row diff runs only after that
fast check has failed.
"""

from __future__ import annotations

from collections import Counter
from dataclasses import dataclass
from typing import Any

import pyarrow as pa
import pyarrow.compute as pc

KEY = "k"
REV = "rev"
CANONICAL_SCHEMA = pa.schema(
    [
        pa.field(KEY, pa.int64()),
        pa.field("ts", pa.timestamp("us")),
        pa.field("name", pa.string()),
        pa.field("amount", pa.decimal128(12, 2)),
        pa.field("meta", pa.struct([pa.field("source", pa.string()), pa.field("rank", pa.int32())])),
        pa.field(REV, pa.int32()),
    ]
)
COLUMNS: tuple[str, ...] = tuple(CANONICAL_SCHEMA.names)
_REV_BITS = 20
MAX_REPORTED_ROWS = 20


def empty_table() -> pa.Table:
    return CANONICAL_SCHEMA.empty_table()


def canonicalize(table: pa.Table) -> pa.Table:
    """Schema-ordered, type-normalized and sorted by key (then revision)."""
    ordered = table.select(list(COLUMNS)).cast(CANONICAL_SCHEMA).combine_chunks()
    if ordered.num_rows < 2:
        return ordered
    return ordered.take(pc.sort_indices(ordered, sort_keys=[(KEY, "ascending"), (REV, "ascending")]))


def version_ids(table: pa.Table) -> pa.Array:
    """One int64 per row that identifies the row version: key and revision together."""
    keys = _flat(table.column(KEY)).cast(pa.int64())
    revs = _flat(table.column(REV)).cast(pa.int64())
    return pc.add(pc.shift_left(keys, _REV_BITS), revs)


def version_id(key: int, rev: int) -> int:
    return (key << _REV_BITS) + rev


def split_version_id(version: int) -> tuple[int, int]:
    return version >> _REV_BITS, version & ((1 << _REV_BITS) - 1)


def _flat(column: pa.ChunkedArray | pa.Array) -> pa.Array:
    return column.combine_chunks() if isinstance(column, pa.ChunkedArray) else column


@dataclass(frozen=True, slots=True)
class RowDiff:
    """How an actual table differs from the expected one. Keys are sorted and unique.

    ``missing``: key expected and not read. ``unexpected``: key read and not expected.
    ``changed``: key on both sides with different content, or a different number of copies.
    ``extra_versions`` holds the version ids of every row read that was not expected, which
    is what the resurrection check looks at.
    """

    missing: tuple[int, ...] = ()
    unexpected: tuple[int, ...] = ()
    changed: tuple[int, ...] = ()
    extra_versions: tuple[int, ...] = ()

    @property
    def empty(self) -> bool:
        return not (self.missing or self.unexpected or self.changed)

    def describe(self) -> str:
        return f"{len(self.missing)} missing, {len(self.unexpected)} unexpected, {len(self.changed)} changed"


def diff_rows(expected: pa.Table, actual: pa.Table) -> RowDiff:
    """Compare two canonical tables as multisets of rows."""
    if expected.equals(actual):
        return RowDiff()
    return _slow_diff(expected, actual)


def _row_counter(table: pa.Table) -> Counter[tuple[Any, ...]]:
    columns = [table.column(name).to_pylist() for name in COLUMNS]
    return Counter((key, repr(rest)) for key, *rest in zip(*columns, strict=True))


def _slow_diff(expected: pa.Table, actual: pa.Table) -> RowDiff:
    """Only reached on a mismatch, so a Python pass over the rows is acceptable here."""
    want = _row_counter(expected)
    got = _row_counter(actual)
    want_keys = {key for key, _rest in want}
    got_keys = {key for key, _rest in got}
    differing = {key for (key, _rest) in (want - got) + (got - want)}
    extra_rows = got - want
    extra = _extra_versions(actual, {key for key, _rest in extra_rows}, expected)
    return RowDiff(
        missing=tuple(sorted(want_keys - got_keys)),
        unexpected=tuple(sorted(got_keys - want_keys)),
        changed=tuple(sorted(differing & want_keys & got_keys)),
        extra_versions=extra,
    )


def _extra_versions(actual: pa.Table, keys: set[int], expected: pa.Table) -> tuple[int, ...]:
    """Version ids read for ``keys`` that the expected table does not hold."""
    if not keys:
        return ()
    versions = version_ids(actual)
    of_keys = pc.is_in(_flat(actual.column(KEY)), value_set=pa.array(sorted(keys), pa.int64()))
    not_expected = pc.invert(pc.is_in(versions, value_set=version_ids(expected)))
    return tuple(sorted(set(versions.filter(pc.and_(of_keys, not_expected)).to_pylist())))


def rows_as_json(table: pa.Table, limit: int | None = None) -> list[dict[str, str]]:
    """Rows as plain strings, for repro directories and reports."""
    rows = table.slice(0, limit).to_pylist() if limit is not None else table.to_pylist()
    return [{name: str(value) for name, value in row.items()} for row in rows]
