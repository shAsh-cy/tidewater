// Checks every color pair of the two themes: WCAG 2 contrast for text and graphics, the order of
// the file size scale, the delete-burden texture, and how far apart the status colors stay for a
// reader with deuteranopia or protanopia. Run it with `node scripts/check-contrast.ts`; it prints
// the table docs/design/THEME.md carries and exits 1 when a pair fails. The unit test
// src/design/contrast.test.ts runs the same checks, so the gate runs them too.
import {
  BACKDROP_OPACITY,
  contrast,
  DEPTHS,
  linear,
  luminance,
  mix,
  palettes,
  sedimentGrain,
  sedimentInk,
  type Palette,
  type Theme,
} from "../src/design/tokens.ts";

export interface Check {
  readonly theme: Theme;
  readonly group: string;
  readonly name: string;
  readonly actual: number;
  /** The bound, and whether the actual value must be at least or at most it. */
  readonly bound: number;
  readonly rule: "at least" | "at most";
  readonly pass: boolean;
}

type Key = keyof Palette;
type Vector = readonly [number, number, number];

export const AA_TEXT = 4.5;
export const AA_GRAPHIC = 3;
/** What a panel needs to stand out from the page around it. */
export const SURFACE_APART = 1.2;
/** OKLab distance times 100 between two status colors as a dichromat sees them. */
export const CVD_APART = 8;
/** The same distance for full color vision. Statuses also differ by icon and label. */
export const NORMAL_APART = 12;
/** Two neighbors of the size scale never read as one. */
export const STEP_APART = 1.25;
/** The grains of the texture: visible on the fill, and far quieter than the fill is on its track. */
export const GRAIN_MIN = { focused: 1.6, muted: 1.3 } as const;
export const GRAIN_MAX = 2;
/** The backdrop wave is decoration, so it stays near the page color. */
export const BACKDROP_MAX = 1.35;

const SURFACES: readonly Key[] = ["bg", "surface", "surfaceRaised"];
const TEXT_PAIRS: readonly (readonly [Key, Key])[] = [
  ...(["text", "textMuted", "accent"] as const).flatMap((fg) => SURFACES.map((bg) => [fg, bg] as const)),
  ["accentText", "accent"],
  ["userText", "userBg"],
  ...(["good", "warning", "critical", "neutral"] as const).flatMap((fg) => [
    [fg, "surface"] as const,
    [fg, "surfaceRaised"] as const,
  ]),
];
export const SIZE_KEYS = ["sizeTiny", "sizeSmall", "sizeNear", "sizeOver"] as const;
export const MUTED_KEYS = ["sizeTinyMuted", "sizeSmallMuted", "sizeNearMuted", "sizeOverMuted"] as const;
const FILL_KEYS: readonly Key[] = [...SIZE_KEYS, ...MUTED_KEYS];
const GRAPHIC_PAIRS: readonly (readonly [Key, Key])[] = [
  ...(["borderStrong", "focus"] as const).flatMap((fg) => SURFACES.map((bg) => [fg, bg] as const)),
  ...(["seriesA", "seriesB"] as const).flatMap((fg) => [
    [fg, "surface"] as const,
    [fg, "surfaceRaised"] as const,
  ]),
  // File fills against the band track (also the color of the gap between files) and the legend surface.
  ...FILL_KEYS.flatMap((fill) => [[fill, "surfaceRaised"] as const, [fill, "surface"] as const]),
];
/** Pass, unsupported, finding, not run: the categorical status colors. */
export const STATUS_KEYS = ["good", "warning", "critical", "neutral"] as const;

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

/** How much color a color has: its OKLab chroma times 100. */
export function chroma(hex: string): number {
  const [, a, b] = oklab(linearRgb(hex));
  return 100 * Math.hypot(a, b);
}

function atLeast(theme: Theme, group: string, name: string, actual: number, bound: number): Check {
  return { theme, group, name, actual, bound, rule: "at least", pass: actual >= bound };
}

function atMost(theme: Theme, group: string, name: string, actual: number, bound: number): Check {
  return { theme, group, name, actual, bound, rule: "at most", pass: actual <= bound };
}

function pairChecks(theme: Theme): Check[] {
  const p = palettes[theme];
  return [
    ...TEXT_PAIRS.map(([fg, bg]) =>
      atLeast(theme, "text contrast", `${fg} on ${bg}`, contrast(p[fg], p[bg]), AA_TEXT),
    ),
    ...DEPTHS[theme].flatMap((color, i) =>
      (["text", "textMuted", "accent"] as const).map((fg) =>
        atLeast(theme, "text contrast", `${fg} on depth ${i + 1}`, contrast(p[fg], color), AA_TEXT),
      ),
    ),
    // The panels of the landing page stand on its first two depths. Light ones have white water above them.
    ...(theme === "dark" ? DEPTHS[theme].slice(0, 2) : []).map((color, i) =>
      atLeast(theme, "surface apart", `surface on depth ${i + 1}`, contrast(p.surface, color), SURFACE_APART),
    ),
    ...GRAPHIC_PAIRS.map(([fg, bg]) =>
      atLeast(theme, "graphic contrast", `${fg} on ${bg}`, contrast(p[fg], p[bg]), AA_GRAPHIC),
    ),
    atMost(
      theme,
      "decoration",
      "backdrop wave on bg",
      contrast(mix(p.bg, p.border, BACKDROP_OPACITY), p.bg),
      BACKDROP_MAX,
    ),
  ];
}

function scaleChecks(theme: Theme): Check[] {
  const p = palettes[theme];
  const checks: Check[] = [];
  for (const keys of [SIZE_KEYS, MUTED_KEYS]) {
    keys.slice(1).forEach((key, i) => {
      const paler = keys[i] ?? key;
      // Each class is darker than the one before it, in both themes.
      checks.push(
        atLeast(
          theme,
          "size scale",
          `${paler} lighter than ${key}`,
          luminance(p[paler]) > luminance(p[key]) ? contrast(p[paler], p[key]) : 1,
          STEP_APART,
        ),
      );
    });
  }
  SIZE_KEYS.forEach((key, i) => {
    const muted = MUTED_KEYS[i] ?? key;
    checks.push(
      atMost(theme, "size scale", `${muted} has less color than ${key}`, chroma(p[muted]), chroma(p[key])),
    );
  });
  const sum = (keys: readonly Key[]) => keys.reduce((total, key) => total + chroma(p[key]), 0);
  checks.push(
    atMost(theme, "size scale", "muted set has under half the color", sum(MUTED_KEYS), sum(SIZE_KEYS) / 2),
  );
  return checks;
}

function textureChecks(theme: Theme): Check[] {
  const p = palettes[theme];
  return FILL_KEYS.flatMap((key) => {
    const fill = p[key];
    const muted = (MUTED_KEYS as readonly Key[]).includes(key);
    const grain = contrast(sedimentGrain(p, fill, muted), fill);
    return [
      atLeast(theme, "texture", `surface line on ${key}`, contrast(sedimentInk(p, fill), fill), AA_GRAPHIC),
      atLeast(theme, "texture", `grain on ${key}`, grain, muted ? GRAIN_MIN.muted : GRAIN_MIN.focused),
      atMost(theme, "texture", `grain on ${key} stays quiet`, grain, GRAIN_MAX),
    ];
  });
}

function apart(theme: Theme, group: string, a: Key, b: Key): Check[] {
  const p = palettes[theme];
  const visions: readonly Vision[] = ["full color vision", "deuteranopia", "protanopia"];
  return visions.map((vision) =>
    atLeast(
      theme,
      group,
      `${a} and ${b}, ${vision}`,
      distance(p[a], p[b], vision),
      vision === "full color vision" ? NORMAL_APART : CVD_APART,
    ),
  );
}

function statusChecks(theme: Theme): Check[] {
  return STATUS_KEYS.flatMap((a, i) =>
    STATUS_KEYS.slice(i + 1).flatMap((b) => apart(theme, "status colors apart", a, b)),
  );
}

/** Every check for both themes. */
export function runChecks(): Check[] {
  return (["light", "dark"] as const).flatMap((theme) => [
    ...pairChecks(theme),
    ...scaleChecks(theme),
    ...textureChecks(theme),
    ...statusChecks(theme),
    ...apart(theme, "diverging pair apart", "seriesA", "seriesB"),
  ]);
}

/** The checks as the Markdown table of docs/design/THEME.md. */
export function table(checks: readonly Check[]): string {
  const rows = checks.map(
    (c) =>
      `| ${c.theme} | ${c.group} | ${c.name} | ${c.actual.toFixed(2)} | ${c.rule} ${c.bound.toFixed(2)} | ${c.pass ? "pass" : "FAIL"} |`,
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
