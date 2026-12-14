# Final audit: latency and calls

**Verdict.** The single-group, single-manifest path that the benchmarks measure is close to its
computed minimum: one bounded GET per manifest and manifest list, one GET per small data file,
no listing outside orphan cleanup, no HEAD before a read. Outside that shape the request count
grows faster than the work. A compaction of G groups reads the metadata of its own earlier
commits again for every group, twice, so metadata GETs grow with G squared (3201 GETs measured
for 32 groups where 286 would do). Every commit also fetches and decodes every live manifest of
the table to find the few entries it removes. Neither shows in `evidence/benchmarks.json`,
because the rewrite benchmark has one group and one manifest and the plan and orphan
benchmarks pin the catalog. The remaining findings are constant-factor waste (a wasted GET and
HEAD per large data file, delete files and shared manifests read twice, catalog loads repeated)
and per-file Python work that explains the missed plan target. The web app issues no duplicate
fetch and draws once per tick; it has one wasted request on the path to the first frame.

No file other than this one was created or changed in the repository. Experiment scripts are
in `<scratch>/final-latency/` (`lat.py` helpers,
`a_compact.py`, `b_misc.py`, `c_trace.py`, `d_expire_orphans.py`, `e_harness.py`,
`f_plan.py`, `g_rowgroups.py`, `h_more.py`, `i_last.py`, `j_deletes.py`, `ui.mjs`,
`ui2.mjs`); `<scratch>` stands for the scratch directory of the review session. Each is run with `uv run --no-sync python <script>` from the repository root, the
two `.mjs` files with `node` against `vite preview` of the existing `web/dist` (built today,
no source file newer than it).

## How the numbers were taken

- Requests: a recording wrapper around the bench `ModelEnv` store (`lat.py:Recorder`) that
  logs the operation and path of every call, so repeats of one object can be counted.
  Catalog round trips: counters on the raw PyIceberg catalog (`load_table`, `commit_table`,
  `list_tables`, `list_namespaces`) and on the `Catalog` facade. `SqlCatalog.commit_table`
  loads the table once itself; that load belongs to the catalog and is not held against the
  engine below.
- The machine was heavily loaded by other jobs for the whole session (1 minute load average
  between 16 and 59 on this host). Every timing below carries the load average read beside
  it and is five runs unless stated. Treat the times as ratios within one line, not as
  absolute figures. The counts do not depend on load.

## Computed minimum against what the code does

"Minimum" reads each immutable object once per operation and loads the table once per phase
that needs fresh state. M is the number of live manifests, S the number of snapshots, G the
number of rewrite groups.

| Hot path | Computed minimum | Measured | Where the excess comes from |
|---|---|---|---|
| Plan, compaction, 2000 files in 88 manifests | 1 load, 1 list GET, 88 manifest GETs | the same | none; time is 1.85 times the decode floor (M5) |
| Plan, expiry only, 32 snapshots | 32 list GETs, 32 manifest GETs | 33 and 80 | M3 |
| Rewrite, one group, 4 files under 1 MiB | 4 data GETs, 1 PUT | the same | none |
| Rewrite, one data file of 10.9 MB | 1 GET (2 if the footer is read first) | 3 GETs, 1 HEAD, 1.10 times the bytes | M1 |
| Rewrite, position delete file without a referenced data file | 1 GET | 2 GETs | M2 |
| Validate and commit, one group, table of 88 manifests | 2 loads at most, 1 list GET, 1 manifest GET, 2 manifest PUTs, 1 list PUT | 2 loads, 1 list GET, 88 manifest GETs, 2 PUTs, 2 HEADs, 1 PUT | H2, L1 |
| Compaction of 32 groups (32 partitions, 4 files each) | 33 loads, 32 list GETs, 126 manifest GETs, 128 data GETs | 65 loads, 1025 list GETs, 2048 manifest GETs, 128 data GETs | H1 |
| Expiry of 16 of 32 snapshots | 32 list GETs, 32 manifest GETs, 16 HEADs, 16 DELETEs | 32, 48, 16, 16 | M3 |
| Orphan cleanup, 100 other tables in the catalog | 3 loads, 1 pass over the catalog (101 loads), 1 LIST page | 3 loads, 2 passes (202 loads), 1 LIST page | M4 |
| Model-tier harness step | 1 load per step by the harness itself | 4.1 to 7.9 | M7 |
| Page load | 1 fetch per document shown | 14 requests, no duplicate, 1 answered with the page instead of a document | L5 |
| Time-lapse tick | 1 canvas draw, 1 layout | 1.03 draws, 1.03 layouts | none |

## Findings

### High

**H1. Rewrite validation reads the same snapshot deltas again for every group, twice, so a
run of G groups costs G squared metadata GETs.**

- Where: `src/tidewater/engine/compaction.py:299-321` (VALIDATE then COMMIT),
  `src/tidewater/iceberg/committer.py:226-232` and `:353-359` (both call `_validate`),
  `src/tidewater/iceberg/validation.py:114`, `src/tidewater/iceberg/metadata.py:256`
  (`added_since` builds a new `MetadataReader` on every call),
  `src/tidewater/iceberg/snapshot_build.py:188` and `:207` (the builder has a third reader
  and fetches the parent manifest list again).
- What is wrong: every group validates against all snapshots since the starting snapshot.
  From the second group on, those include the run's own earlier commits. The VALIDATE
  phase loads the table and reads the manifest list and the added manifests of each of
  them; the COMMIT phase loads the table and reads all of them again; then the builder
  reads the head manifest list a further time. Nothing is kept between the two phases or
  between groups, although a snapshot's delta never changes once it is committed.
- Measured (`a_compact.py`, 4 files per partition, one group per partition):

  | Groups | Catalog loads by the engine | List GETs | Manifest GETs | Data GETs | GETs that repeat an object already read |
  |---|---|---|---|---|---|
  | 1 | 3 | 2 | 2 | 4 | 2 |
  | 4 | 9 | 17 | 32 | 16 | 35 |
  | 8 | 17 | 65 | 128 | 32 | 163 |
  | 16 | 33 | 257 | 512 | 64 | 707 |
  | 32 | 65 | 1025 | 2048 | 128 | 2947 |

  Catalog loads by the engine are the raw `load_table` count minus the one load
  `SqlCatalog.commit_table` makes per commit: 1 for the plan and 2 per group. List GETs are
  G squared plus 1 and manifest GETs are 2 G squared. At 32 groups 2947 of
  3201 GETs fetch an object the run already fetched. The same pattern holds for
  dangling-delete removal with one concurrent append (`h_more.py dangling`): the
  appended snapshot's manifest list is read 5 times and its manifest 4 times, because
  `CheckedCatalog` runs `check_not_revived` on each load in addition to the committer's own
  validation (`src/tidewater/engine/dangling.py:58`, `:178`).
- Why it matters: Class B requests and wall time of a multi-partition compaction are
  dominated by metadata the run has already read. In the profiled harness seed
  (`e_harness.py profile`) `Committer._validate` is 12.4 s of 95.5 s, and the VALIDATE
  phase alone 10.2 s. The rewrite benchmark cannot see it: it asserts exactly one group
  (`bench/rewrite.py:158`).
- Fix: keep one `MetadataReader` and a `dict[int, SnapshotDelta]` per `Committer` (the
  operation already keeps one committer for the whole run, `compaction.py:164`) and let
  `added_since` take them, so each snapshot's delta is read once per run. Hand the same
  reader to `SnapshotBuilder`, so the head manifest list read by validation serves the
  build. Deltas are keyed by snapshot id and are immutable, so the cache needs no
  invalidation. With that, 32 groups cost 32 list GETs and 126 manifest GETs. Separately,
  decide whether the VALIDATE phase needs its own catalog load: the commit validates on
  fresh state anyway, so the phase's load is one round trip per group that changes no
  outcome on the path without conflicts.
- Verified by: the table above; per-phase breakdown printed by `a_compact.py` for 4 groups
  (validate: 4 loads, 6 list GETs, 12 manifest GETs; commit: 4 loads, 10 list GETs,
  16 manifest GETs).

**H2. Every commit that removes files fetches and decodes every live manifest of the table.**

- Where: `src/tidewater/iceberg/snapshot_build.py:246-276` (`_plan_removals`, the read is
  line 265).
- What is wrong: the builder walks the parent's manifests in list order and reads each one
  until all removed paths are found. It uses nothing that says which manifest holds a
  path: not the manifest's partition summaries, not its sequence number range, not the
  manifest the planner found the file in. When the group's files sit in the last manifest
  it reads all of them.
- Measured (`b_misc.py`, compaction restricted to the last partition, one group of 4
  files held by one manifest): the COMMIT phase issues 8, 32 and 88 manifest GETs for
  tables of 8, 32 and 88 manifests. The computed minimum is 1.
- Why it matters: a rewrite group's commit costs M GETs and M Avro decodes, so a
  compaction of G groups in a table of M manifests costs up to G times M. The published
  plan benchmark puts decoding 88 manifests at 0.21 s; that is paid again per group. The
  all-partitions run in H1 escapes it only because earlier manifests become empty and are
  skipped (`has_live_files`), which holds when every file of a manifest is rewritten.
- Fix: carry the manifest path on `FileRef` when `load_view` builds it (the reader knows
  it at `metadata.py:203`) and have `_plan_removals` open only the manifests named by the
  removed files, falling back to the scan for a path whose manifest is no longer in the
  parent list. Without a new field: skip a manifest whose `partitions` summary cannot
  contain the removed files' partition values, and skip a data manifest whose
  `min_sequence_number` is above every removed file's data sequence number.
- Verified by: `b_misc.py` (output lines `A2 manifests=8`, `=32`, `=88`).

### Medium

**M1. A data file over 1 MiB costs 3 GETs and 1 HEAD, and its first MiB is downloaded twice.**

- Where: `src/tidewater/store/fileio.py:38` (`RangeReader.__init__` fetches the first
  window before anything is asked), `:49-51` (HEAD for the size on `SEEK_END`),
  `src/tidewater/iceberg/scan.py:236` (the reader is opened without the size the manifest
  entry already carries), `src/tidewater/meter/cost.py:67` (`read_ahead_bytes` of 32 MiB
  against the reader's 1 MiB).
- What is wrong: Parquet is read footer first. The reader has already fetched bytes
  0 to 1 MiB, then needs the size (HEAD), then the tail (GET), then pyarrow asks for the
  body from offset 4 in one read (GET), which includes the first MiB again.
- Measured (`c_trace.py b2`, two files of 10.9 MB): per file `GET 0+1048576`, `HEAD`,
  `GET 10849334+1048576`, `GET 4+10913468`; bytes fetched are 1.102 times the file size.
  At 3.4 MB per file the count is the same (3 GETs, 1 HEAD). Files under 1 MiB cost one
  GET and no HEAD.
- Why it matters: 4 Class B requests where 1 or 2 do, on every input file near any
  realistic target size, and 1 MiB of transfer per file. The cost model predicts 1 GET
  for the same file, so the plan's `data_file_gets` is low by a factor of 3 to 4 for such
  tables.
- Fix: give `open_input` an optional `size` and pass `data_file.size_bytes`. With a known
  size the reader needs no HEAD and no eager first window: fetch the whole object in one
  GET when it is at most some threshold (the target file size is a natural one), else the
  tail window first and the body on demand. Set `CostModel.read_ahead_bytes` from the same
  constant the reader uses.
- Verified by: the trace above and `b_misc.py` (`B rows/file=100000` and `=400000`).

**M2. A position delete file that names no data file is fetched twice per group.**

- Where: `src/tidewater/engine/compaction.py:196` (`exact_index`), `:232-236`;
  `src/tidewater/engine/dangling.py:43`; `src/tidewater/iceberg/delete_index.py:90-93`;
  `src/tidewater/iceberg/scan.py:80-90`.
- What is wrong: `deletes_for` resolves the file's targets through
  `position_delete_targets`, which reads the file. The next lines load the same file
  into the group's `DeleteFileCache`. The two do not share what they read.
- Measured (`j_deletes.py`): 1 partition with 1 delete file gives `GET delete_file: 2`
  in the READ phase; 4 partitions with 4 delete files give 8.
- Why it matters: twice the requests and twice the decode for every such delete file,
  and these are the files that make a rewrite worth doing.
- Fix: build the cache first and give the index a resolver that answers from it
  (`pc.unique` over the cached `file_path` column), or have `position_delete_targets`
  accept a cache.
- Verified by: `j_deletes.py`, `repeats` shows `delete_file` equal to the number of delete
  files.

**M3. Expiry reads every manifest shared by expired and retained snapshots twice, and the
plan reads them a third time plus a view it does not use.**

- Where: `src/tidewater/engine/expiry.py:381-382` (cleanup), `:267-268`
  (`cleanup_shape`), `src/tidewater/iceberg/reachability.py:51` (one reader per walk),
  `src/tidewater/engine/planner.py:183` (`load_view` for every operation).
- What is wrong: the expired walk and the retained walk each build their own reader. The
  docstring of `cleanup_shape` says so and counts the manifest twice on purpose, so the
  prediction matches; the reads are still above the minimum. In `plan`, the head view is
  loaded before the operations are looked at, although expiry and orphan planning never
  touch it.
- Measured (`d_expire_orphans.py`, 32 appended snapshots, 16 expired): cleanup issues
  32 list GETs and 48 manifest GETs for 32 distinct manifests (16 repeats). A plan for
  expiry alone issues 33 list GETs and 80 manifest GETs (49 repeats), against 32 and 32.
- Why it matters: in a normal table nearly every manifest of an expired snapshot is still
  carried by a retained one, so expiry reads close to twice the manifests it needs, and
  plan followed by apply close to four times.
- Fix: let `snapshot_reachable` and `reachable` accept a `MetadataReader` and share one
  between the two walks in `_cleanup` and in `cleanup_shape`; update `ExpireShape` to
  count distinct manifests. In `planner.plan`, load the view only when an operation that
  uses it (compaction, dangling) is requested.
- Verified by: `d_expire_orphans.py` (lines `EXPIRE snapshots=32` and `EXPIRE PLAN`).

**M4. The shared-location check loads every table of the catalog, and one orphan run does
it twice.**

- Where: `src/tidewater/iceberg/catalog.py:124-130` (`table_locations` calls `load_table`
  per table), `src/tidewater/engine/orphans.py:134` (scan), `src/tidewater/engine/proof.py:163`
  (proof), also reached once per expiry cleanup and once per failed rewrite group.
- Measured (`d_expire_orphans.py`): one orphan cleanup with 0, 20 and 100 other tables in
  the catalog issues 5, 45 and 205 raw `load_table` calls: 3 by the run itself (before
  the listing, after it, and the proof's reload, which are by design) and two full passes
  over the catalog.
- Why it matters: with a REST catalog each of these is an HTTP round trip and a read of a
  metadata file by the catalog. The cost grows with the size of the catalog, not of the
  table, and no benchmark sees it because `bench/metadata.py:39-59` pins the catalog.
- Fix: within one `OrphanOperation`, skip the check in `scan` (the proof repeats it for
  every delete) and keep it in `plan_actions`, which has no proof. For repeated proofs in
  one run, pass the locations the first proof fetched. Where the catalog can list
  locations without loading each table, prefer that.
- Verified by: the three `ORPHANS` lines of `d_expire_orphans.py` with the per-phase
  breakdown (plan: 1 pass, cleanup: 1 pass).

**M5. Planning spends as long on per-file Python work as on decoding the manifests.**

- Where: `src/tidewater/iceberg/metadata.py:111-118` (`file_ref`),
  `src/tidewater/iceberg/compat.py:123-127` (`partition_path`, rendered per file),
  `src/tidewater/iceberg/paths.py:41` (a generator over every character of every path),
  `src/tidewater/iceberg/compat.py:374-383` (`parse_manifest` opens an `AvroFile` that
  converts the writer schema and resolves a reader for every manifest).
- Measured, profile (`c_trace.py plan`, 2000 files in 100 manifests, load 15.9): of
  1.58 s, `file_ref` is 0.79 s (path guard 0.31 s, of which the character loop 0.23 s
  over 280,669 generator steps; `partition_to_path` 0.22 s; `_metrics_of` 0.12 s) and
  `AvroFile.__enter__` 0.41 s for 101 files that share two schemas.
- Measured, timing (`f_plan.py`, the plan benchmark's table: 2000 data files, 8 delete
  files, 88 manifests; five interleaved rounds, load 36.5 to 38.4), with the changes
  applied by monkeypatch inside the script only:

  | Variant | Median s | Min | Max | Ratio to floor |
  |---|---|---|---|---|
  | Floor: fetch and decode every manifest | 0.417 | 0.350 | 0.642 | 1.00 |
  | Plan as shipped | 0.770 | 0.686 | 1.459 | 1.85 |
  | Control-character check as one compiled regex | 0.738 | 0.561 | 1.748 | 1.77 |
  | That, and the partition path cached per spec and partition tuple | 0.568 | 0.427 | 0.998 | 1.36 |
  | Those, and the Avro reader cached per writer schema | 0.492 | 0.363 | 1.268 | 1.18 |
  | Floor with the Avro reader cached per writer schema | 0.190 | 0.158 | 0.329 | 0.46 |

  The plan with all three patches selects the same 8 groups with the same inputs.
- Why it matters: `plan.time` is published as missed (1.99 against a target of 1.5). Two
  small changes bring it under the target. The third halves the cost of every manifest
  read in the engine, which is also the largest single item in the harness profile
  (`AvroFile.__enter__`: 28.6 s of 95.5 s over 2997 opens).
- Fix: in `paths.unsafe_spelling` use a compiled `[\x00-\x1f\x7f]` search. In
  `MetadataReader`, keep a dict from `(spec_id, partition tuple)` to the rendered path and
  call `spec.partition_to_path` on a miss only; resolve `specs()` and `schema()` once per
  reader instead of per entry. In `compat`, cache the converted schema and the resolved
  reader by the Avro schema string of the file header (the readers hold no per-file
  state), with a probe as for the other wrapped APIs.
- Verified by: `c_trace.py plan` and `f_plan.py`; the equivalence of the regex check was
  asserted against the generator on every path of the table and four hostile strings.

**M6. Cleanup after a failed group walks the whole table's metadata once per group.**

- Where: `src/tidewater/engine/compaction.py:348` (no `hint`),
  `src/tidewater/engine/proof.py:58-67`, `:163`.
- What is wrong: the proof loads the table and computes the full reachable set (every
  snapshot's manifest list, every manifest) to delete files the run wrote itself and
  never committed. `current_reach` can reuse a set computed for the same metadata file,
  and expiry and orphan cleanup pass one, but compaction does not, so consecutive failed
  groups repeat the walk although the metadata file has not changed between them.
- Measured (`h_more.py cleanup`, manifest PUTs made to fail so that every group fails):
  1, 4 and 8 failed groups issue 1, 16 and 64 manifest list GETs and as many manifest
  GETs in the CLEANUP phase. One walk is 1, 4 and 8 of each.
- Why it matters: a failure that hits every group (a store outage on the metadata
  prefix, a permission error) turns into G full metadata walks plus G passes over the
  catalog (M4). In the profiled harness seed, which injects faults, this path is 12.8 s
  of 95.5 s for 13 proofs.
- Fix: keep the `Reach` of the last proof on the operation and pass it as `hint`; it is
  reused only when the catalog still points at the same metadata file, which is the rule
  `current_reach` already applies.
- Verified by: `h_more.py cleanup` and the profile lines `proof.py:144(prove)` and
  `reachability.py:83(reachable)`.

**M7. The model-tier harness loads the table 4 to 8 times per step on its own account, and
its reference reader loops over every data file and delete file pair with a HEAD per pair.**

- Where: `src/tidewater/harness/world.py:431`, `:456`, `:777`, `:808`, `:814`, `:831`,
  `:848` (seven call sites of `self.state()` on the path of one maintenance step; three
  of them consecutive in `_observe` with nothing between them that can change the table);
  `src/tidewater/harness/readers.py:84-126` (`_scan_file`, `_delete_mask`, `_parquet`).
- Measured, counts (`e_harness.py rate`, five seeds of 60 scheduled steps): `World.state()`
  is called 4.09 to 7.86 times per step and the catalog's `load_table` 6.0 to 10.4 times
  per step. Steps per second: median 0.57, minimum 0.20, maximum 1.40 at load 33 to 59
  (the published figure on a quieter machine is about 2).
- Measured, profile of one seed (64 steps, 95.5 s under the profiler, load 41):
  `load_table` 8.7 s over 656 calls; the reference scan 18.0 s, in which `_delete_mask`
  runs 120,346 times and `_parquet` 17,307 times, each with a HEAD (21,123 HEADs in all,
  9.2 s); DuckDB 18.2 s; Avro file opens 28.6 s (M5); proof walks 12.8 s (M6); rewrite
  validation 12.4 s (H1).
- Why it matters: the published reason for missing the seeds-per-minute target is that
  each step does real I/O and is judged by two readers. The profile shows that about half
  of a step is repeated work with a known fix: reloading an unchanged table, pairing
  every data file with every delete file of the snapshot, a HEAD before each cache hit,
  and the three engine findings above.
- Fix: in `apply`, load the state once after the handler and pass it to `_check`,
  `_counts` and `_frame`; in `_one_phase` and `_observe`, load once before and once after
  the phase. In `ReferenceScan.scan`, group the delete files by partition key once, index
  each position delete file by `file_path` once per scan, and validate cached files once
  per scan (the journal already counts mutations: `world.py:462`) instead of per pair.
- Verified by: `e_harness.py rate` and `e_harness.py profile`.

**M8. Every object-store request of the engine is issued one after another.**

- Where: `src/tidewater/iceberg/metadata.py:201-203`, `src/tidewater/iceberg/reachability.py:56-69`,
  `src/tidewater/engine/proof.py:171-176` (one HEAD per path),
  `src/tidewater/engine/deleter.py:81-82` (one DELETE per path),
  `src/tidewater/engine/compaction.py:266-276` (input files read in sequence).
- What is wrong: there is no thread pool or batching anywhere in `store`, `iceberg` or
  `engine` (`grep -rn "ThreadPool\|concurrent.futures\|asyncio" src/tidewater` finds only
  the harness and the command line). `ObjectStore` has no multi-object delete, so N
  orphans are N sequential HEADs and N sequential DELETEs.
- Measured (`h_more.py serial`, the plan table, 81 GETs per `load_view`): with 20 ms added
  to each GET, `load_view` goes from a median of 1.78 s (min 1.37, max 2.24) to 4.01 s
  (min 3.41, max 4.49) at load 38. The added time is at least 81 times the delay, as a
  serial reader must show.
- Why it matters: on the local store of the model tier a request takes microseconds, so
  the gates and benchmarks see none of this. Against S3 every request is a round trip of
  tens of milliseconds, and wall time is the request count times that.
- Fix: fetch manifests through a small bounded pool inside `MetadataReader` (the meter
  and the counting store are already thread-safe: `meter.py:149`); add
  `delete_many(paths)` to `ObjectStore` with `DeleteObjects` in `S3Store` and a loop in
  `LocalStore`; run the proof's HEADs through the same pool.
- Verified by: the grep and the measurement above. What a pool would save was not
  prototyped and no S3 endpoint was used.

### Low

**L1. One HEAD per manifest written.** `src/tidewater/store/fileio.py:189-190`:
PyIceberg's `to_manifest_file` asks the output file for its length, and
`StoreOutputFile.__len__` answers with a HEAD although the same object wrote those bytes a
moment earlier. Measured in every commit of `a_compact.py` and `j_deletes.py`: `HEAD manifest`
equals `PUT manifest` (2 per commit, 3 with a delete manifest). Fix: let the output stream
record the length it stored and return it from `__len__`.

**L2. Per-group work proportional to the whole table.** `src/tidewater/engine/compaction.py:215`
rebuilds `view.data_by_path()` (a dict over every live data file,
`src/tidewater/core/types.py:123`) for each group, and `removable_deletes` (`:83`) walks
every data file of the view for each group that has deletes. Measured (`i_last.py`): one
`data_by_path()` over 200,000 files takes a median of 456 ms (min 216, max 1223, load 44.7);
a run of 500 groups pays that 500 times. Fix: build the dict once in `_plan` and keep it on
`_Start`; index data files by partition once for `removable_deletes`.

**L3. A compacted file keeps one row group per input batch.** `src/tidewater/engine/rolling.py:102-116`
writes each batch as its own row group, and a batch never spans input files. Measured
(`g_rowgroups.py`, `i_last.py`): 48 inputs give 48 row groups, 200 give 200 (footer 98 KB),
400 give 400 (footer 196 KB against 1.4 KB for one row group; footer parse 2.5 ms against
0.2 ms). Two inputs of 400,000 rows in one row group each come out as 14 row groups and
29 percent more bytes than went in (28.35 MB from 21.90 MB), and on this data one
`write_table` call over the same rows is 12 to 27 percent smaller than the engine's output.
No read-time penalty was measured with pyarrow or DuckDB at load 45, and grouping five
batches per row group did not shorten the encode (`h_more.py encode`: median 1.50 s against
1.31 s), so this is filed low. Fix: accumulate batches up to a row count or byte bound
before `write_table`, which keeps memory bounded by that bound.

**L4. The PyIceberg engine adapter starts a Python process per request and one more per
engine object.** `src/tidewater/adapters/pyiceberg_engine.py:176-184` and `:166`. Measured
(`h_more.py driver`): one launch that only answers a version request takes a median of
3.92 s (min 2.54, max 6.65, load 33.7). `discover` is called for every engine-tier world
and again after every crashed or failed run (`src/tidewater/harness/world.py:860`), and
`bench/engines.py:278` times the whole launch as the engine's `wall_s`, while the
reference engine runs in the benchmark's own process. Fix: keep one driver process per
engine object that reads one JSON request per line, read the version once per sandbox,
and report launch time apart from run time in the comparison. Zamboni and iceberg-go are
command-line tools, where a process per request is the tool's own interface.

**L5. The first hero frame waits for a request that can never succeed.**
`web/src/app/controller.ts:163-171`: the page fetches `scenarios/<name>.json` first and
only when that is missing fetches `scenarios/tidewater-<name>.json`. Every published
scenario has the prefixed name (`ls evidence/scenarios`), so the first request always
fails, and the second starts only after the first has been classified, which in turn
waits for the validator chunk (`:196`). Measured (`ui.mjs`, request log and resource
timing): the plain name is answered at 2247 ms with the page itself, the real file is
requested at 3533 ms and arrives at 3624 ms. The first-frame budget test routes fixtures
that use the plain name (`web/e2e/budgets.spec.ts:13`), so it does not see this. First
frame mark over five loads on this machine: median 4747 ms, min 1455, max 4833 at load 45
(budget 1000 ms on a quiet machine). Fix: request the prefixed name first, or both at
once, or publish the reference engine's scenarios under the plain name.

**L6. All six top-level documents are fetched and validated at startup whatever view is
shown.** `web/src/app/controller.ts:73-83`. Measured: `summary`, `matrix`, `cost`, `soak`,
`mutants` (96 KB) and `benchmarks` are requested within 6 ms of the hero scenario and
validated on the main thread before or around the first frame. The view code is already
split per view. Fix: fetch `matrix` (the scenario picker needs it) and `summary` at start
and the rest when their view is first opened.

**L7. A hover redraws and lays out the whole canvas, and each pointer move forces a layout.**
`web/src/hero/TimelapseRenderer.ts:80` recomputes `layoutBands` (a sort and a squarified
treemap per partition) on every draw, including draws whose only change is the hovered
file; `web/src/hero/HeroCanvas.tsx:38` recomputes `changedPartitions`, which
`HeroView.tsx:424` has already memoized; `web/src/hero/scale.ts:27` builds a four-entry
record for every file drawn; `HeroCanvas.tsx:54` reads `getBoundingClientRect` on every
pointer move, after the previous move's commit of the hover panel. Measured (`ui.mjs`):
300 pointer moves give 240 full draws, 300 `getBoundingClientRect` calls and 0.80 layouts
per move; playback gives 1.03 draws and 1.03 layouts per tick and no
`getBoundingClientRect`, with 17.5 `fillRect` calls per draw. At the published sizes (at
most 52 files per frame) this is cheap; a dropped report has no bound on files per frame.
Fix: cache the layout by frame index and canvas size, pass `changed` in from the store or
memoize it per frame, hoist the color table out of `sizeColor`, and cache the canvas
rectangle on resize and scroll.

## Timings recorded

| What | Median | Min | Max | Load |
|---|---|---|---|---|
| Plan as shipped, 2000 files in 88 manifests | 0.770 s | 0.686 | 1.459 | 36.5 to 38.4 |
| Decode floor for the same table | 0.417 s | 0.350 | 0.642 | 36.5 to 38.4 |
| `load_view`, 81 GETs, local store | 1.784 s | 1.367 | 2.243 | 38.0 |
| `load_view`, 81 GETs, 20 ms added per GET | 4.012 s | 3.405 | 4.489 | 37.9 |
| Encode 48 batches of 25,000 rows as shipped | 1.305 s | 1.063 | 1.437 | 38.3 |
| Harness, steps per second over five seeds | 0.57 | 0.20 | 1.40 | 32.8 to 58.7 |
| PyIceberg driver, one launch | 3.916 s | 2.541 | 6.654 | 33.7 |
| `data_by_path()` over 200,000 files | 456 ms | 216 | 1223 | 44.7 |
| Time-lapse tick handler (store update and canvas draw) | 0.50 ms | 0.10 | 170.7 | 40.6 |
| Browser frame interval during playback, 686 frames | 16.7 ms | 16.5 | 1099.9 | 40.6 |
| First hero frame mark | 4747 ms | 1455 | 4833 | 44.8 |

One rewrite group of 48 files of 25,000 rows, profiled once (`c_trace.py rewrite`, load
19.2): 3.18 s in all; Parquet encode 1.44 s, decode with delete application 0.57 s, local
file writes 0.62 s, the SQLite commit 0.21 s. The published miss against the DuckDB copy
floor is encode time inside pyarrow, on one thread; nothing in the engine's own Python
shows in that profile.

During playback 87 of 686 browser frames were longer than 20 ms and 41 longer than 50 ms.
The tick handler's median of 0.5 ms and the draw's 20 canvas calls do not account for
that; the machine load does. This run cannot separate the two.

## Not verified

- That the per-draw allocations in L7 cost measurable time. They were read in the code;
  only the draw and layout counts were measured.
- What H1 and H2 cost against a real object store. The counts are exact; no S3 endpoint or
  REST catalog was started.
- The saving from a request pool in M8.
- `src/tidewater/adapters/writers.py:86-108`: the DuckDB writer appears to make three
  catalog round trips around each write (snapshots before, snapshots after, and a
  `load_table` for the format version at `:73` and `:114`). Read, not run: the engine tier was not
  started.
- `src/tidewater/iceberg/compat.py:103-112`: `_slot` scans the field list three times per
  manifest entry. It did not stand out in the plan profile and was not measured alone.

## What is in good shape

- Manifest lists and manifests are fetched with one bounded GET each, with no HEAD and
  no second read inside one `MetadataReader`; `load_view` on 88 manifests issues exactly
  89 GETs.
- Data files under 1 MiB cost one GET and no HEAD; an output file is one PUT.
- No LIST is issued outside orphan cleanup, and that one is a single pass.
- The data path has no per-row Python: delete application is Arrow `is_in` and a semi
  join per batch, and the rewrite profile shows no engine Python above 0.05 s.
- Planning reads no data file and no delete file.
- The orphan proof reuses the reachable set of the scan when the metadata file is
  unchanged (`proof.py:65`), so an orphan run walks the metadata once.
- The harness keeps one DuckDB connection per soak and one per world, and caches parsed
  manifests across steps (`harness/manifests.py:156`).
- The web app fetches no document twice, draws the canvas once per store change behind a
  key check, runs one interval while playing and none when paused, and reads no layout
  during playback.

## Not examined

- The engine tier with its services running: the S3 and catalog proxies
  (`stack/proxy.py`, `stack/forward.py`), `S3Store` against a gateway, multipart behaviour
  of large outputs, and the third-party engines' own request counts.
- Memory: the rewrite's peak RSS, which is a published miss.
- Format v3 reads (deletion vectors) and equality deletes over several columns.
- The mutant runner, the report builder, command-line start-up and import time.
- The matrix, cost and teeth views of the web app, and behaviour with a large dropped
  report.
