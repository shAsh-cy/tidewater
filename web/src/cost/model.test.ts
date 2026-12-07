import { describe, expect, it } from "vitest";
import { formatDuration, predictionError } from "../format/format";
import { fixture, published } from "../testing/harness";
import {
  baselineFrom,
  daysToMs,
  fullReads,
  measureValue,
  paybackCurve,
  paybackHeadline,
  READS_PER_DAY,
  readIntervalMs,
  requestDollars,
  roundUp,
  TARGET_SIZES_MB,
  whatIf,
} from "./model";

const cost = fixture("cost.json", "cost");
const [r2, s3] = cost.price_tables;
const compact = cost.operations[0];
if (!r2 || !s3 || !compact) throw new Error("the cost fixture changed shape");
const MB = 1024 * 1024;

describe("request dollars", () => {
  it("prices requests per million", () => {
    expect(requestDollars({ class_a: 1_000_000, class_b: 2_000_000 }, r2)).toBeCloseTo(4.5 + 0.72, 10);
    expect(requestDollars({ class_a: 0, class_b: 0 }, s3)).toBe(0);
  });

  it("reads each measure", () => {
    expect(measureValue(compact.measured, "class_a", r2)).toBe(66);
    expect(measureValue(compact.measured, "class_b", r2)).toBe(318);
    expect(measureValue(compact.measured, "bytes_written", r2)).toBe(2290 * MB);
    expect(measureValue(compact.measured, "dollars", r2)).toBeCloseTo((66 * 4.5 + 318 * 0.36) / 1e6, 12);
  });
});

describe("prediction error", () => {
  it("is the definition whose medians the sample report publishes", () => {
    const median = (values: number[]) => {
      const sorted = [...values].sort((a, b) => a - b);
      const mid = sorted.length / 2;
      return ((sorted[Math.floor(mid - 0.5)] ?? 0) + (sorted[Math.ceil(mid - 0.5)] ?? 0)) / 2;
    };
    const errors = (key: "class_a" | "class_b" | "bytes_written") =>
      cost.operations.map((o) => Math.abs(predictionError(o.predicted[key], o.measured[key]) ?? 0));
    expect(median(errors("class_a"))).toBeCloseTo(cost.prediction_error?.class_a_median_abs_pct ?? -1, 1);
    expect(median(errors("class_b"))).toBeCloseTo(cost.prediction_error?.class_b_median_abs_pct ?? -1, 1);
    expect(median(errors("bytes_written"))).toBeCloseTo(
      cost.prediction_error?.bytes_written_median_abs_pct ?? -1,
      1,
    );
  });
});

describe("what-if model", () => {
  const baseline = baselineFrom(compact, cost.coefficients);

  it("derives the baseline from the measured compaction", () => {
    expect(baseline).toEqual({
      rewrittenBytes: 2290 * MB,
      filesBefore: 159,
      source: "estimated",
      recordedFilesAfter: null,
    });
    expect(baselineFrom(compact, { ...cost.coefficients, requests_per_file_read: 0 }).filesBefore).toBe(1);
  });

  it("uses the file counts the engine comparison records for the same run", () => {
    const benchmarks = fixture("benchmarks.json", "benchmarks");
    expect(baselineFrom(compact, cost.coefficients, benchmarks)).toEqual({
      rewrittenBytes: 2290 * MB,
      filesBefore: 288,
      source: "recorded",
      recordedFilesAfter: 22,
    });
    // A row is the same run only when both its bytes and its Class B requests match.
    const otherBytes = { ...compact, measured: { ...compact.measured, bytes_written: 5 } };
    expect(baselineFrom(otherBytes, cost.coefficients, benchmarks).source).toBe("estimated");
    const otherReads = { ...compact, measured: { ...compact.measured, class_b: 5 } };
    expect(baselineFrom(otherReads, cost.coefficients, benchmarks).source).toBe("estimated");
    const noCounts = {
      ...benchmarks,
      engines: benchmarks.engines.map((e) => ({ ...e, status: "not_run" as const })),
    };
    expect(baselineFrom(compact, cost.coefficients, noCounts).source).toBe("estimated");
  });

  it("computes cost, saving and payback by hand-checked arithmetic", () => {
    const result = whatIf(baseline, 128, 100, cost.coefficients, r2);
    // 2290 MiB / 128 MiB rounds up to 18 files; 141 fewer files to open per read.
    expect(result.filesAfter).toBe(18);
    expect(result.compactionDollars).toBeCloseTo((18 * 2 * 4.5 + 159 * 2 * 0.36) / 1e6, 12);
    expect(result.savedDollarsPerRead).toBeCloseTo((141 * 2 * 0.36) / 1e6, 12);
    expect(result.savedDollarsPerDay).toBeCloseTo(result.savedDollarsPerRead * 100, 12);
    expect(result.savedMsPerRead).toBeCloseTo(141 * 11.5, 9);
    expect(result.paybackReads).toBeCloseTo(result.compactionDollars / result.savedDollarsPerRead, 9);
    expect(result.paybackDays).toBeCloseTo((result.paybackReads ?? 0) / 100, 12);
    expect(result.rowsPerFile).toBeCloseTo((128 * MB) / 220, 6);
  });

  it("pays back sooner with more reads per day", () => {
    const slow = whatIf(baseline, 128, 10, cost.coefficients, r2);
    const fast = whatIf(baseline, 128, 1000, cost.coefficients, r2);
    expect(fast.paybackDays).toBeLessThan(slow.paybackDays ?? 0);
    expect(fast.paybackReads).toBeCloseTo(slow.paybackReads ?? 0, 9);
  });

  it("never pays back when the target does not reduce the file count", () => {
    const result = whatIf(
      { rewrittenBytes: 64 * MB, filesBefore: 4, source: "estimated", recordedFilesAfter: null },
      8,
      100,
      cost.coefficients,
      r2,
    );
    expect(result.filesAfter).toBe(8);
    expect(result).toMatchObject({ savedDollarsPerRead: 0, paybackDays: null, paybackReads: null });
    expect(paybackCurve(result).horizonDays).toBe(30);
  });

  it("handles a zero row size", () => {
    expect(whatIf(baseline, 128, 1, { ...cost.coefficients, avg_row_bytes: 0 }, r2).rowsPerFile).toBe(0);
  });

  it("frames the chart with a round horizon at least twice the payback time", () => {
    const result = whatIf(baseline, 128, 1, cost.coefficients, r2);
    const curve = paybackCurve(result);
    const payback = result.paybackDays ?? 0;
    expect(payback).toBeGreaterThan(2);
    expect(payback).toBeLessThan(5);
    expect(curve.horizonDays).toBe(10);
    expect(curve.savedAtHorizon).toBeCloseTo(result.savedDollarsPerDay * 10, 12);
    expect(curve.maxDollars).toBeGreaterThan(curve.savedAtHorizon);
    const at = (paybackDays: number) => paybackCurve({ ...result, paybackDays }).horizonDays;
    expect(at(1 / 1440)).toBeCloseTo(2 / 1440, 12);
    expect(at(0.5)).toBe(1);
    expect(at(0.51)).toBe(2);
    expect(at(40)).toBe(120);
    expect(at(1e9)).toBe(3650);
  });

  it("rounds the dollar axis up to a value whose half is round too", () => {
    expect(roundUp(0)).toBe(0);
    expect(roundUp(0.00087)).toBeCloseTo(0.001, 12);
    expect(roundUp(1.5)).toBe(2);
    expect(roundUp(3)).toBe(4);
    expect(roundUp(4.5)).toBe(5);
    expect(roundUp(7)).toBe(10);
  });

  it("converts days to milliseconds", () => {
    expect(daysToMs(1.5)).toBe(129_600_000);
  });
});

describe("payback headline", () => {
  /** Every setting of the panel for every compaction of a cost document and every price table. */
  const settings = (document: typeof cost, benchmarks: ReturnType<typeof fixture<"benchmarks">>) =>
    document.operations
      .filter((operation) => operation.op === "compact")
      .flatMap((operation) =>
        document.price_tables.flatMap((table) =>
          TARGET_SIZES_MB.flatMap((targetMb) =>
            READS_PER_DAY.map((readsPerDay) => ({
              readsPerDay,
              result: whatIf(
                baselineFrom(operation, document.coefficients, benchmarks),
                targetMb,
                readsPerDay,
                document.coefficients,
                table,
              ),
            })),
          ),
        ),
      );

  const documents = [
    [
      "the published coefficients",
      published("cost.json", "cost"),
      published("benchmarks.json", "benchmarks"),
    ],
    ["the sample", cost, fixture("benchmarks.json", "benchmarks")],
  ] as const;

  it.each(documents)(
    "states a time that is the read count times the interval, for %s",
    (_name, doc, bench) => {
      const cases = settings(doc, bench).filter((c) => c.result.paybackReads !== null);
      expect(cases.length).toBeGreaterThan(50);
      for (const { readsPerDay, result } of cases) {
        const reads = result.paybackReads ?? 0;
        const ms = reads * readIntervalMs(readsPerDay);
        expect(Math.abs(daysToMs(result.paybackDays ?? 0) - ms)).toBeLessThanOrEqual(1);
        const headline = paybackHeadline(result, readsPerDay);
        // The read count of the sentence is the exact one, to two decimals, never rounded up.
        const stated = Number(/^after ([\d,.]+) full reads?/.exec(headline)?.[1]?.replace(/,/g, ""));
        expect(Math.abs(stated - reads), headline).toBeLessThanOrEqual(0.005 + 1e-9);
        expect(headline, headline).toContain(`which is ${formatDuration(ms)} at `);
        // The time of the sentence is within one hundredth of a read of the stated count.
        expect(Math.abs(stated * readIntervalMs(readsPerDay) - ms)).toBeLessThanOrEqual(
          0.0051 * readIntervalMs(readsPerDay),
        );
      }
    },
  );

  it("names the read that completes the payback only when it falls between two reads", () => {
    const result = whatIf(baselineFrom(compact, cost.coefficients), 128, 100, cost.coefficients, r2);
    expect(paybackHeadline({ ...result, paybackReads: 1.04 }, 100)).toBe(
      "after 1.04 full reads (the 2nd read completes it), which is 14 min 58 s at 100 reads per day",
    );
    expect(paybackHeadline({ ...result, paybackReads: 2 }, 1)).toBe(
      "after 2 full reads, which is 2 d at 1 read per day",
    );
    expect(paybackHeadline({ ...result, paybackReads: 1 }, 24)).toBe(
      "after 1 full read, which is 1 h at 24 reads per day",
    );
    expect(paybackHeadline({ ...result, paybackReads: null }, 24)).toBe(
      "never: this target does not reduce the file count",
    );
    expect(fullReads(3875.5)).toBe("3,875.50 full reads");
    expect(fullReads(41)).toBe("41 full reads");
  });
});
