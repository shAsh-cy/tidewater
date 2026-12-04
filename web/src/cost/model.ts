// Client-side cost arithmetic: request dollars and the what-if payback model.
// The model is stated in the view next to its result and in docs/adr/0061-web-what-if-model.md.
import type { Cost, CostOperation, PriceTable, Requests } from "../generated/report";
import type { CostMeasure } from "../state/store";

export const TARGET_SIZES_MB: readonly number[] = [8, 16, 32, 64, 128, 256, 512, 1024];
export const READS_PER_DAY: readonly number[] = [1, 2, 5, 10, 20, 50, 100, 200, 500, 1000, 2000, 5000, 10000];

const MB = 1024 * 1024;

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
  /** Input file count, estimated from the measured Class B requests. */
  readonly filesBefore: number;
}

/** Derives the starting table shape from a measured compaction. */
export function baselineFrom(operation: CostOperation, coefficients: Cost["coefficients"]): Baseline {
  const perFile = coefficients.requests_per_file_read;
  const filesBefore = perFile > 0 ? Math.max(1, Math.round(operation.measured.class_b / perFile)) : 1;
  return { rewrittenBytes: operation.measured.bytes_written, filesBefore };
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
    paybackDays: paybackReads === null ? null : paybackReads / readsPerDay,
    paybackReads,
  };
}

export interface Curve {
  /** Days shown on the horizontal axis. */
  readonly horizonDays: number;
  /** Top of the vertical axis in dollars. */
  readonly maxDollars: number;
  /** Cumulative saving at the horizon. */
  readonly savedAtHorizon: number;
}

const MS_PER_DAY = 86_400_000;
const MIN_HORIZON_DAYS = 1 / 24;
const MAX_HORIZON_DAYS = 3650;

/** Axis ranges for the payback chart: two and a half times the payback time, between an hour and ten years. */
export function paybackCurve(result: WhatIf): Curve {
  const horizonDays =
    result.paybackDays === null
      ? 30
      : Math.min(MAX_HORIZON_DAYS, Math.max(MIN_HORIZON_DAYS, result.paybackDays * 2.5));
  const savedAtHorizon = result.savedDollarsPerDay * horizonDays;
  return {
    horizonDays,
    savedAtHorizon,
    maxDollars: Math.max(result.compactionDollars, savedAtHorizon) * 1.08,
  };
}

export function daysToMs(days: number): number {
  return Math.round(days * MS_PER_DAY);
}
