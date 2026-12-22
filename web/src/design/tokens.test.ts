import { globSync, readFileSync } from "node:fs";
import { expect, it } from "vitest";
import { applyTheme, contrast, palettes } from "./tokens";

// Every color pair of both themes is checked in contrast.test.ts, which runs scripts/check-contrast.ts.

it("computes known contrast ratios", () => {
  expect(contrast("#000000", "#ffffff")).toBeCloseTo(21, 5);
  expect(contrast("#ffffff", "#ffffff")).toBe(1);
});

it("writes the theme as custom properties", () => {
  const root = document.createElement("div");
  applyTheme(root, "dark");
  expect(root.dataset.theme).toBe("dark");
  expect(root.style.getPropertyValue("--tw-text-muted")).toBe(palettes.dark.textMuted);
});

it("defines every token that a style sheet uses", () => {
  const files = globSync("src/**/*.css");
  const styles = files.map((file) => readFileSync(file, "utf8")).join("\n");
  const root = document.createElement("div");
  applyTheme(root, "light");
  const defined = new Set([...root.style, ...(styles.match(/--tw-[\w-]+(?=:)/g) ?? [])]);
  const used = new Set(styles.match(/(?<=var\()--tw-[\w-]+/g));
  expect(files.length).toBeGreaterThan(5);
  expect([...used].filter((name) => !defined.has(name))).toEqual([]);
});
