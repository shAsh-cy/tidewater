# 0120: No function takes more than five parameters

Status: accepted

## Context

docs/reviews/final-solid.md M4: the gate allowed eight parameters and three functions
carried a `noqa` above that. ADR 0096 brought the harness under five. With `max-args = 5`
seven functions were left in `src`, `bench` and `tools` (`uv run ruff check --select PLR0913
--config 'lint.pylint.max-args=5' --ignore-noqa src bench tools`): the data file writer (11)
and the equality delete writer (7), three in `iceberg/compat.py` (6, 6, 7), and in the
benchmarks `bench_result` (7) and `operation_entry` (9).

## Decision

`max-args = 5` in `pyproject.toml` for `src`, `bench` and `tools`, with no `noqa: PLR0913`.
Tests keep their per-file ignore. Each of the seven was brought under the limit by naming
the group its surplus parameters formed:

- `write_data_file(store, path, schema, batches, target, **options)`. The partition is the
  `PartitionTarget` the two delete writers already took, so the three writers now agree. The
  four optional settings are the typed dictionary `DataFileOptions` (ADR 0096), so calls
  with `data_sequence_number=...` read as before.
- `write_equality_delete_file(store, path, schema, delete, target)`. The field ids and the
  table that holds their values are one `EqualityDelete`; one is meaningless without the
  other. The `compression` parameter is removed: no caller passed it.
- `compat.sql_catalog(name, uri, warehouse, store, stamps, **properties)`. The clock and the
  id source are one `Stamps`, which is also what the catalog subclass now holds.
- `compat.pyiceberg_fast_append(table, identity, content, properties, branch)`. The snapshot
  id and the commit UUID are one `AppendIdentity`. `rows` and `data_files` were two
  parameters of which every caller passed exactly one; `content` is either.
- `_InjectedSqlCatalog.create_table(identifier, schema, *layout, **named)` overrides a
  PyIceberg method with six parameters. It reads only the first two and hands the rest on as
  they came, to the same two PyIceberg methods as before.
- `bench.suite.bench_result(result_id, label, unit, values, **judgement)` with the typed
  dictionary `Judgement` (floor, target ratio, stages).
- `bench.costdoc.OperationEntry` is a frozen dataclass with a `to_dict`, in place of a
  function with one parameter per published field.

The published documents are unchanged: the tests of `tests/bench` compare the entries and
`tests/harness/test_date_shift.py` compares the model-tier evidence byte for byte.

## Rejected alternatives

- A `FileTarget(path, spec_id, partition, partition_path)` that also carries the path, as
  the review proposed. `PartitionTarget` without the path already existed, the rolling
  writer uses one target for many paths, and the injected bug B10 patches the function that
  builds it. The path stays its own parameter.
- A `noqa` on the PyIceberg override, on the grounds that the signature is not ours. The
  override never needed the names of the four parameters it passes through.
- Keeping `max-args = 8` for `bench` and `tools`. The two functions there were as easy to
  bring under five as the others.

## Consequences

- A typed dictionary gives no defaults; they are written where the option is read.
- `create_table` on the injected catalog is checked by mypy only for its first two
  parameters. A call with a wrong keyword fails inside PyIceberg, at the first call, not at
  type-check time. The catalog is built in three places, all covered by tests.
- A new function that needs a sixth parameter has to name a group. The limit is not applied
  to `tests/`.
