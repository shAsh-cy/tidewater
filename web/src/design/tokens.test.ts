import { describe, expect, it } from "vitest";
import { applyTheme, contrast, hatchOn, palettes, type Palette, type Theme } from "./tokens";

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
const SIZE_KEYS = ["sizeTiny", "sizeSmall", "sizeNear", "sizeOver"] as const;
const MUTED_KEYS = ["sizeTinyMuted", "sizeSmallMuted", "sizeNearMuted", "sizeOverMuted"] as const;
const FILL_KEYS = [...SIZE_KEYS, ...MUTED_KEYS];

const graphicPairs: [keyof Palette, keyof Palette][] = [
  ["borderStrong", "surface"],
  ["borderStrong", "surfaceRaised"],
  ["focus", "surface"],
  ["focus", "bg"],
  ["seriesA", "surface"],
  ["seriesB", "surface"],
  ["seriesA", "surfaceRaised"],
  ["seriesB", "surfaceRaised"],
  // File fills against the band track (also the color of the gap between files) and the legend surface.
  ...FILL_KEYS.flatMap((fill): [keyof Palette, keyof Palette][] => [
    [fill, "surfaceRaised"],
    [fill, "surface"],
  ]),
];

describe.each(["light", "dark"] as Theme[])("%s palette", (theme) => {
  const p = palettes[theme];
  it.each(textPairs)("%s on %s passes AA for text", (fg, bg) => {
    expect(contrast(p[fg], p[bg])).toBeGreaterThanOrEqual(4.5);
  });
  it.each(graphicPairs)("%s on %s passes AA for graphics", (fg, bg) => {
    expect(contrast(p[fg], p[bg])).toBeGreaterThanOrEqual(3);
  });
  it.each([SIZE_KEYS, MUTED_KEYS])(
    "orders size classes by contrast against the track: %s first",
    (...keys) => {
      const steps = keys.map((key) => contrast(p[key], p.surfaceRaised));
      expect([...steps].sort((a, b) => a - b)).toEqual(steps);
    },
  );
  it.each(FILL_KEYS)("shows the delete hatch on %s", (fill) => {
    expect(Math.max(contrast(p.hatchDark, p[fill]), contrast(p.hatchLight, p[fill]))).toBeGreaterThanOrEqual(
      3,
    );
  });
  it("keeps adjacent size classes at least 1.25:1 apart, so two neighbors never read as one", () => {
    for (const keys of [SIZE_KEYS, MUTED_KEYS]) {
      keys.slice(1).forEach((key, i) => {
        const below = keys[i];
        if (!below) throw new Error("no neighbor");
        expect(contrast(p[key], p[below])).toBeGreaterThanOrEqual(1.25);
      });
    }
  });
  it("keeps a disabled control legible", () => {
    expect(contrast(p.textMuted, p.surfaceRaised)).toBeGreaterThanOrEqual(4.5);
    expect(contrast(p.borderStrong, p.surfaceRaised)).toBeGreaterThanOrEqual(3);
  });
});

it("draws every muted fill darker than its highlighted counterpart in the dark theme", () => {
  const p = palettes.dark;
  SIZE_KEYS.forEach((key, i) => {
    const muted = MUTED_KEYS[i];
    if (!muted) throw new Error("no muted counterpart");
    // On the dark track a higher contrast means a brighter fill.
    expect(contrast(p[key], p.surfaceRaised) / contrast(p[muted], p.surfaceRaised)).toBeGreaterThanOrEqual(
      1.4,
    );
  });
  // The brightest muted fill stays below the second brightest highlighted one.
  expect(contrast(p.sizeOverMuted, p.surfaceRaised)).toBeLessThan(contrast(p.sizeNear, p.surfaceRaised));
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

it("picks the hatch color that shows better on a fill", () => {
  for (const theme of ["light", "dark"] as Theme[]) {
    const p = palettes[theme];
    const other = (color: string) => (color === p.hatchDark ? p.hatchLight : p.hatchDark);
    for (const fill of [p.sizeTiny, p.sizeSmall, p.sizeNear, p.sizeOver]) {
      const chosen = hatchOn(p, fill);
      expect(contrast(chosen, fill)).toBeGreaterThanOrEqual(contrast(other(chosen), fill));
      expect(contrast(chosen, fill)).toBeGreaterThanOrEqual(3);
    }
  }
  const root = document.createElement("div");
  applyTheme(root, "light");
  expect(root.style.getPropertyValue("--tw-hatch-on-small")).toBe(
    hatchOn(palettes.light, palettes.light.sizeSmall),
  );
});
