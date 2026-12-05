# 0077: Two keys for the expiry cutoff

Status: accepted

## Context

`MaintenanceRequest.options["older_than_ms"]` was listed in `core` as a common key without
a meaning. The reference engine read it as an age (ADR 0023). The Zamboni, iceberg-go and
PyIceberg adapters read it as an absolute time, and the harness turns its own
`older_than_age_ms` into an absolute `older_than_ms` before it calls an engine. The quality
review (H1) showed the result: sent through the harness, the reference engine reads a
timestamp near 1.8e12 as an age, finds no snapshot that old, answers nothing-to-do, and no
invariant objects.

## Decision

- `core.protocols` names two keys and documents them on `MaintenanceRequest`:
  `older_than_age_ms` (an age measured back from the engine's clock) and
  `older_than_timestamp_ms` (milliseconds since the Unix epoch). A request gives at most
  one.
- An engine honours the key it can and refuses the other with a reason. It never reads one
  as the other.
  - Reference engine: honours both. A timestamp becomes an age at the moment of selection.
    More than one cutoff key is a `UsageError`.
  - Zamboni and iceberg-go adapters: honour both (their flags take an age; a timestamp is
    converted with the adapter's clock, rounded up as before). More than one cutoff key
    ends with outcome `refused` before the CLI runs.
  - PyIceberg adapter: honours the timestamp. `older_than_age_ms` ends with `refused`: the
    PyIceberg call takes an absolute time and the adapter has no clock.
- `older_than_ms` stays, deprecated, with the meaning it had per engine: an age for the
  reference engine, a timestamp for the three adapters. Nothing that works today changes.

## Rejected alternatives

- Giving `older_than_ms` one meaning everywhere. Either the reference engine's users (CLI
  `--set older_than_ms=...`, recorded plan files, the cost bench) or the adapters' callers
  would silently get a different cutoff.
- Guessing from the size of the number (a value over some bound is a timestamp). A guess
  about a deletion cutoff is the kind of thing this project refuses to do.
- Only an age. Black-box runs last minutes; a caller that wants the same cutoff for several
  engines needs an absolute time.

## Consequences

- The harness still sends the deprecated key with an absolute time (`harness/world.py`),
  so its expiry steps against the reference engine are still vacuous until the harness
  sends `older_than_timestamp_ms` (or passes `older_than_age_ms` through) and
  `allow_delete`. That edit belongs to the harness owner.
- `EngineConfig` has two more fields; plan files record them. Plans written before still
  load.
- `policy_for` takes the current time, because a timestamp is turned into an age there.
- Tests: `tests/engine/test_expiry.py`
  (`test_the_cutoff_is_an_age_or_a_timestamp_and_each_key_means_one_thing`,
  `test_expiry_by_timestamp_removes_snapshots_through_the_engine`),
  `tests/adapters/test_engines.py` (`test_a_cutoff_given_twice_is_refused_without_running`,
  the command tests), `tests/adapters/test_iceberg_go.py` (`test_commands`).
