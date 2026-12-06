// Benchmark results shown under the cost view: time against the computed floor, and engines compared.
import { Badge, DataTable, type Column } from "../design/components";
import {
  formatBytes,
  formatCount,
  formatDecimal,
  formatDollars,
  formatFixed,
  NOT_AVAILABLE,
  orNotAvailable,
} from "../format/format";
import { groupDigits } from "../format/prose";
import type { BenchResult, Benchmarks, EngineComparison, Stat } from "../generated/report";

function stat(value: Stat | null | undefined, unit: string): string {
  if (!value) return NOT_AVAILABLE;
  // One precision for the three numbers of a cell: whole numbers stay whole, anything else gets two decimals.
  const all = [value.median, value.min, value.max];
  const format = all.every((v) => Number.isInteger(v) || Math.abs(v) >= 100) ? formatDecimal : formatFixed;
  return `${format(value.median)} ${unit} (${format(value.min)} to ${format(value.max)})`;
}

function target(result: BenchResult) {
  if (result.met === null || result.met === undefined) return NOT_AVAILABLE;
  const goal = orNotAvailable(result.target_ratio, (v) => `at most ${formatDecimal(v)} x the floor`);
  return (
    <Badge tone={result.met ? "good" : "critical"}>{result.met ? `met (${goal})` : `missed (${goal})`}</Badge>
  );
}

const RESULT_COLUMNS: readonly Column<BenchResult>[] = [
  { key: "label", header: "Benchmark", rowHeader: true, cell: (r) => groupDigits(r.label) },
  { key: "suite", header: "Suite", detail: true, cell: (r) => r.suite },
  { key: "stat", header: "Median (min to max)", numeric: true, cell: (r) => stat(r.stat, r.unit) },
  {
    key: "floor",
    header: "Floor, median (min to max)",
    numeric: true,
    detail: true,
    cell: (r) => stat(r.floor, r.unit),
  },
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
  { key: "wall", header: "Wall time (min to max)", numeric: true, cell: (e) => stat(e.wall_s, "s") },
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
    detail: true,
    cell: (e) => files(e.delete_files_before, e.delete_files_after),
  },
  {
    key: "requests",
    header: "Requests",
    numeric: true,
    detail: true,
    cell: (e) =>
      e.class_a === undefined || e.class_b === undefined
        ? NOT_AVAILABLE
        : `${formatCount(e.class_a)} Class A, ${formatCount(e.class_b)} Class B`,
  },
  {
    key: "dollars",
    header: "Dollars (R2)",
    cardLabel: "Request dollars (R2 prices)",
    numeric: true,
    cell: (e) => orNotAvailable(e.dollars_r2, formatDollars),
  },
  {
    key: "bytes",
    header: "Rewritten",
    cardLabel: "Bytes rewritten",
    numeric: true,
    detail: true,
    cell: (e) => orNotAvailable(e.bytes_rewritten, formatBytes),
  },
  {
    key: "query",
    header: "Query time",
    cardLabel: "Query time before to after",
    numeric: true,
    detail: true,
    cell: (e) =>
      e.query_ms_before && e.query_ms_after
        ? `${formatDecimal(e.query_ms_before.median)} ms to ${formatDecimal(e.query_ms_after.median)} ms`
        : NOT_AVAILABLE,
  },
];

/** The operating system without its kernel build string: "Linux (WSL2)" or "Linux". */
function osName(os: string): string {
  const name = os.split(" ")[0] ?? os;
  return /WSL2/i.test(os) ? `${name} (WSL2)` : name;
}

/** What a floor is, shown under the section heading in every state. */
export const BENCHMARKS_INTRO =
  "The floor of a benchmark is the least the work can take, measured in the same run on the same inputs: for a rewrite, a plain copy of the same files. A ratio is the median over the median of the floor.";

export function BenchmarksBody({ benchmarks }: { benchmarks: Benchmarks }) {
  const m = benchmarks.machine;
  return (
    <>
      <p className="tw-muted">
        {formatCount(benchmarks.runs)} runs each on {m.cpu}, {formatCount(m.cores)} cores,{" "}
        {formatDecimal(m.memory_gb)} GB memory, {osName(m.os)}.
      </p>
      {benchmarks.results.length > 0 ? (
        <DataTable
          caption="Each benchmark against its floor"
          columns={RESULT_COLUMNS}
          rows={benchmarks.results}
          rowKey={(r) => r.id}
        />
      ) : null}
      {benchmarks.engines.length > 0 ? (
        <DataTable
          caption="The same compaction on each engine. Wall time is the median with its range. Dollars are request dollars at R2 prices. Query time is the median before and after the compaction."
          columns={ENGINE_COLUMNS}
          rows={benchmarks.engines}
          rowKey={(e) => e.engine}
        />
      ) : null}
    </>
  );
}
