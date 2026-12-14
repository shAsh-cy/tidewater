# 0105: An entry becomes a FileRef without decoding its metrics

Status: accepted

## Context

After ADR 0102 the plan suite published a ratio of 2.39 between planning a compaction and
its floor (fetch and decode every manifest), against a target of 1.5. The floor had gained
more than the plan. What was left between them was the conversion of each manifest entry
to a `FileRef`, which the floor does not do. Under the profiler, on the table of the plan
suite (2000 data files, 8 delete files, 88 manifests), that conversion was 1.06 s of
2.14 s, and inside it:

- `compat._metrics_of`, 0.43 s. PyIceberg hands the six metric maps of a data file out as
  mappings that build their dictionary on first use. `dict(data_file.column_sizes or {})`
  built each one twice over: the truth test decodes the map and `dict` copies it. A plan
  reads the metrics of no file. Validation reads the bounds of the delete files a
  concurrent writer added, and a rewritten manifest writes them out.
- `PathGuard.check`, 0.28 s. Every path was parsed, split into segments and compared with
  the table location, although the files of a table sit in a handful of directories.
- A closure and a call through `_parsed` for every entry, and a scan of the PyIceberg
  record layout for the position of three optional fields, three times per entry.

## Decision

- `_metrics_of` passes the maps of the entry on as they are. An absent map is found with
  `is None`, which does not decode it. A map compares equal to the `dict` with the same
  items, answers `get`, and is copied by `dict(...)` where an entry is written.
- `PathGuard.check_file(path, checked_directories)` is `check` for the many files of one
  table. Everything `check` looks at is a property of the directory part of a location,
  except its last segment. Once a file of a directory has passed, another file of that
  directory passes when its name is plain: not empty, not `.` or `..`, without a control
  character, a percent sign or a slash. Every other path gets the full check, and a
  directory is remembered only after a plain file in it passed the full check. The memory
  is a set owned by one `MetadataReader`, so it lives and dies with one operation.
- `MetadataReader.file_ref` converts without a closure, and the positions of the optional
  fields are found once at import.

`tests/iceberg/test_paths.py` pins that `check_file` gives the verdict of `check` for every
pair of a tricky directory and a tricky name, with an empty memory and with a memory that
a sibling file filled, and a property test compares the two over runs of files.

Measured as CPU time over 30 interleaved rounds of floor and plan in one process, on the
tree before this change and on this change, one after the other, at a load average
between 31 and 43:

| | Before: minimum, median ms | Changed: minimum, median ms |
|---|---|---|
| Floor: fetch and decode every manifest | 108, 141 | 125, 147 |
| Plan a compaction | 225, 293 | 176, 210 |
| Ratio of the medians | 2.08 | 1.43 |

The plan suite (`python -m bench plan --runs 5`, evidence written to a scratch directory)
measures wall time, and on this shared machine its ratio moved with the load of other
work. Three runs in a row at a load average between 33 and 41 gave:

| Run | Floor: median (min, max) s | Plan: median (min, max) s | Ratio |
|---|---|---|---|
| 1 | 0.279 (0.210, 0.531) | 0.665 (0.316, 0.732) | 2.38 |
| 2 | 0.124 (0.121, 0.137) | 0.186 (0.155, 0.354) | 1.49 |
| 3 | 0.182 (0.115, 0.430) | 0.466 (0.211, 0.618) | 2.56 |

Run 2 is the only one whose floor was steady (minimum and maximum within 13 percent), and
it agrees with the CPU-time measurement. The request counts are unchanged: 1 manifest
list and 88 manifests.

## Rejected alternatives

- Make `FileRef.metrics` a loader that is called on first use. It needs a change to
  `core/types.py`, and a `FileRef` would no longer be plain data. Passing the maps on gets
  the same saving, because the map PyIceberg hands out is already lazy.
- Declare the fields of `FileMetrics` as `Mapping` in `core/types.py`. It would describe
  what the fields now hold more exactly. It is a change to the core and is left to its
  owner; nothing in the package mutates a metrics map.
- Skip the guard for entries, since the manifest itself passed it. A manifest inside the
  table can name a file outside it, and that is the case the guard exists for.
- Remember checked directories on the guard. A guard is shared and has no state; the
  memory belongs to the reader of one operation.
- Turn the collector off while a view is loaded. Measured with the collector off, the
  ratio of the medians was 1.47 against 1.43 with it on, so the collector is not what separates the plan
  from its floor.

## Consequences

- Planning is at 1.43 times its floor in CPU time, inside the target of 1.5 with little
  room. A wall-time run on a loaded machine can still publish a ratio above the target;
  the published figure should come from a quiet machine.
- What still separates the plan from its floor is one `FileRef` and one `FileMetrics` per
  file, the partition tuple, and the grouping of the planner. Building fewer objects per
  file would need a different `FileRef`, which belongs to the core.
- A `FileMetrics` read from a manifest holds PyIceberg mappings, not `dict` objects. Code
  that needs a `dict` (to mutate, or to serialize) must copy with `dict(...)`, as
  `compat.data_file_from_ref` does.
- A new check added to `PathGuard.check` that looks at the last segment of a location
  must also be reflected in what `check_file` calls a plain name. The tests above fail
  when the two disagree on the listed spellings.
