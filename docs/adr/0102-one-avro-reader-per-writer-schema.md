# 0102: One Avro reader per writer schema

Status: accepted

## Context

The latency audit (M5) profiled planning on the plan benchmark's table (2000 data files, 8
delete files, 88 manifests). Of 1.58 s, 0.41 s was `AvroFile.__enter__` for 101 files that
share two schemas: PyIceberg converts the writer schema of every file header to an Iceberg
schema and resolves a reader tree against the entry schema, for every manifest it opens.
Another 0.45 s was per-file Python work in Tidewater itself: a generator over every
character of every path for the control-character check, and the partition path rendered
again for every file of the same partition.

The same `AvroFile.__enter__` was the largest single item in the harness profile.

## Decision

- `compat.parse_manifest` takes an optional `readers` mapping from the writer schema text
  of the Avro header to the converted schema and the resolved reader. `_ManifestAvroFile`,
  a subclass of PyIceberg's `AvroFile`, looks the header's schema text up there and
  resolves a reader only on a miss.
- A `MetadataReader` owns one such mapping, so every manifest it reads shares the
  readers. The mapping lives and dies with the reader of one operation. Nothing is kept
  at module level.
- The subclass overrides `__enter__` and calls `new_decoder`, `resolve_reader` and
  `AvroFile._read_header`. These are internals of the pinned PyIceberg version, so the
  probe `shared-manifest-entry-reader` (`tidewater doctor`) decodes three manifests with
  one mapping and compares every entry with the result of a fresh reader.
- `MetadataReader` renders the partition path once per (spec id, partition tuple) and
  resolves `specs()` and `schema()` once.
- `paths.unsafe_spelling` finds control characters with one compiled pattern.

Measured with the plan suite (`python -m bench plan --runs 5`, evidence written to a
scratch directory) on the base commit and on this change, one after the other, at a load
average of 29:

| | Base: median (min, max) s | Changed: median (min, max) s |
|---|---|---|
| Floor: fetch and decode every manifest | 0.565 (0.334, 1.539) | 0.128 (0.119, 0.168) |
| Plan a compaction (`plan.time`) | 1.133 (0.991, 3.858) | 0.307 (0.252, 1.088) |
| Ratio to floor as published | 2.00 | 2.39 |

The request counts are the same before and after: 1 manifest list and 88 manifests.

## Rejected alternatives

- A module-level cache (`functools.cache` on the schema text). It would also serve the
  readers of other operations and of the harness, where the gain is largest. The
  standard forbids module-level mutable state, and a cache that outlives its operation
  holds PyIceberg objects for the life of the process. The per-reader mapping gets the
  whole gain inside one plan, one validation and one reachability walk.
- Patch `AvroFileHeader.get_schema` and `resolve_reader` in place. It changes PyIceberg
  for every caller in the process, including PyIceberg's own table scans in the tests.
- Leave the benchmark floor on a reader without the mapping, so that the published ratio
  falls. The floor is "fetch and decode every manifest" done as well as Tidewater can do
  it; a floor that is slower than the code it bounds says nothing.

## Consequences

- Planning takes 0.31 s where it took 1.13 s on this table, and validation and every
  reachability walk decode their manifests with the same reader.
- The published `plan.time` ratio does not fall. It was 2.00 and is 2.39, against a target
  of 1.5, because the floor decodes with the same reader and gained more than the plan
  did: the floor is nothing but the decode. What remains between the floor and the plan,
  0.18 s for 2008 files, is the conversion of each entry to a `FileRef` (under the
  profiler 0.47 s of 0.96 s, of which the metrics 0.18 s and the path guard 0.12 s),
  which the floor does not do. ADR 0105 makes that conversion cheaper.
- A PyIceberg upgrade that changes `AvroFile.__enter__` must be checked against the
  probe before the pin moves.
