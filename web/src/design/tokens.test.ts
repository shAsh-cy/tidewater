import { describe, expect, it } from "vitest";
import { applyTheme, contrast, palettes, type Palette, type Theme } from "./tokens";

const textPairs: [keyof Palette, keyof Palette][] = [
  ["text", "bg"],
  ["text", "surface"],
  ["text", "surfaceRaised"],
  ["textMuted", "bg"],
  ["textMuted", "surface"],
  ["textMuted", "surfaceRaised"],
  ["accent", "surface"],
  ["accent", "bg"],
  ["accentText", "accent"],
  ["userText", "userBg"],
  ["good", "surface"],
  ["warning", "surface"],
  ["critical", "surface"],
  ["neutral", "surface"],
  ["good", "surfaceRaised"],
  ["warning", "surfaceRaised"],
  ["critical", "surfaceRaised"],
];
const graphicPairs: [keyof Palette, keyof Palette][] = [
  ["borderStrong", "surface"],
  ["focus", "surface"],
  ["focus", "bg"],
  ["seriesA", "surface"],
  ["seriesB", "surface"],
  ["sizeSmall", "surface"],
  ["sizeNear", "surface"],
  ["sizeOver", "surface"],
];

describe.each(["light", "dark"] as Theme[])("%s palette", (theme) => {
  const p = palettes[theme];
  it.each(textPairs)("%s on %s passes AA for text", (fg, bg) => {
    expect(contrast(p[fg], p[bg])).toBeGreaterThanOrEqual(4.5);
  });
  it.each(graphicPairs)("%s on %s passes AA for graphics", (fg, bg) => {
    expect(contrast(p[fg], p[bg])).toBeGreaterThanOrEqual(3);
  });
  it("keeps the smallest size class visible against the surface", () => {
    expect(contrast(p.sizeTiny, p.surface)).toBeGreaterThanOrEqual(2);
  });
  it("orders size classes by distance from the surface", () => {
    const steps = [p.sizeTiny, p.sizeSmall, p.sizeNear, p.sizeOver].map((c) => contrast(c, p.surface));
    expect([...steps].sort((a, b) => a - b)).toEqual(steps);
  });
});

it("computes known contrast ratios", () => {
  expect(contrast("#000000", "#ffffff")).toBeCloseTo(21, 5);
  expect(contrast("#ffffff", "#ffffff")).toBe(1);
});

it("writes the theme as custom properties", () => {
  const root = document.createElement("div");
  applyTheme(root, "dark");
  expect(root.dataset.theme).toBe("dark");
  expect(root.style.getPropertyValue("--tw-surface-raised")).toBe(palettes.dark.surfaceRaised);
  expect(root.style.getPropertyValue("--tw-space-3")).toBe("12px");
  expect(root.style.getPropertyValue("--tw-font-md")).toBe("15px");
});
