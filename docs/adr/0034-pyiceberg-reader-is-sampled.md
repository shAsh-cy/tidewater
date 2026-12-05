# 0034: The PyIceberg reader takes part in sampled checks only

Status: accepted

## Context

After every step the harness reads each new snapshot with every reader. A profile of one
44-step seeded run (phase A, load average about 20 on 6 cores) showed 21.6 s of 30 s of
check time inside the PyIceberg scan: about 8 ms per data file per read, the same through
our store bridge and through PyIceberg's own local file I/O. DuckDB took 5.7 s and the
harness's reference reader 2 s. A table of a few hundred small files, which is what the
workloads produce on purpose, made a step cost seconds.

## Decision

`WorldConfig.sampled_readers` (default: PyIceberg) take part only in thorough checks.
They read:

- every snapshot that first appears in a maintenance step (every snapshot a maintenance
  engine commits is read by all readers, once),
- every retained snapshot at every `read` operation (scenarios and seeded runs end with
  one; the state machine can issue one),
- the new snapshots of every `sample_every`-th other check (default 8), counted per world,
  so the choice is the same on every replay.

When a storage change makes the harness read old snapshots again (after a delete, to check
I2), the reread uses the two readers that are always on.

DuckDB and the reference reader read every checked state, so at least two independent
readers see every state. `sample_every = 1` restores the old behaviour. The setting is
part of a reproduction's recorded world settings.

## Rejected alternatives

- Drop PyIceberg from the panel: it is the reader most users have, and the only one of
  the three that shares no code with DuckDB or with us.
- Sample by wall time: not repeatable.
- Cache PyIceberg results per snapshot: snapshots are immutable but storage is not, and a
  cached read would not see a deleted file.

## Consequences

A snapshot written by a writer is not always read by PyIceberg at the step it appears; a
defect only PyIceberg would notice in a writer's snapshot is found at the next thorough
check instead, and the reported step is then later than the cause. Maintenance commits,
which are what the harness judges, are always read by all three.
