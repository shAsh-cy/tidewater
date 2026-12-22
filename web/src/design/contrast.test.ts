// Runs the contrast script as part of the unit tests, so the gate fails on any color pair that
// misses its bound, in either theme and under either simulated color-vision deficiency.
import { describe, expect, it } from "vitest";
import { distance, runChecks, table } from "../../scripts/check-contrast.ts";

const checks = runChecks();

describe.each(["light", "dark"] as const)("%s theme", (theme) => {
  it.each(checks.filter((c) => c.theme === theme).map((c) => [`${c.group}: ${c.name}`, c] as const))(
    "%s",
    (_, check) => {
      expect(
        `${check.actual.toFixed(2)} ${check.pass ? "passes" : "fails"} at least ${check.bound.toFixed(2)}`,
      ).toContain("passes");
    },
  );
});

it("measures color distance and simulates the two deficiencies", () => {
  expect(distance("#336699", "#336699")).toBe(0);
  expect(distance("#000000", "#ffffff")).toBeCloseTo(100, 0);
  // A red and an olive are further apart for full color vision than for either kind of dichromat.
  const full = distance("#c00000", "#6a7a00");
  expect(distance("#c00000", "#6a7a00", "deuteranopia")).toBeLessThan(full);
  expect(distance("#c00000", "#6a7a00", "protanopia")).toBeLessThan(full);
});

it("prints one table row per check and marks a failure", () => {
  const first = checks[0];
  if (!first) throw new Error("no checks");
  const text = table([first, { ...first, pass: false }]);
  expect(text.split("\n")).toHaveLength(4);
  expect(text).toContain("| pass |");
  expect(text).toContain("| FAIL |");
});
