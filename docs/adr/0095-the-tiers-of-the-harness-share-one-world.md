# 0095: The engine tier extends the world at named points, and the world loads the table once per step

Status: accepted

## Context

The final audits (docs/reviews/final-solid.md M1, final-reuse.md M5, final-latency.md M7)
found three things about `harness/world.py` and `harness/engine_world.py`:

- `EngineWorld` overrode `_append`, `_delete`, `_upsert` and `_arm` by copying their bodies.
  The copies had drifted: the model tier's delete handled a delete that found no rows and
  the copy did not.
- `World` had no declared extension points. `EngineWorld` overrode 19 of its methods, 16 of
  them private, and `worldops.py` read six private attributes of the world 19 times.
- One step loaded the table 4 to 8 times on the harness's own account.

## Decision

**The bookkeeping exists once.** `World` keeps the only `_append`, `_delete`, `_upsert`,
`_arm` and `_check`. What differs between the tiers is behind small methods:

| Extension point | Model tier | Engine tier |
|---|---|---|
| `_writer_for(kind, args)` | a harness writer | DuckDB or PyIceberg through its adapter; the harness writer for delete modes no adapter writes |
| `_append_parts(writer, args, rows)` | one commit | one commit per requested file |
| `committed(writer, result, effect)` | the operation's marker is looked for in the table | the adapter's answer is taken |
| `_arm_fault(kind, maintainer, args, effect)` | the injector around the engine's handles | the catalog proxy |
| `_before_check()` | nothing | read the S3 proxy's records into the journal |

The table under test is created by one function, `world.create_table`, in both tiers.

**The extension points are declared.** `World.EXTENSION_POINTS` names every method a tier
may override. A test (`tests/harness/test_engine_parts.py`) fails when `EngineWorld`
overrides anything else, or when a name in the set no longer exists on `World`.

**`worldops` reads no private attribute.** What its functions use is public on the world:
`manifests`, `reference_scan`, `writers`, `raw_catalog`, `step_index` and `committed`.

**One load serves one purpose once.** `apply` loads the table once after the handler and
hands the state to the check, the counts and the frame. A maintenance step loads once before
its first phase and once after each phase; the state after a phase is the state before the
next. `_start`, `_finished` and the reclamation check use the state already loaded.

Measured with five seeds of 60 scheduled steps on the reference engine with faults, median
(minimum to maximum), on a machine shared with five other workers:

| | Before | After |
|---|---|---|
| `World.state()` calls per step | 4.82 (4.49 to 6.23) | 2.44 (2.35 to 2.81) |
| Catalog `load_table` calls per step | 6.67 (6.22 to 8.56) | 4.38 (4.08 to 5.14) |
| Milliseconds per step | 1532 (908 to 2893) | 1004 (776 to 2652) |

The two counts do not depend on the machine. The time does: the same seeds ran in a
different order of load, so the time is an indication only. A test
(`TestTableLoadsPerStep`) pins the loads of each kind of step.

**The reference scan arranges the delete files once per scan.** It used to pair every data
file with every delete file of the snapshot and ask the store for an object's size before
every use of its cached copy. Now a scan files the delete files under their partitions
once, splits a position delete file by the data files it names the first time a data file
needs it, and asks for the size of an object once per scan. Which files are read, and which
delete files count as applied, is unchanged.

One snapshot of 192 data files and 72 delete files, scanned by the old and the new code in
turn, five runs of ten scans each:

| | Before | After |
|---|---|---|
| Store HEADs per scan | 2064 | 264 |
| Milliseconds per scan | 1048 (929 to 1266) | 324 (259 to 421) |

In the five seeded runs above the scans asked for 269.6 HEADs per step before (194.5 to
694.7) and 110.5 after (83.0 to 223.2). `TestReferenceScanBudget` pins one HEAD per object
and scan.

## Not done, and why

The audit asks for more: a `Tier` protocol with a model-tier and an engine-tier
implementation passed into `World`, run tracking and frame building in classes of their
own, and `worldops` functions that take narrow collaborators and not the world. That is
not done in this pass.

- It moves every line through which a conformance result passes, in both tiers at once.
  The model tier is guarded by byte comparisons (the date-shift test, the determinism
  tests). The engine tier is not reproducible byte for byte (ADR 0093) and can only be
  checked by running it against the local stack, cell by cell.
- `EngineWorld.__init__` still sets its fields before calling the base constructor and
  drops the warehouse if that fails; it goes away with the split and not before.
- `World` still has about fifty methods.

What this pass removes is the part that had already caused a difference between the tiers:
the copied bodies and the undeclared coupling.
