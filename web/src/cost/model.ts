// Client-side cost arithmetic: request dollars and the what-if payback model.
// The model is stated in the view next to its result and in docs/adr/0061-web-what-if-model.md.
import type { Benchmarks, Cost, CostOperation, PriceTable, Requests } from "../generated/report";
import { formatCount, formatDuration, formatFixed, ordinal, plural } from "../format/format";
import type { CostMeasure } from "../state/store";

export const TARGET_SIZES_MB: readonly number[] = [8, 16, 32, 64, 128, 256, 512, 1024];
export const READS_PER_DAY: readonly number[] = [1, 2, 5, 10, 20, 50, 100, 200, 500, 1000, 2000, 5000, 10000];

const MB = 1024 * 1024;
const MS_PER_DAY = 86_400_000;

/** Dollars for the requests alone, before any free allowance of the price table. */
export function requestDollars(requests: Pick<Requests, "class_a" | "class_b">, table: PriceTable): number {
  return (
    (requests.class_a * table.class_a_per_million + requests.class_b * table.class_b_per_million) / 1_000_000
  );
}

export function measureValue(requests: Requests, measure: CostMeasure, table: PriceTable): number {
  return measure === "dollars" ? requestDollars(requests, table) : requests[measure];
}

export interface Baseline {
  /** Bytes the measured compaction rewrote. */
  readonly rewrittenBytes: number;
  readonly filesBefore: number;
  /**
   * Where filesBefore comes from: recorded in the engine comparison of the benchmarks document
   * for this same run, or estimated from the measured Class B requests.
   */
  readonly source: "recorded" | "estimated";
  /** Output file count of the run as it happened, when the engine comparison records it. */
  readonly recordedFilesAfter: number | null;
}

/**
 * Derives the starting table shape from a measured compaction. The cost document does not carry
 * file counts. The engine comparison does, and a row of it is the same run as the operation when
 * its rewritten bytes and its Class B requests both equal the measured ones; then its counts are
 * used. Otherwise the count is estimated from the Class B requests.
 */
export function baselineFrom(
  operation: CostOperation,
  coefficients: Cost["coefficients"],
  benchmarks: Benchmarks | null = null,
): Baseline {
  const rewrittenBytes = operation.measured.bytes_written;
  const sameRun = benchmarks?.engines.find(
    (e) =>
      e.status === "ran" &&
      e.data_files_before !== undefined &&
      e.bytes_rewritten === rewrittenBytes &&
      e.class_b === operation.measured.class_b,
  );
  if (sameRun?.data_files_before !== undefined) {
    return {
      rewrittenBytes,
      filesBefore: sameRun.data_files_before,
      source: "recorded",
      recordedFilesAfter: sameRun.data_files_after ?? null,
    };
  }
  const perFile = coefficients.requests_per_file_read;
  const filesBefore = perFile > 0 ? Math.max(1, Math.round(operation.measured.class_b / perFile)) : 1;
  return { rewrittenBytes, filesBefore, source: "estimated", recordedFilesAfter: null };
}

export interface WhatIf {
  readonly filesBefore: number;
  readonly filesAfter: number;
  readonly rowsPerFile: number;
  /** One-time request dollars to rewrite the data at the chosen target size. */
  readonly compactionDollars: number;
  readonly savedDollarsPerRead: number;
  readonly savedDollarsPerDay: number;
  readonly savedMsPerRead: number;
  /** Null when the target size does not reduce the file count, so the rewrite never pays back. */
  readonly paybackDays: number | null;
  readonly paybackReads: number | null;
}

export function whatIf(
  baseline: Baseline,
  targetMb: number,
  readsPerDay: number,
  coefficients: Cost["coefficients"],
  table: PriceTable,
): WhatIf {
  const targetBytes = targetMb * MB;
  const filesAfter = Math.max(1, Math.ceil(baseline.rewrittenBytes / targetBytes));
  const fewer = Math.max(0, baseline.filesBefore - filesAfter);
  const compactionDollars = requestDollars(
    {
      class_a: filesAfter * coefficients.requests_per_file_write,
      class_b: baseline.filesBefore * coefficients.requests_per_file_read,
    },
    table,
  );
  const savedDollarsPerRead = requestDollars(
    { class_a: 0, class_b: fewer * coefficients.requests_per_file_read },
    table,
  );
  const paybackReads = savedDollarsPerRead > 0 ? compactionDollars / savedDollarsPerRead : null;
  return {
    filesBefore: baseline.filesBefore,
    filesAfter,
    rowsPerFile: coefficients.avg_row_bytes > 0 ? targetBytes / coefficients.avg_row_bytes : 0,
    compactionDollars,
    savedDollarsPerRead,
    savedDollarsPerDay: savedDollarsPerRead * readsPerDay,
    savedMsPerRead: fewer * coefficients.per_file_open_ms,
    paybackDays: paybackReads === null ? null : (paybackReads * readIntervalMs(readsPerDay)) / MS_PER_DAY,
    paybackReads,
  };
}

/** Time between two reads when they are spread evenly over the day. */
export function readIntervalMs(readsPerDay: number): number {
  return MS_PER_DAY / readsPerDay;
}

/**
 * The break-even as a read count, exact to two decimals: "1.04 full reads", or "2 full reads"
 * when it is a whole number. Never rounded up, so the time beside it is the same quantity.
 */
export function fullReads(reads: number): string {
  const hundredths = Math.round(reads * 100);
  if (hundredths % 100 === 0) return plural(hundredths / 100, "full read");
  return `${formatFixed(hundredths / 100)} full reads`;
}

/**
 * The payback headline. The read count and the time are one quantity in two units: the time is
 * the exact read count times the interval between reads. The first whole read that covers the
 * cost is named beside it when the break-even falls between two reads.
 */
export function paybackHeadline(result: WhatIf, readsPerDay: number): string {
  if (result.paybackReads === null) return "never: this target does not reduce the file count";
  const reads = result.paybackReads;
  const whole = Math.round(reads * 100) % 100 === 0;
  const completes = whole ? "" : ` (the ${ordinal(Math.ceil(reads))} read completes it)`;
  const time = formatDuration(reads * readIntervalMs(readsPerDay));
  const rate = `${formatCount(readsPerDay)} ${readsPerDay === 1 ? "read" : "reads"} per day`;
  return `after ${fullReads(reads)}${completes}, which is ${time} at ${rate}`;
}

export interface Curve {
  /** Days shown on the horizontal axis. */
  readonly horizonDays: number;
  /** Top of the vertical axis in dollars. */
  readonly maxDollars: number;
  /** Cumulative saving at the horizon. */
  readonly savedAtHorizon: number;
}

const MINUTE = 1 / 1440;
const HOUR = 1 / 24;

/** Horizons the chart may use, in days, chosen so the middle tick is a round duration too. */
const HORIZONS_DAYS: readonly number[] = [
  ...[2, 4, 10, 20, 30].map((m) => m * MINUTE),
  ...[1, 2, 4, 6, 12].map((h) => h * HOUR),
  ...[1, 2, 4, 10, 20, 30, 60, 120, 180, 360, 730, 1460, 3650],
];

/** The next value of the form 1, 2, 4 or 5 times a power of ten, so half of it is round too. */
export function roundUp(value: number): number {
  if (value <= 0) return 0;
  const power = 10 ** Math.floor(Math.log10(value));
  const step = [1, 2, 4, 5, 10].find((m) => m * power >= value) ?? 10;
  return step * power;
}

/**
 * Axis ranges for the payback chart. The horizon is the first round duration that is at least
 * twice the payback time, so the crossing sits in the left half and every tick is a round value.
 */
export function paybackCurve(result: WhatIf): Curve {
  const wanted = result.paybackDays === null ? 30 : result.paybackDays * 2;
  const horizonDays = HORIZONS_DAYS.find((d) => d >= wanted) ?? HORIZONS_DAYS.at(-1) ?? 3650;
  const savedAtHorizon = result.savedDollarsPerDay * horizonDays;
  return {
    horizonDays,
    savedAtHorizon,
    maxDollars: roundUp(Math.max(result.compactionDollars, savedAtHorizon) * 1.02),
  };
}

export function daysToMs(days: number): number {
  return Math.round(days * MS_PER_DAY);
}
