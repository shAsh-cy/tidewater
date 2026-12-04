import { describe, expect, it } from "vitest";
import { fixture } from "../testing/harness";
import { baselineFrom, daysToMs, measureValue, paybackCurve, requestDollars, whatIf } from "./model";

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

describe("what-if model", () => {
  const baseline = baselineFrom(compact, cost.coefficients);

  it("derives the baseline from the measured compaction", () => {
    expect(baseline).toEqual({ rewrittenBytes: 2290 * MB, filesBefore: 159 });
    expect(baselineFrom(compact, { ...cost.coefficients, requests_per_file_read: 0 }).filesBefore).toBe(1);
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
    const result = whatIf({ rewrittenBytes: 64 * MB, filesBefore: 4 }, 8, 100, cost.coefficients, r2);
    expect(result.filesAfter).toBe(8);
    expect(result).toMatchObject({ savedDollarsPerRead: 0, paybackDays: null, paybackReads: null });
    expect(paybackCurve(result).horizonDays).toBe(30);
  });

  it("handles a zero row size", () => {
    expect(whatIf(baseline, 128, 1, { ...cost.coefficients, avg_row_bytes: 0 }, r2).rowsPerFile).toBe(0);
  });

  it("frames the chart around the payback point", () => {
    const result = whatIf(baseline, 128, 1, cost.coefficients, r2);
    const curve = paybackCurve(result);
    expect(curve.horizonDays).toBeCloseTo((result.paybackDays ?? 0) * 2.5, 9);
    expect(curve.savedAtHorizon).toBeCloseTo(result.compactionDollars * 2.5, 12);
    expect(curve.maxDollars).toBeGreaterThan(curve.savedAtHorizon);
    const quick = paybackCurve(whatIf(baseline, 128, 10000, cost.coefficients, r2));
    expect(quick.horizonDays).toBeCloseTo(1 / 24, 12);
    const never = paybackCurve({ ...result, paybackDays: 1e9 });
    expect(never.horizonDays).toBe(3650);
  });

  it("converts days to milliseconds", () => {
    expect(daysToMs(1.5)).toBe(129_600_000);
  });
});
