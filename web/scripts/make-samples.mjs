// Writes deterministic sample documents to src/fixtures/ for unit tests and Playwright.
// These are not measurements. Every title says so, and the app never loads them itself.
// Run: node scripts/make-samples.mjs (no arguments, same output every time).
import { mkdir, writeFile } from "node:fs/promises";

const MB = 1024 * 1024;
const TARGET = 128 * MB;
const HOUR_MS = 3_600_000;
const SAMPLE = "(sample data)";
const GENERATED_AT = "2026-12-01T00:00:00Z";
const VERSION = "1.0";

// mulberry32: a small seeded generator so the output never changes between runs.
function prng(seed) {
  let a = seed >>> 0;
  return () => {
    a = (a + 0x6d2b79f5) >>> 0;
    let t = a;
    t = Math.imul(t ^ (t >>> 15), t | 1);
    t ^= t + Math.imul(t ^ (t >>> 7), t | 61);
    return ((t ^ (t >>> 14)) >>> 0) / 4294967296;
  };
}

// A tiny table simulator: enough bookkeeping to emit schema-valid frames.
class SampleTable {
  constructor(partitions, seed) {
    this.rand = prng(seed);
    this.partitions = new Map(partitions.map((p) => [p, []]));
    this.nextFile = 1;
    this.stepIndex = 0;
    this.snapshotSeq = 0;
    this.simTime = 0;
    this.totals = { delete_files: 0, manifests: 0, class_a: 0, class_b: 0, free_ops: 0 };
    this.frames = [];
  }

  between(lo, hi) {
    return Math.floor(lo + this.rand() * (hi - lo));
  }

  addFile(partition, bytes) {
    const rows = Math.max(1, Math.round(bytes / 220));
    this.partitions.get(partition).push([this.nextFile, bytes, rows, 0, 0]);
    this.nextFile += 1;
  }

  commit(fields) {
    this.stepIndex += 1;
    this.snapshotSeq += 1;
    const step = {
      index: this.stepIndex,
      outcome: "committed",
      partition: null,
      snapshot_id: String(6_917_529_027_641_081_856n + BigInt(this.snapshotSeq) * 7_919_000_000_007n),
      snapshot_seq: this.snapshotSeq,
      sim_time_ms: this.simTime,
      ...fields,
    };
    this.frame(step);
  }

  frame(step) {
    const partitions = [...this.partitions.entries()].map(([partition, files]) => ({
      partition,
      files: files.map((f) => [...f]),
    }));
    const all = partitions.flatMap((p) => p.files);
    this.frames.push({
      step,
      partitions,
      totals: {
        data_files: all.length,
        delete_files: this.totals.delete_files,
        manifests: this.totals.manifests,
        bytes: all.reduce((sum, f) => sum + f[1], 0),
        class_a: this.totals.class_a,
        class_b: this.totals.class_b,
        free_ops: this.totals.free_ops,
      },
    });
  }

  append(by, picks, op = "append") {
    for (const [partition, bytes] of picks) this.addFile(partition, bytes);
    this.totals.manifests += 1;
    this.totals.class_a += picks.length + 3;
    this.totals.class_b += 2;
    this.commit({ lane: "writer", op, by, added_data_files: picks.length });
  }

  positionDeletes(by, partition, fileCount, op = "delete") {
    const files = this.partitions.get(partition);
    const touched = files.slice(-fileCount);
    for (const f of touched) {
      f[3] = Math.min(f[2], f[3] + Math.round(f[2] * (0.15 + this.rand() * 0.45)));
      f[4] += 1;
    }
    this.totals.delete_files += touched.length;
    this.totals.manifests += 1;
    this.totals.class_a += touched.length + 3;
    this.totals.class_b += touched.length + 2;
    this.commit({ lane: "writer", op, by, partition, added_delete_files: touched.length });
  }

  compact(by, partition) {
    const files = this.partitions.get(partition);
    const liveBytes = files.reduce((sum, f) => sum + Math.round(f[1] * (1 - f[3] / f[2])), 0);
    const removedDeletes = files.reduce((sum, f) => sum + f[4], 0);
    const removed = files.length;
    files.length = 0;
    let rest = liveBytes;
    let added = 0;
    while (rest > 0) {
      const bytes = Math.min(rest, TARGET);
      this.addFile(partition, bytes);
      rest -= bytes;
      added += 1;
    }
    this.totals.delete_files -= removedDeletes;
    this.totals.manifests += 1;
    this.totals.class_a += added * 2 + 3;
    this.totals.class_b += removed + removedDeletes + 4;
    this.commit({
      lane: "maintainer",
      op: "compact",
      by,
      partition,
      added_data_files: added,
      removed_data_files: removed,
      removed_delete_files: removedDeletes,
    });
  }

  expire(by) {
    const deleted = this.totals.manifests - this.partitions.size;
    this.totals.manifests = this.partitions.size;
    this.totals.class_a += 3;
    this.totals.class_b += deleted + 4;
    this.totals.free_ops += deleted + this.nextFile - 1;
    this.commit({ lane: "maintainer", op: "expire", by, deleted_objects: deleted + this.nextFile - 1 });
  }

  orphans(by, count) {
    this.stepIndex += 1;
    this.totals.class_a += 4;
    this.totals.free_ops += count;
    this.frame({
      index: this.stepIndex,
      lane: "maintainer",
      op: "orphans",
      by,
      outcome: "committed",
      partition: null,
      snapshot_id: null,
      snapshot_seq: null,
      sim_time_ms: this.simTime,
      deleted_objects: count,
    });
  }

  scenario(name, title, description, focus) {
    return {
      schema_version: VERSION,
      kind: "scenario",
      name,
      title: `${title} ${SAMPLE}`,
      description,
      engine: "tidewater",
      tier: "model",
      target_file_size_bytes: TARGET,
      focus_partition: focus,
      frames: this.frames,
    };
  }
}

function fragmentAndHeal() {
  const regions = [
    "ap-east",
    "ap-south",
    "eu-central",
    "eu-west",
    "me-central",
    "sa-east",
    "us-east",
    "us-west",
  ];
  const partitions = regions.map((r) => `region=${r}`);
  const table = new SampleTable(partitions, 20261201);
  for (let hour = 0; hour < 48; hour += 1) {
    table.simTime = hour * HOUR_MS;
    const picks = partitions
      .filter((p) => p === "region=eu-west" || table.rand() < 0.72)
      .map((p) => [p, table.between(3 * MB, 14 * MB)]);
    table.append("DuckDB", picks);
    if (hour === 19 || hour === 33 || hour === 43) {
      table.positionDeletes("DuckDB", hour === 33 ? "region=us-east" : "region=eu-west", 5);
    }
  }
  table.simTime = 48 * HOUR_MS;
  for (const partition of ["region=eu-west", ...partitions.filter((p) => p !== "region=eu-west")]) {
    table.compact("tidewater", partition);
  }
  table.simTime = 49 * HOUR_MS;
  table.expire("tidewater");
  table.simTime = 124 * HOUR_MS;
  table.orphans("tidewater", 4);
  return table.scenario(
    "fragment-and-heal",
    "Fragment and heal",
    "Hourly microbatches for two simulated days, then compaction and expiry. Sample data for interface tests, not a measurement.",
    "region=eu-west",
  );
}

function mergePressure() {
  const partitions = ["ts_day=2026-12-01", "ts_day=2026-12-02", "ts_day=2026-12-03", "ts_day=2026-12-04"];
  const table = new SampleTable(partitions, 7);
  for (const p of partitions) {
    table.append("DuckDB", [
      [p, 96 * MB],
      [p, 110 * MB],
      [p, 71 * MB],
    ]);
  }
  for (let minute = 0; minute < 12; minute += 1) {
    table.simTime = minute * 60_000;
    table.positionDeletes("DuckDB", partitions[minute % 4], 2, "merge");
  }
  for (const p of partitions) table.compact("tidewater", p);
  return table.scenario(
    "merge-pressure",
    "Merge pressure",
    "A MERGE every simulated minute piles up delete files; compaction removes them. Sample data for interface tests, not a measurement.",
    "ts_day=2026-12-01",
  );
}

function appendOnly() {
  const partitions = ["ts_day=2026-12-01", "ts_day=2026-12-02", "ts_day=2026-12-03"];
  const table = new SampleTable(partitions, 3);
  for (let i = 0; i < 6; i += 1) {
    table.simTime = i * HOUR_MS;
    table.append(
      "DuckDB",
      partitions.map((p) => [p, table.between(20 * MB, 60 * MB)]),
    );
  }
  return table.scenario(
    "append-only",
    "Appends only",
    "Writers append and no maintenance runs. Sample data for interface tests, not a measurement.",
    null,
  );
}

const SCENARIOS = [
  [
    "fragment-and-heal",
    "Fragment and heal",
    "Hourly microbatches for two simulated days, then compaction and expiry.",
  ],
  ["merge-pressure", "Merge pressure", "A MERGE every simulated minute; delete files pile up."],
  [
    "race-the-merge",
    "Race the merge",
    "A compaction plans, a MERGE adds position deletes, the compaction commits.",
  ],
  [
    "crash-mid-rewrite",
    "Crash mid rewrite",
    "Crash after data write; orphans appear and are cleaned after the grace window.",
  ],
  ["ambiguous-commit", "Ambiguous commit", "The commit lands but the client times out."],
  ["two-maintainers", "Two maintainers", "Two engines maintain the same table concurrently."],
  ["branch-and-tag", "Branch and tag", "A tag and a branch pin old snapshots."],
];
const ENGINES = [
  { name: "tidewater", version: "0.0.0-sample", note: "Reference engine. Sample data." },
  { name: "engine-a", version: "1.2.3-sample", note: "Invented engine for interface tests." },
  { name: "engine-b", version: "4.5.6-sample", note: "Invented engine for interface tests." },
  { name: "engine-c", version: "0.9.0-sample", note: "Invented engine for interface tests." },
];

function cellFor(engine, scenario) {
  const base = {
    engine,
    scenario,
    tier: "model",
    seeds: 25,
    invariant: null,
    finding_status: null,
    playback: null,
  };
  if (engine === "engine-c" && scenario !== "fragment-and-heal") {
    return { ...base, status: "not_run", reason: "Sample: engine not installed on this machine.", seeds: 0 };
  }
  if (engine === "engine-a" && (scenario === "two-maintainers" || scenario === "branch-and-tag")) {
    return {
      ...base,
      status: "unsupported",
      reason: "Sample: the engine documents no support for this operation.",
    };
  }
  if (engine === "engine-b" && scenario === "race-the-merge") {
    return {
      ...base,
      status: "finding",
      reason: "Sample: rows deleted by a concurrent MERGE reappear after the compaction commit.",
      invariant: "I5",
      finding_status: "pending report",
      playback: "engine-b--race-the-merge",
    };
  }
  if (engine === "engine-b" && scenario === "crash-mid-rewrite") {
    return {
      ...base,
      status: "finding",
      reason: "Sample: orphan cleanup deleted a file inside the grace window.",
      invariant: "I4",
      finding_status: "pending report",
    };
  }
  const playback =
    engine === "tidewater" && scenario === "race-the-merge" ? "tidewater--race-the-merge" : null;
  return { ...base, status: "pass", reason: "Sample: all invariants held on every seed.", playback };
}

function matrix() {
  return {
    schema_version: VERSION,
    kind: "matrix",
    generated_at: GENERATED_AT,
    engines: ENGINES,
    scenarios: SCENARIOS.map(([name, title, description]) => ({
      name,
      title: `${title} ${SAMPLE}`,
      description,
    })),
    cells: SCENARIOS.flatMap(([scenario]) => ENGINES.map((e) => cellFor(e.name, scenario))),
  };
}

function raceTheMerge(engine, correct) {
  const part = "ts_day=2026-12-01";
  let seq = 0;
  const snap = () => {
    seq += 1;
    return { snapshot_seq: seq, snapshot_id: String(4_611_686_018_427_387_904n + BigInt(seq) * 104_729n) };
  };
  const steps = [
    {
      lane: "writer",
      op: "append",
      by: "DuckDB",
      outcome: "committed",
      partition: part,
      ...snap(),
      added_data_files: 4,
    },
    {
      lane: "writer",
      op: "append",
      by: "DuckDB",
      outcome: "committed",
      partition: part,
      ...snap(),
      added_data_files: 3,
    },
    {
      lane: "writer",
      op: "delete",
      by: "DuckDB",
      outcome: "committed",
      partition: part,
      ...snap(),
      added_delete_files: 1,
    },
    { lane: "storage", op: "advance-clock", by: "harness", outcome: "ok", amount_ms: 60_000 },
    { lane: "maintainer", op: "compact", by: engine, phase: "plan", outcome: "ok", partition: part },
    {
      lane: "writer",
      op: "merge",
      by: "DuckDB",
      outcome: "committed",
      partition: part,
      ...snap(),
      added_data_files: 2,
      added_delete_files: 3,
    },
    { lane: "storage", op: "store-fault", by: "harness", outcome: "ok", reason: "one PUT delayed by 200 ms" },
  ];
  if (correct) {
    steps.push(
      {
        lane: "maintainer",
        op: "compact",
        by: engine,
        phase: "commit",
        outcome: "validation",
        partition: part,
        reason: "a concurrent commit added position deletes for a file in the group",
      },
      {
        lane: "maintainer",
        op: "compact",
        by: engine,
        phase: "retry",
        outcome: "committed",
        partition: part,
        ...snap(),
        added_data_files: 1,
        removed_data_files: 9,
        removed_delete_files: 4,
      },
    );
  } else {
    steps.push({
      lane: "maintainer",
      op: "compact",
      by: engine,
      phase: "commit",
      outcome: "committed",
      partition: part,
      ...snap(),
      added_data_files: 1,
      removed_data_files: 7,
      violation: true,
    });
  }
  steps.push({ lane: "writer", op: "read", by: "DuckDB", outcome: "ok", partition: part });
  steps.push({ lane: "maintainer", op: "expire", by: engine, outcome: "nothing-to-do" });
  const indexed = steps.map((s, i) => ({ index: i + 1, sim_time_ms: i * 30_000, ...s }));
  return {
    schema_version: VERSION,
    kind: "playback",
    engine,
    engine_version: correct ? "0.0.0-sample" : "4.5.6-sample",
    scenario: "race-the-merge",
    tier: "model",
    seed: 17,
    steps: indexed,
    violation: correct
      ? null
      : {
          invariant: "I5",
          step: 8,
          summary:
            "Sample: 3 rows deleted by the MERGE at step 6 are visible again after the compaction commit.",
          reader: "DuckDB",
          rows: [
            { key: "1842", detail: "resurrected", deleted_at_step: 6, seen_at_step: 8 },
            { key: "1907", detail: "resurrected", deleted_at_step: 6, seen_at_step: 8 },
            { key: "2311", detail: "resurrected", deleted_at_step: 6, seen_at_step: 8 },
          ],
          paths: ["data/ts_day=2026-12-01/00007-sample.parquet"],
        },
  };
}

function requests(class_a, class_b, bytes_read, bytes_written, free_ops = 0) {
  return { class_a, class_b, free_ops, bytes_read, bytes_written };
}

function cost() {
  const price = (id, label, source_url, a, b, storage, verify) => ({
    id,
    label: `${label} ${SAMPLE}`,
    source_url,
    verified_on: "sample",
    verify_before_use: verify,
    class_a_per_million: a,
    class_b_per_million: b,
    storage_per_gb_month: storage,
    free_class_a: 0,
    free_class_b: 0,
    free_storage_gb_month: 0,
  });
  const op = (id, label, opName, scenario, predicted, measured, minimum, payback) => ({
    id,
    label,
    op: opName,
    scenario,
    tier: "engine",
    predicted,
    measured,
    minimum,
    payback_reads: payback,
  });
  return {
    schema_version: VERSION,
    kind: "cost",
    generated_at: GENERATED_AT,
    price_tables: [
      price(
        "r2",
        "Cloudflare R2 Standard",
        "https://developers.cloudflare.com/r2/pricing/",
        4.5,
        0.36,
        0.015,
        false,
      ),
      price("s3", "Amazon S3 Standard", "https://aws.amazon.com/s3/pricing/", 5.0, 0.4, 0.023, true),
    ],
    operations: [
      op(
        "compact-fragment",
        "Compact 288 small files",
        "compact",
        "fragment-and-heal",
        requests(64, 310, 2_310 * MB, 2_290 * MB),
        requests(66, 318, 2_316 * MB, 2_290 * MB),
        requests(40, 296, 2_290 * MB, 2_290 * MB),
        41,
      ),
      op(
        "compact-merge",
        "Compact with dangling deletes",
        "compact",
        "merge-pressure",
        requests(38, 96, 1_120 * MB, 1_050 * MB),
        requests(41, 103, 1_131 * MB, 1_050 * MB),
        requests(24, 60, 1_050 * MB, 1_050 * MB),
        12,
      ),
      op(
        "expire-fragment",
        "Expire 56 snapshots",
        "expire",
        "fragment-and-heal",
        requests(6, 120, 3 * MB, 1 * MB, 344),
        requests(6, 117, 3 * MB, 1 * MB, 344),
        null,
        null,
      ),
      op(
        "orphans-crash",
        "Orphan cleanup after a crash",
        "orphans",
        "crash-mid-rewrite",
        requests(9, 14, 1 * MB, 0, 4),
        requests(11, 14, 1 * MB, 0, 4),
        null,
        null,
      ),
    ],
    coefficients: {
      per_file_open_ms: 11.5,
      per_mb_scan_ms: 2.1,
      fit_r2: 0.97,
      requests_per_file_read: 2,
      requests_per_file_write: 2,
      avg_row_bytes: 220,
      note: "Sample coefficients for interface tests.",
    },
    prediction_error: {
      class_a_median_abs_pct: 4.1,
      class_b_median_abs_pct: 2.6,
      bytes_written_median_abs_pct: 0.0,
    },
  };
}

const MUTANT_ROWS = [
  [
    "B01",
    "skip-delete-validation",
    "Skip validation of new position deletes against the rewrite group",
    ["I5"],
  ],
  [
    "B02",
    "new-sequence-number",
    "Commit replacement files with a new sequence number instead of the starting one",
    ["I5"],
  ],
  ["B03", "ignore-grace-window", "Orphan cleanup ignores the grace window", ["I3", "I4"]],
  ["B04", "main-only-reachability", "Reachable set computed from main only", ["I2", "I3"]],
  [
    "B05",
    "shared-manifest-expiry",
    "Expiry deletes a file still referenced through a shared manifest",
    ["I2", "I3"],
  ],
  ["B06", "reachable-before-listing", "Orphan cleanup computes the reachable set before listing", ["I3"]],
  ["B07", "equality-delete-bound", "Equality-delete applicability uses <= instead of <", ["I1"]],
  ["B08", "position-off-by-one", "Off-by-one when applying positions (1-based)", ["I1"]],
  ["B09", "dropped-last-batch", "Last record batch of a bin dropped on flush", ["I1"]],
  ["B10", "wrong-partition-value", "Rows written under the wrong partition value", ["I1", "I7"]],
  ["B11", "retry-without-validation", "Retry rebuilds manifests without re-running validation", ["I5"]],
  ["B12", "delete-after-ambiguous", "Files deleted after an ambiguous commit that actually landed", ["I3"]],
  ["B13", "lineage-not-preserved", "Row lineage columns not preserved (v3)", ["I6"]],
  ["B14", "planned-summary-counts", "Snapshot summary counts computed from planned files", ["I7"]],
  ["B15", "swallowed-conflict", "Conflict swallowed and reported as success", ["I8"]],
  ["B16", "dangling-removes-live", "Dangling-delete pass removes a delete that still applies", ["I1", "I5"]],
];

function mutants() {
  const rand = prng(16);
  return {
    schema_version: VERSION,
    kind: "mutants",
    generated_at: GENERATED_AT,
    searches_per_mutant: 20,
    budget_steps: 4000,
    mutants: MUTANT_ROWS.map(([id, name, mistake, expected]) => {
      const base = { id, name, mistake: `${mistake}. Sample row.`, expected };
      if (id === "B13") {
        return {
          ...base,
          status: "not_applicable",
          searches: 0,
          detected: 0,
          fired: [],
          median_steps_to_detect: null,
          median_seconds_to_detect: null,
          decision: "Sample decision: format v3 is out of scope for this run.",
          counterexample: null,
        };
      }
      if (id === "B06") {
        return {
          ...base,
          status: "ran",
          searches: 20,
          detected: 0,
          fired: [],
          median_steps_to_detect: null,
          median_seconds_to_detect: null,
          decision: "Sample decision: the race needs a commit during listing; a targeted fault was added.",
          counterexample: null,
        };
      }
      const detected = id === "B14" ? 17 : 20;
      const steps = 6 + Math.floor(rand() * 180);
      return {
        ...base,
        status: "ran",
        searches: 20,
        detected,
        fired: id === "B10" ? ["I1"] : expected,
        median_steps_to_detect: steps,
        median_seconds_to_detect: Math.round(steps * 0.013 * 100) / 100,
        counterexample: `sample: ${steps} steps, seed ${Math.floor(rand() * 1000)}`,
      };
    }),
  };
}

function benchmarks() {
  const stat = (median, spread) => ({ median, min: median - spread, max: median + spread });
  return {
    schema_version: VERSION,
    kind: "benchmarks",
    generated_at: GENERATED_AT,
    machine: { cpu: "sample cpu", cores: 6, memory_gb: 11, disk: "sample disk", os: "sample os" },
    runs: 5,
    results: [
      {
        id: "compact-1gb",
        label: "Compact 1 GB of small files",
        suite: "compaction",
        unit: "s",
        stat: stat(4.9, 0.3),
        floor: stat(3.5, 0.2),
        ratio_to_floor: 1.4,
        target_ratio: 1.5,
        met: true,
        stages: { plan: 0.2, read: 1.6, write: 2.7, commit: 0.4 },
      },
      {
        id: "expire-1k",
        label: "Expire 1,000 snapshots",
        suite: "expiry",
        unit: "s",
        stat: stat(1.8, 0.1),
        floor: null,
        ratio_to_floor: null,
        target_ratio: null,
        met: null,
      },
    ],
    engines: [
      {
        engine: "tidewater",
        status: "ran",
        wall_s: stat(4.9, 0.3),
        data_files_before: 288,
        data_files_after: 22,
        delete_files_before: 15,
        delete_files_after: 0,
        manifests_after: 8,
        class_a: 66,
        class_b: 318,
        dollars_r2: 0.00041,
        bytes_rewritten: 2_290 * MB,
        query_ms_before: stat(840, 40),
        query_ms_after: stat(96, 8),
      },
      { engine: "engine-c", status: "not_run", reason: "Sample: engine not installed on this machine." },
    ],
  };
}

function soak() {
  return {
    schema_version: VERSION,
    kind: "soak",
    generated_at: GENERATED_AT,
    steps: 1_200_000,
    seeds: 3000,
    violations: 0,
    seconds: 1800,
    steps_per_second: 666.7,
    scenarios_per_second_per_core: 0.28,
    workloads: ["microbatch", "merge-heavy", "branching"],
    stopped_by: "steps",
  };
}

function summary() {
  const metric = (id, label, value, unit, source, of) => ({
    id,
    label,
    value,
    unit,
    source,
    ...(of === undefined ? {} : { of }),
  });
  return {
    schema_version: VERSION,
    kind: "summary",
    generated_at: GENERATED_AT,
    tidewater_version: "0.0.0-sample",
    metrics: [
      metric("seeds_explored", "Seeds explored", 3000, "seeds", "soak.json"),
      metric("scenarios_run", "Scenarios run", 7, "scenarios", "matrix.json"),
      metric("engines_tested", "Engines tested", 4, "engines", "matrix.json"),
      metric("mutants_caught", "Mutants caught", 14, "mutants", "mutants.json", 15),
      metric("compaction_vs_floor", "Compaction time against floor", 1.4, "x floor", "benchmarks.json"),
    ],
  };
}

const outDir = new URL("../src/fixtures/", import.meta.url);
const documents = {
  "summary.json": summary(),
  "matrix.json": matrix(),
  "cost.json": cost(),
  "mutants.json": mutants(),
  "benchmarks.json": benchmarks(),
  "soak.json": soak(),
  "scenarios/fragment-and-heal.json": fragmentAndHeal(),
  "scenarios/merge-pressure.json": mergePressure(),
  "scenarios/append-only.json": appendOnly(),
  "playbacks/engine-b--race-the-merge.json": raceTheMerge("engine-b", false),
  "playbacks/tidewater--race-the-merge.json": raceTheMerge("tidewater", true),
};
await mkdir(new URL("scenarios/", outDir), { recursive: true });
await mkdir(new URL("playbacks/", outDir), { recursive: true });
for (const [name, doc] of Object.entries(documents)) {
  await writeFile(new URL(name, outDir), `${JSON.stringify(doc)}\n`);
}
