# 0140: Each seed of a soak has a DuckDB connection of its own

Status: accepted

## Context

The last long soak was ended by the system for lack of memory after 66,115 steps on three workers. Its
log had no figure for memory, so that the growth below explains all of it is a conclusion, not a
measurement.

One worker's loop over seeds 1, 2, 3 and so on, 60 steps each, was run for 22 minutes. After each seed a
script read what the process held (resident and swapped), what the C allocator had handed out, the
memory pool of Arrow, the number of Python objects, and DuckDB's own table `duckdb_memory()`. MiB,
one process each, load 11 to 27 from other work:

| Run | Seeds, steps | Held after seed 1, 10, 20, last | C allocator in use at the same seeds |
|---|---|---|---|
| One connection for all seeds, as it was | 31, 1,985 | 249, 299, 333, 364 | 39, 59, 76, 92 |
| The same with DuckDB's caches off | 22, 1,410 | 258, 306, 327, 312 | 36, 41, 44, 45 |
| A connection for each seed | 40, 2,562 | 243, 262, 272, 293 | 30, 31, 32, 32 |

The last run also had an unmerged rule that reads fewer snapshots again. Without that rule, a run of 8
minutes (14 seeds, 895 steps) held 236 MiB after seed 1 and 277 at the end, 277 at most, with the C
allocator at 31 and 32. The first run had gone from 39 to 64 by the same seed.

In the first run DuckDB's own account of its object cache rose from 3 to 215 MiB. That account is an
estimate, larger than what the process gained. Arrow held nothing between seeds, and the number of Python
objects rose by 2 to 3 % in the first run and in the last. A run of 13 seeds under
`tracemalloc` agrees: Python's memory stayed between 63.3 and 63.5 MiB while the C allocator
went from 103 to 130.

So the growth is DuckDB's. A connection keeps each Iceberg manifest it has parsed, by path, until it is
closed, and a worker had one connection for all its seeds. A limit does not help: with `memory_limit` at
1 MB the kept manifests stayed and the next read failed for lack of memory.

## Decision

- Each seed opens and closes a DuckDB connection. That costs about 0.45 s of processor time a seed.
- A line of the progress file has `memory_mib`, what the process held after the seed, swap included.
- Second line of defence. A worker that holds more than `--max-memory` (1,024 MiB) after a seed stops, the
  others go on to their bounds, and the result says `stopped_by: memory`. With more than one worker, a
  worker goes on in a fresh process after 100 seeds. Neither hides a growth: the figures are in every line.
- `harness/processes.py` has the process pool that `check` had, for `check` and the soak. Workers end with
  their parent however it ends. SIGTERM unwinds a command as Ctrl-C does, and then ends the process as before.
  Temporary directories of workers are made in one directory of the run, which is removed with it.
- `tidewater soak` holds a lock on `--out`, so a second soak there is refused. The system takes the lock back
  when the process ends. `--failures` names where the warehouses of failing seeds are kept, and the end of
  the output says where each one is.

## Rejected alternatives

- Turning DuckDB's cache off. It ends the growth, but a seed took 22.5 s of processor time instead of 16.2
  (seed 2, one run each).
- Recycling workers alone. The growth would go on between two starts.
- `max_tasks_per_child` of the process pool. A pool of one process for each turn does the same and needs no
  assumption about how the pool replaces a process.

## Consequences

- A worker held 295 MiB at most in 22 minutes. Five are about 1.5 GB. No run of several hours confirms it.
- `check` still shares one connection between its runs, whose number is bounded.
- Within one seed DuckDB can answer from memory for a manifest that has been deleted or damaged since it read
  it. The look for every named object in storage (I3) does not depend on DuckDB.
- A soak killed with SIGKILL leaves the warehouse of the seed it was at. The next start replaces it.
- Open: a mutants run that is stopped leaves its searches to end by themselves.
