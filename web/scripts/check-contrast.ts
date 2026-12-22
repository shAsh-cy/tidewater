// Checks the color pairs of the two themes: WCAG 2 contrast for text and graphics, panels against the
// page, and how far apart the color of a good result and of one that needs attention stay for a
// reader with deuteranopia or protanopia. Run it with `node scripts/check-contrast.ts`; it prints
// the table docs/design/THEME.md carries and exits 1 when a pair fails. The unit test
// src/design/contrast.test.ts runs the same checks, so the gate runs them too.
import { contrast, DEPTHS, linear, palettes, type Palette, type Theme } from "../src/design/tokens.ts";

export interface Check {
  readonly theme: Theme;
  readonly group: string;
  readonly name: string;
  readonly actual: number;
  readonly bound: number;
  readonly pass: boolean;
}

type Key = keyof Palette;
type Vector = readonly [number, number, number];

const AA_TEXT = 4.5;
const AA_GRAPHIC = 3;
/** What a panel needs to stand out from the page around it. */
const SURFACE_APART = 1.2;
/** OKLab distance times 100 between two colors as a dichromat sees them. */
const CVD_APART = 8;
/** The same distance for full color vision. Results also differ by icon and label. */
const NORMAL_APART = 12;

const TEXT_KEYS: readonly Key[] = ["text", "textMuted", "accent"];
const GRAPHIC_KEYS: readonly Key[] = ["borderStrong", "focus", "fill", "critical"];

// Machado, Oliveira and Fernandes (2009), severity 1.0, applied in linear RGB.
const SIMULATIONS = {
  protanopia: [
    [0.152286, 1.052583, -0.204868],
    [0.114503, 0.786281, 0.099216],
    [-0.003882, -0.048116, 1.051998],
  ],
  deuteranopia: [
    [0.367322, 0.860646, -0.227968],
    [0.280085, 0.672501, 0.047413],
    [-0.01182, 0.04294, 0.968881],
  ],
} as const;

export type Vision = "full color vision" | keyof typeof SIMULATIONS;

function linearRgb(hex: string): Vector {
  const n = Number.parseInt(hex.slice(1), 16);
  return [linear((n >> 16) & 255), linear((n >> 8) & 255), linear(n & 255)];
}

function simulate(rgb: Vector, vision: Vision): Vector {
  if (vision === "full color vision") return rgb;
  const row = (r: readonly number[]) =>
    Math.min(1, Math.max(0, (r[0] ?? 0) * rgb[0] + (r[1] ?? 0) * rgb[1] + (r[2] ?? 0) * rgb[2]));
  const m = SIMULATIONS[vision];
  return [row(m[0]), row(m[1]), row(m[2])];
}

function oklab([r, g, b]: Vector): Vector {
  const l = Math.cbrt(0.4122214708 * r + 0.5363325363 * g + 0.0514459929 * b);
  const m = Math.cbrt(0.2119034982 * r + 0.6806995451 * g + 0.1073969566 * b);
  const s = Math.cbrt(0.0883024619 * r + 0.2817188376 * g + 0.6299787005 * b);
  return [
    0.2104542553 * l + 0.793617785 * m - 0.0040720468 * s,
    1.9779984951 * l - 2.428592205 * m + 0.4505937099 * s,
    0.0259040371 * l + 0.7827717662 * m - 0.808675766 * s,
  ];
}

/** OKLab distance times 100 between two colors, as the given kind of vision sees them. */
export function distance(a: string, b: string, vision: Vision = "full color vision"): number {
  const x = oklab(simulate(linearRgb(a), vision));
  const y = oklab(simulate(linearRgb(b), vision));
  return 100 * Math.hypot(x[0] - y[0], x[1] - y[1], x[2] - y[2]);
}

function check(theme: Theme, group: string, name: string, actual: number, bound: number): Check {
  return { theme, group, name, actual, bound, pass: actual >= bound };
}

/** What text and marks stand on: the page, a panel, and the sections from the surface to the deep. */
function grounds(theme: Theme): readonly (readonly [string, string])[] {
  const { bg, surface } = palettes[theme];
  return [
    ["bg", bg],
    ["surface", surface],
    ...DEPTHS[theme].map((color, i) => [`depth ${i + 1}`, color] as const),
  ];
}

function pairChecks(theme: Theme): Check[] {
  const p = palettes[theme];
  const on = (group: string, keys: readonly Key[], bound: number) =>
    grounds(theme).flatMap(([name, color]) =>
      keys.map((key) => check(theme, group, `${key} on ${name}`, contrast(p[key], color), bound)),
    );
  return [
    ...on("text contrast", TEXT_KEYS, AA_TEXT),
    check(theme, "text contrast", "userText on userBg", contrast(p.userText, p.userBg), AA_TEXT),
    ...on("graphic contrast", GRAPHIC_KEYS, AA_GRAPHIC),
    // A panel of the light theme is white on blue, and its contrast to the page is not what shows it.
    ...(theme === "dark" ? DEPTHS[theme] : []).map((color, i) =>
      check(theme, "surface apart", `surface on depth ${i + 1}`, contrast(p.surface, color), SURFACE_APART),
    ),
  ];
}

function resultChecks(theme: Theme): Check[] {
  const { fill, critical } = palettes[theme];
  return (["full color vision", "deuteranopia", "protanopia"] as const).map((vision) =>
    check(
      theme,
      "results apart",
      `fill and critical, ${vision}`,
      distance(fill, critical, vision),
      vision === "full color vision" ? NORMAL_APART : CVD_APART,
    ),
  );
}

/** Every check for both themes. */
export function runChecks(): Check[] {
  return (["light", "dark"] as const).flatMap((theme) => [...pairChecks(theme), ...resultChecks(theme)]);
}

/** The checks as the Markdown table of docs/design/THEME.md. */
export function table(checks: readonly Check[]): string {
  const rows = checks.map(
    (c) =>
      `| ${c.theme} | ${c.group} | ${c.name} | ${c.actual.toFixed(2)} | at least ${c.bound.toFixed(2)} | ${c.pass ? "pass" : "FAIL"} |`,
  );
  return [
    "| Theme | Check | Pair | Measured | Required | Result |",
    "|---|---|---|---|---|---|",
    ...rows,
  ].join("\n");
}

if (import.meta.main) {
  const checks = runChecks();
  const failed = checks.filter((c) => !c.pass);
  console.log(table(checks));
  console.log(`\n${String(checks.length)} checks, ${String(failed.length)} failed`);
  process.exitCode = failed.length > 0 ? 1 : 0;
}
