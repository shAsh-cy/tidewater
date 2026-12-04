# 0002: core may import PyIceberg and pyarrow data types for signatures

Status: accepted

## Context

`core` must hold pure types and protocols with no I/O. The `Catalog` facade has to describe a
commit: requirements and metadata updates. PyIceberg already models these as public pydantic
classes (`TableMetadata`, `TableRequirement`, `TableUpdate`). Writers and readers exchange rows,
for which `pyarrow.Table` is the natural type.

## Decision

`core/protocols.py` imports `TableMetadata`, `TableRequirement`, `TableUpdate` and `pyarrow.Table`
as types for signatures. `core` calls nothing on them that performs I/O.

## Rejected alternatives

- Tidewater's own metadata and update models: a second copy of the Iceberg metadata model to
  keep in step with the spec, for no behavior.
- `object` typed parameters: loses `mypy --strict` checking across the most error-prone seam.

## Consequences

`core` cannot be installed without PyIceberg and pyarrow. Both are required everywhere else.
