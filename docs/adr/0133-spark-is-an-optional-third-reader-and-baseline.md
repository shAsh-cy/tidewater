# 0133: Spark is an optional reader of the harness and a baseline of the benchmarks

Status: accepted

## Context

The plan asked for Spark as a third reader when it is installed, and as a baseline that runs
`rewrite_data_files` and `rewrite_position_delete_files`. It was not installed. The build machine
has 11 GB of memory that other work shares, so the limit set for Spark was 2.5 GB.

Spark reads a table through a catalog. The harness reads one state from one metadata file, and a
model-tier state names a fixed root that does not exist on disk (ADR 0097).

## Decision

- **Installation.** Spark 4.0.5, Iceberg 1.12.0 and sqlite-jdbc 3.55.0.0 on Temurin JDK 21.0.13.1,
  all under `~/.local/opt`. `adapters/spark.py` pins the names, `tools/checksums.txt` has the
  hashes and sources, and a test compares the two. Nothing else of the project needs them.
- **One process.** `SparkProcess` starts `spark_driver.py` in the sandbox of the other engines
  (`SandboxedSession`). The driver uses the PySpark that Spark ships, on Tidewater's interpreter,
  and holds one local JVM with two threads and a heap of 1 GB. Every reader and world can share it.
- **Reading one state.** The driver registers the metadata file in an Iceberg JDBC catalog on an
  in-memory SQLite database, selects the snapshot with `VERSION AS OF`, writes the rows to an Arrow
  file and drops the table from that catalog without a purge. A test compares the files of the
  table before and after.
- **The fixed root.** Hadoop's mount table (`ViewFileSystemOverloadScheme`) puts the directory of the
  run behind `/tidewater/model`. Spark opens each file the metadata names by itself, so it stays
  independent of our store.
- **No cache outlives a read.** A cached read would not see a deleted or replaced file (ADR 0034),
  and one process serves many reads. Iceberg's runtime keeps the rows of delete files by path in the
  executor: `spark.sql.iceberg.executor-cache.enabled=false`. Its catalog keeps loaded tables:
  `cache-enabled=false`. Its manifest cache is off by default and is set off as well:
  `io.manifest.cache-enabled=false`. Hadoop's cache of file system objects holds no contents; it is
  off for the mount table, which differs per run. Spark's own file listing and metadata caches serve
  its built-in file sources and Hive tables, which an Iceberg read does not use. The baseline runs
  in the same session settings.
- **Errors.** A new process answers with its version before it gets a request. If it does not, that is
  an `EnvironmentProblemError`, and the tests skip with its text. Spark supports every delete format
  of v2 and v3, so whatever ends a read after that is a `ReadFailedError`. The text is the Java error
  and its root cause without the stack.
- **Registration.** `PlacedSparkReader` in `harness/readers.py` joins a world through
  `extra_readers`. The default panel keeps its three readers.
- **Baseline.** `SparkEngine` calls the two procedures with their defaults. The JVM is started before
  the measured time, because a user of Spark has a session running; the row says nothing about the
  cost of that session.
- **Absence.** `SparkInstallation.find` names each missing part. The tests skip with that text, the
  benchmark row is `not_run` with it, and `tidewater doctor` prints it without failing.

## Rejected alternatives

- `pyspark` from PyPI as a dependency: every installation of Tidewater would carry Spark.
- Iceberg's `InMemoryCatalog`: it reads through an in-memory file system whatever `io-impl` says.
- Rewriting the metadata to the real directory before the read: Spark would read a copy we made.
- Spark in the default panel: a gate would need a JVM, and a run would take minutes longer.

## Measurements

On the build machine with a load average of 28 to 37 on 6 cores, five fresh processes on a table of
20 files and 20,000 rows. Resident memory is that of the driver and the JVM together, sampled five
times a second. The numbers were typed in by hand from the output of scripts run on 2026-12-22 that
are not in the repository. No evidence file holds them and no gate checks them. They were taken
before the caches of delete files and manifests were set off.

| Measured | Median | Range |
|---|---|---|
| Start of the session | 37.3 s | 34.6 to 43.4 s |
| First read | 25.7 s | 21.1 to 31.8 s |
| Later reads, median of five per process | 1.60 s | 1.36 to 2.00 s |
| Peak resident memory | 578 MB | 563 to 593 MB |

The seven scenarios in one process, about 4 minutes, peaked at 726 MB. The installation takes 583 MB
of disk for Spark and 124 MB for the jars; the JDK was there.

## Consequences

- The tests that start Spark are marked `slow`: `make test-slow` runs them where Spark is installed.
- Spark agrees with the other readers on every state of all seven scenarios. It found one fault of
  ours on the way: the manifest writer declared `equality_ids` as a list of long, where the v2 spec
  has `list<136: int>`. PyIceberg, DuckDB and iceberg-go read either; Iceberg's Java library does not.
  A test now compares every field the writer declares with the spec.

## Tables an earlier build wrote

A build without that repair wrote the wrong type into every manifest. Spark fails on one
(`ClassCastException: Long cannot be cast to Integer`) only where the manifest holds an equality
delete file. Tidewater adds no equality delete files itself, so a user's table is affected when such
a build rewrote a delete manifest of another writer: it did so when a compaction or a dangling delete
removal took some delete files out of the manifest and left an equality delete file in it. The same
table was readable by Spark before. No row is lost.

The engine writes a manifest again only when it removes an entry from it, and carries every other
manifest unchanged. So an upgrade alone repairs nothing, and an ordinary compaction only the manifests
it happens to touch. A plan for `compact,dangling` with `delete_ratio_threshold=0` rewrites every
data file a delete file applies to and removes the delete files, which leaves `main` without such a
manifest. Older snapshots, tags and other branches keep theirs. No operation rewrites manifests alone.
