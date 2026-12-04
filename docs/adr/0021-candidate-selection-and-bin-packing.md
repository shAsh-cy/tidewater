# 0021: Candidate selection and bin-packing for compaction

Status: accepted

## Context

The planner must decide which data files to rewrite and how to group them, from metadata
alone: planning is a dry run and may not read data or delete files. The plan must be
deterministic (same table state and config give the same plan hash) and every decision must
be explainable in one line.

## Decision

Selection, per data file (`engine/planner.py`):

- A file is small when `size_bytes < small_file_fraction * target_file_size_bytes`
  (defaults 0.75 and 128 MiB, so under 96 MiB). Rule: `is_small`.
- A file is delete-heavy when its estimated deleted fraction is above
  `delete_ratio_threshold` (default 0.1). Rule: `is_delete_heavy`.
- The deleted fraction is estimated from manifest metadata: each applicable delete file's
  record count is split evenly over the data files it applies to in the planned scope, summed
  and divided by the data file's record count, capped at 1. It is exact for a position delete
  file that names one data file and an estimate for shared position deletes and for equality
  deletes. Rule: `estimated_delete_ratio`. Applicability comes from the metadata-only
  `DeleteIndex` (partition, sequence number and `referenced_data_file`), which never
  under-reports.
- A file is a candidate when it is small or delete-heavy.

Grouping:

- Candidates never cross a partition: a group is one (spec id, partition tuple).
- Within a partition candidates are packed first-fit decreasing by size, ties broken by path.
  Bin capacity is `max_group_bytes`, or `target_file_size_bytes` when it is not set. A file
  larger than the capacity gets a bin of its own.
- A bin becomes an action when it holds at least `min_input_files` files (default 2), or
  when it holds a delete-heavy file. A delete-heavy file is rewritten even alone, because the
  gain is the removed delete work, not a merge.
- Actions are numbered `compact-0001` onwards in order of partition path, spec id and bin, and
  the inputs of an action are ordered by data sequence number, then path. Rows keep that order
  in the output.

The output of a group rolls over at the target file size while writing
(`engine/rolling.py`), so a group larger than the target gives several files.

## Rejected alternatives

- Read delete files while planning to get exact deleted fractions. It makes a dry run cost
  one GET per delete file, and the plan-time target (at most 1.5 times a bare view load)
  cannot hold.
- Best-fit or an optimal packing. First-fit decreasing is within 11/9 of optimal plus a
  constant, is a dozen lines, and is deterministic with a total sort order. The difference is
  at most a few extra groups.
- Sort-based or z-order rewrite. Out of scope for this version; the group order keeps the
  existing row order.
- One group per partition regardless of size. A large partition would be read and committed
  as one unit, and a single conflicting position delete would lose all of its work.

## Consequences

- The reason line of an action names the counts and the limits, for example
  `14 file(s) under 96 MiB; 3 delete file(s) apply`.
- A shared equality delete can make the estimate too low or too high for one file. The
  rewrite itself always applies deletes exactly; only the choice of candidates is estimated.
- With the default capacity a group's output is about one target-size file. Setting
  `max_group_bytes` higher gives fewer commits and larger units of lost work on a conflict.
- A lone small file in a partition is not rewritten (nothing to merge with).
