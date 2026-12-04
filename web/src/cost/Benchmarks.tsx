// Benchmark results shown under the cost view: time against the computed floor, and engines compared.
import { Badge, DataTable, type Column } from "../design/components";
import {
  formatBytes,
  formatCount,
  formatDecimal,
  formatDollars,
  NOT_AVAILABLE,
  orNotAvailable,
} from "../format/format";
import type { BenchResult, Benchmarks, EngineComparison, Stat } from "../generated/report";

function stat(value: Stat | null | undefined, unit: string): string {
  if (!value) return NOT_AVAILABLE;
  return `${formatDecimal(value.median)} ${unit} (${formatDecimal(value.min)} to ${formatDecimal(value.max)})`;
}

function target(result: BenchResult) {
  if (result.met === null || result.met === undefined) return NOT_AVAILABLE;
  const goal = orNotAvailable(result.target_ratio, (v) => `${formatDecimal(v)} x floor`);
  return (
    <Badge tone={result.met ? "good" : "critical"}>{result.met ? `met (${goal})` : `missed (${goal})`}</Badge>
  );
}

const RESULT_COLUMNS: readonly Column<BenchResult>[] = [
  { key: "label", header: "Benchmark", rowHeader: true, cell: (r) => r.label },
  { key: "suite", header: "Suite", cell: (r) => r.suite },
  { key: "stat", header: "Median (min to max)", numeric: true, cell: (r) => stat(r.stat, r.unit) },
  { key: "floor", header: "Floor, median (min to max)", numeric: true, cell: (r) => stat(r.floor, r.unit) },
  {
    key: "ratio",
    header: "Ratio to floor",
    numeric: true,
    cell: (r) => orNotAvailable(r.ratio_to_floor, (v) => `${formatDecimal(v)} x`),
  },
  { key: "met", header: "Target", cell: target },
];

function files(before: number | undefined, after: number | undefined): string {
  if (before === undefined || after === undefined) return NOT_AVAILABLE;
  return `${formatCount(before)} to ${formatCount(after)} files`;
}

const ENGINE_COLUMNS: readonly Column<EngineComparison>[] = [
  { key: "engine", header: "Engine", rowHeader: true, cell: (e) => e.engine },
  {
    key: "status",
    header: "Status",
    cell: (e) =>
      e.status === "ran" ? (
        <Badge tone="good">ran</Badge>
      ) : (
        `${e.status.replace("_", " ")}: ${e.reason ?? "no reason recorded"}`
      ),
  },
  { key: "wall", header: "Wall time, median (min to max)", numeric: true, cell: (e) => stat(e.wall_s, "s") },
  {
    key: "data",
    header: "Data files",
    numeric: true,
    cell: (e) => files(e.data_files_before, e.data_files_after),
  },
  {
    key: "deletes",
    header: "Delete files",
    numeric: true,
    cell: (e) => files(e.delete_files_before, e.delete_files_after),
  },
  {
    key: "requests",
    header: "Requests (Class A, Class B)",
    numeric: true,
    cell: (e) =>
      e.class_a === undefined || e.class_b === undefined
        ? NOT_AVAILABLE
        : `${formatCount(e.class_a)} A, ${formatCount(e.class_b)} B`,
  },
  {
    key: "dollars",
    header: "R2 request dollars",
    numeric: true,
    cell: (e) => orNotAvailable(e.dollars_r2, formatDollars),
  },
  {
    key: "bytes",
    header: "Bytes rewritten",
    numeric: true,
    cell: (e) => orNotAvailable(e.bytes_rewritten, formatBytes),
  },
  {
    key: "query",
    header: "Query time before to after",
    numeric: true,
    cell: (e) =>
      e.query_ms_before && e.query_ms_after
        ? `${formatDecimal(e.query_ms_before.median)} ms to ${formatDecimal(e.query_ms_after.median)} ms`
        : NOT_AVAILABLE,
  },
];

export function BenchmarksSection({ benchmarks }: { benchmarks: Benchmarks }) {
  const m = benchmarks.machine;
  return (
    <section className="bench" aria-labelledby="bench-title">
      <h3 id="bench-title">Benchmarks</h3>
      <p className="tw-muted">
        {formatCount(benchmarks.runs)} runs each on {m.cpu}, {formatCount(m.cores)} cores,{" "}
        {formatDecimal(m.memory_gb)} GB memory, {m.disk}, {m.os}.
      </p>
      {benchmarks.results.length > 0 ? (
        <DataTable
          caption="Time against the computed floor"
          columns={RESULT_COLUMNS}
          rows={benchmarks.results}
          rowKey={(r) => r.id}
        />
      ) : null}
      {benchmarks.engines.length > 0 ? (
        <DataTable
          caption="The same compaction on each engine"
          columns={ENGINE_COLUMNS}
          rows={benchmarks.engines}
          rowKey={(e) => e.engine}
        />
      ) : null}
    </section>
  );
}
