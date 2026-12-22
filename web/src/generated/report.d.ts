/* Generated from src/tidewater/report/schema.json by web/scripts/gen-types.mjs. Do not edit. */

/**
 * Every file under evidence/ is one of these documents. A bundle embeds the others and is what a user may drop onto the web page.
 */
export type TidewaterDocument = Summary | Scenario | Matrix | Playback | Cost | Mutants | Benchmarks | Soak | Bundle;
export type SchemaVersion = "1.0";
export type Tier = "model" | "engine";
/**
 * One data file as a tuple: [id, bytes, rows, deleted_rows, delete_files].
 *
 * @minItems 5
 * @maxItems 5
 */
export type FileBox = [number, number, number, number, number];
export type InvariantId = "I1" | "I2" | "I3" | "I4" | "I5" | "I6" | "I7" | "I8" | "I9" | "reader-disagreement";

export interface Summary {
  schema_version: SchemaVersion;
  kind: "summary";
  generated_at: string;
  tidewater_version?: string;
  metrics: Metric[];
}
export interface Metric {
  id: string;
  label: string;
  value: number | null;
  /**
   * Denominator when the metric is a count out of a total.
   */
  of?: number | null;
  unit: string;
  /**
   * Path of the generated file the value comes from, relative to evidence/.
   */
  source: string;
}
export interface Scenario {
  schema_version: SchemaVersion;
  kind: "scenario";
  name: string;
  title: string;
  description?: string;
  engine: string;
  tier: Tier;
  target_file_size_bytes: number;
  focus_partition?: string | null;
  frames: Frame[];
}
/**
 * Table state after a step that changed it.
 */
export interface Frame {
  step: Step;
  partitions: PartitionState[];
  totals: Totals;
}
/**
 * One step of a scenario. Narration is generated from these fields, never stored as prose.
 */
export interface Step {
  index: number;
  lane: "writer" | "maintainer" | "storage";
  op:
    | "append"
    | "delete"
    | "upsert"
    | "merge"
    | "compact"
    | "expire"
    | "orphans"
    | "dangling"
    | "crash"
    | "ambiguous-commit"
    | "conflict"
    | "store-fault"
    | "advance-clock"
    | "tag"
    | "branch"
    | "read"
    | "move-ref"
    | "drop-ref"
    | "rollback"
    | "plant"
    | "neighbour"
    | "hostile";
  /**
   * Engine or writer name, for example DuckDB or tidewater.
   */
  by: string;
  /**
   * Maintenance phase when the step is one phase of a run.
   */
  phase?: string | null;
  /**
   * committed, nothing-to-do, conflict, validation, refused, safety-abort, unsupported, failed, crashed or ok.
   */
  outcome: string;
  reason?: string;
  partition?: string | null;
  /**
   * Decimal string; snapshot ids do not fit a JavaScript number.
   */
  snapshot_id?: string | null;
  /**
   * Ordinal of the snapshot within the scenario, starting at 1.
   */
  snapshot_seq?: number | null;
  sim_time_ms?: number;
  added_data_files?: number;
  added_delete_files?: number;
  removed_data_files?: number;
  removed_delete_files?: number;
  deleted_objects?: number;
  /**
   * For advance-clock: how far the clock moved.
   */
  amount_ms?: number;
  violation?: boolean;
}
export interface PartitionState {
  partition: string;
  files: FileBox[];
}
export interface Totals {
  data_files: number;
  delete_files: number;
  manifests: number;
  bytes: number;
  /**
   * Cumulative Class A requests of the maintenance engine so far. Writer requests are not metered.
   */
  class_a: number;
  /**
   * Cumulative Class B requests of the maintenance engine so far. Writer requests are not metered.
   */
  class_b: number;
  free_ops: number;
}
export interface Matrix {
  schema_version: SchemaVersion;
  kind: "matrix";
  generated_at?: string;
  engines: EngineInfo[];
  scenarios: {
    name: string;
    title: string;
    description?: string;
  }[];
  cells: Cell[];
}
export interface EngineInfo {
  name: string;
  version: string;
  note?: string;
}
export interface Cell {
  engine: string;
  scenario: string;
  tier: Tier;
  /**
   * observed: a violation that did not repeat; its playback is kept. not_exercised: no violation, but the scenario's declared subject did not occur. Neither is a pass.
   */
  status: "pass" | "finding" | "observed" | "not_exercised" | "unsupported" | "not_run";
  reason: string;
  invariant?: InvariantId | null;
  /**
   * On a finding or an observed violation. A pending cell holds its engine, scenario, tier and status only.
   */
  disclosure?: "public" | "pending";
  /**
   * For findings: pending report, reported, fixed.
   */
  finding_status?: string | null;
  seeds?: number;
  /**
   * File name under evidence/playbacks/ without extension.
   */
  playback?: string | null;
  /**
   * What the scenario exists to test for this cell.
   */
  subject?: string;
  /**
   * Parts of the subject that did not occur.
   */
  missing?: string[];
  /**
   * For scenarios that run their faults separately: one entry per fault.
   */
  faults?: {
    fault: string;
    /**
     * What the REST specification lets a client conclude from this answer to a commit.
     */
    meaning: "unknown" | "failure";
    fired: boolean;
    /**
     * Runs of this fault that ended with a violation.
     */
    violated: number;
    runs?: number;
    invariant?: InvariantId | null;
  }[];
}
export interface Playback {
  schema_version: SchemaVersion;
  kind: "playback";
  engine: string;
  engine_version?: string;
  scenario: string;
  tier: Tier;
  seed?: number;
  steps: Step[];
  /**
   * On a playback with a violation. A pending one is not published.
   */
  disclosure?: "public" | "pending";
  violation: Violation | null;
}
export interface Violation {
  invariant: InvariantId;
  step: number;
  summary: string;
  reader?: string | null;
  rows: AffectedRow[];
  paths?: string[];
}
export interface AffectedRow {
  key: string;
  detail: "resurrected" | "missing" | "unexpected" | "changed";
  deleted_at_step?: number | null;
  seen_at_step?: number | null;
}
export interface Cost {
  schema_version: SchemaVersion;
  kind: "cost";
  generated_at?: string;
  price_tables: PriceTable[];
  operations: CostOperation[];
  /**
   * Published coefficients of the cost model, used by the what-if panel.
   */
  coefficients: {
    per_file_open_ms: number;
    per_mb_scan_ms: number;
    fit_r2: number;
    /**
     * Class B requests a reader issues per data file scanned.
     */
    requests_per_file_read: number;
    /**
     * Class A requests to write one file.
     */
    requests_per_file_write: number;
    avg_row_bytes: number;
    note?: string;
  };
  prediction_error?: {
    class_a_median_abs_pct?: number;
    class_b_median_abs_pct?: number;
    bytes_written_median_abs_pct?: number;
  };
}
export interface PriceTable {
  id: string;
  label: string;
  source_url: string;
  verified_on: string;
  verify_before_use: boolean;
  class_a_per_million: number;
  class_b_per_million: number;
  storage_per_gb_month: number;
  free_class_a: number;
  free_class_b: number;
  free_storage_gb_month: number;
}
export interface CostOperation {
  id: string;
  label: string;
  op: string;
  scenario: string;
  tier?: Tier;
  predicted: Requests;
  measured: Requests;
  /**
   * Computed minimum requests for the operation.
   */
  minimum?: Requests | null;
  payback_reads?: number | null;
}
export interface Requests {
  class_a: number;
  class_b: number;
  free_ops: number;
  bytes_read: number;
  bytes_written: number;
}
export interface Mutants {
  schema_version: SchemaVersion;
  kind: "mutants";
  generated_at?: string;
  searches_per_mutant: number;
  budget_steps: number;
  control?: {
    searches: number;
    violations: number;
    /**
     * Per maintenance operation in the control searches: finished runs and runs that had work.
     */
    work: {
      op: string;
      runs: number;
      with_work: number;
    }[];
  };
  mutants: Mutant[];
}
export interface Mutant {
  id: string;
  name: string;
  mistake: string;
  expected: InvariantId[];
  status: "ran" | "not_applicable";
  searches: number;
  detected: number;
  /**
   * Every invariant that fired in the detecting searches, most frequent first.
   */
  fired: InvariantId[];
  /**
   * Searches with a violation that is not a detection: no expected invariant fired, or not at a maintenance step.
   */
  other?: number;
  other_fired?: InvariantId[];
  /**
   * Detecting searches below which the run exits non-zero.
   */
  required?: number;
  results?: {
    seed: number;
    counted: "detected" | "other" | "clean";
    invariants: InvariantId[];
    lane?: string | null;
    op?: string | null;
    steps: number;
  }[];
  median_steps_to_detect?: number | null;
  median_seconds_to_detect?: number | null;
  /**
   * For misses and not-applicable mutants: the recorded decision.
   */
  decision?: string;
  counterexample?: string | null;
}
export interface Benchmarks {
  schema_version: SchemaVersion;
  kind: "benchmarks";
  generated_at?: string;
  machine: {
    cpu: string;
    cores: number;
    memory_gb: number;
    disk: string;
    os: string;
  };
  runs: number;
  results: BenchResult[];
  engines: EngineComparison[];
}
export interface BenchResult {
  id: string;
  label: string;
  suite: string;
  unit: string;
  stat: Stat;
  floor?: Stat | null;
  ratio_to_floor?: number | null;
  target_ratio?: number | null;
  met?: boolean | null;
  /**
   * Median seconds by stage.
   */
  stages?: {
    [k: string]: number;
  };
}
export interface Stat {
  median: number;
  min: number;
  max: number;
}
export interface EngineComparison {
  engine: string;
  status: "ran" | "not_run" | "failed";
  reason?: string;
  wall_s?: Stat;
  data_files_before?: number;
  data_files_after?: number;
  delete_files_before?: number;
  delete_files_after?: number;
  manifests_after?: number;
  class_a?: number;
  class_b?: number;
  dollars_r2?: number;
  bytes_rewritten?: number;
  query_ms_before?: Stat;
  query_ms_after?: Stat;
}
export interface Soak {
  schema_version: SchemaVersion;
  kind: "soak";
  generated_at?: string;
  steps: number;
  seeds: number;
  violations: number;
  seconds: number;
  steps_per_second: number;
  scenarios_per_second_per_core?: number;
  workloads?: string[];
  /**
   * steps, time, memory or interrupted.
   */
  stopped_by?: string;
}
export interface Bundle {
  schema_version: SchemaVersion;
  kind: "bundle";
  summary: Summary;
  scenarios?: Scenario[];
  matrix?: Matrix;
  playbacks?: Playback[];
  cost?: Cost;
  mutants?: Mutants;
  benchmarks?: Benchmarks;
  soak?: Soak;
}
