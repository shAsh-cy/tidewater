// Design tokens: the single source for colors in both themes. applyTheme writes them as CSS
// custom properties; the canvas renderer reads the same object. Contrast is checked in tokens.test.ts.

export type Theme = "light" | "dark";

export interface Palette {
  readonly bg: string;
  readonly surface: string;
  readonly surfaceRaised: string;
  readonly border: string;
  readonly borderStrong: string;
  readonly text: string;
  readonly textMuted: string;
  readonly accent: string;
  readonly accentText: string;
  readonly focus: string;
  /**
   * File size classes, from far under the target size to over it. One sequential scale that runs
   * from foam (pale, little color) to deep water (teal, then navy) in both themes.
   */
  readonly sizeTiny: string;
  readonly sizeSmall: string;
  readonly sizeNear: string;
  readonly sizeOver: string;
  /** The same four classes for partitions that are not highlighted: same order, less color. */
  readonly sizeTinyMuted: string;
  readonly sizeSmallMuted: string;
  readonly sizeNearMuted: string;
  readonly sizeOverMuted: string;
  /** The two inks of the delete-burden texture; each fill takes the one that shows better on it. */
  readonly sedimentDark: string;
  readonly sedimentLight: string;
  readonly good: string;
  readonly warning: string;
  readonly critical: string;
  readonly neutral: string;
  readonly userBg: string;
  readonly userText: string;
  readonly seriesA: string;
  readonly seriesB: string;
}

export const palettes: Readonly<Record<Theme, Palette>> = {
  // Shoreline: a pale sand page, white surfaces, deep navy ink.
  light: {
    bg: "#f6f2e9",
    surface: "#ffffff",
    surfaceRaised: "#eef4f3",
    border: "#d0d8d6",
    borderStrong: "#667986",
    text: "#0b2239",
    textMuted: "#41566a",
    accent: "#0a6a6f",
    accentText: "#ffffff",
    focus: "#0a6a6f",
    sizeTiny: "#73928f",
    sizeSmall: "#3f8587",
    sizeNear: "#0f6470",
    sizeOver: "#0b3558",
    sizeTinyMuted: "#77858e",
    sizeSmallMuted: "#63717b",
    sizeNearMuted: "#4b5963",
    sizeOverMuted: "#2f3b45",
    sedimentDark: "#0b2239",
    sedimentLight: "#ffffff",
    good: "#007a6b",
    warning: "#6b4000",
    critical: "#c43c2a",
    neutral: "#3d4a5c",
    userBg: "#fdf0d5",
    userText: "#4a3000",
    seriesA: "#1d5f8f",
    seriesB: "#b07d1e",
  },
  // Deep water: a near-black blue page, navy surfaces, a sea-glass teal accent.
  dark: {
    bg: "#071019",
    surface: "#0d1b2a",
    surfaceRaised: "#16293b",
    border: "#27405a",
    borderStrong: "#7f98ae",
    text: "#e6f0f5",
    textMuted: "#a3b8c8",
    accent: "#5fd3c0",
    accentText: "#04201f",
    focus: "#8be4d4",
    sizeTiny: "#d5e6e2",
    sizeSmall: "#8fcfc6",
    sizeNear: "#2ea69c",
    sizeOver: "#3a78c2",
    sizeTinyMuted: "#c3cbd1",
    sizeSmallMuted: "#a3aeb6",
    sizeNearMuted: "#7d8c98",
    sizeOverMuted: "#63758a",
    sedimentDark: "#071019",
    sedimentLight: "#ffffff",
    good: "#4fd8bb",
    warning: "#f5cb4d",
    critical: "#ff8a70",
    neutral: "#8b9aa8",
    userBg: "#3d2c05",
    userText: "#ffe2a6",
    seriesA: "#6cb6e8",
    seriesB: "#e6d3a3",
  },
};

/** 4 px spacing grid: --tw-space-n is n steps. */
export const SPACE_PX = 4;

/** Type scale in px, with matching line heights. */
export const typeScale = {
  xs: { size: 12, line: 16 },
  sm: { size: 13, line: 20 },
  md: { size: 15, line: 24 },
  lg: { size: 18, line: 28 },
  xl: { size: 24, line: 32 },
} as const;

function kebab(name: string): string {
  return name.replace(/[A-Z]/g, (c) => `-${c.toLowerCase()}`);
}

/** Writes the theme to the root element. Uses the CSSOM, which the Content Security Policy allows. */
export function applyTheme(root: HTMLElement, theme: Theme): void {
  root.dataset.theme = theme;
  root.style.setProperty("color-scheme", theme);
  for (const [name, value] of Object.entries(palettes[theme])) {
    root.style.setProperty(`--tw-${kebab(name)}`, value as string);
  }
  const small = palettes[theme].sizeSmall;
  root.style.setProperty("--tw-sediment-line", sedimentInk(palettes[theme], small));
  root.style.setProperty("--tw-sediment-grain", sedimentGrain(palettes[theme], small));
  for (const [name, step] of Object.entries(typeScale)) {
    root.style.setProperty(`--tw-font-${name}`, `${step.size}px`);
    root.style.setProperty(`--tw-line-${name}`, `${step.line}px`);
  }
  for (let n = 1; n <= 12; n += 1) {
    root.style.setProperty(`--tw-space-${n}`, `${n * SPACE_PX}px`);
  }
}

/** One sRGB channel, 0 to 255, as linear light. */
export function linear(value: number): number {
  const c = value / 255;
  return c <= 0.03928 ? c / 12.92 : ((c + 0.055) / 1.055) ** 2.4;
}

export function luminance(hex: string): number {
  const n = Number.parseInt(hex.slice(1), 16);
  return 0.2126 * linear((n >> 16) & 255) + 0.7152 * linear((n >> 8) & 255) + 0.0722 * linear(n & 255);
}

/** WCAG 2 contrast ratio between two #rrggbb colors. */
export function contrast(a: string, b: string): number {
  const la = luminance(a);
  const lb = luminance(b);
  return (Math.max(la, lb) + 0.05) / (Math.min(la, lb) + 0.05);
}

/** The texture ink that shows better on a fill. */
export function sedimentInk(palette: Palette, fill: string): string {
  return contrast(palette.sedimentDark, fill) >= contrast(palette.sedimentLight, fill)
    ? palette.sedimentDark
    : palette.sedimentLight;
}

/** Contrast of a grain of the texture against its fill: fine and quiet, quieter still on a muted band. */
export const SEDIMENT_CONTRAST = { focused: 1.7, muted: 1.35 } as const;

/** Opacity of the backdrop wave, which is drawn in the border color over the page color. */
export const BACKDROP_OPACITY = 0.5;

/** A color between two #rrggbb colors: t of b over a, mixed per channel in sRGB. */
export function mix(a: string, b: string, t: number): string {
  const ca = Number.parseInt(a.slice(1), 16);
  const cb = Number.parseInt(b.slice(1), 16);
  const channel = (shift: number) => {
    const from = (ca >> shift) & 255;
    return Math.round(from + (((cb >> shift) & 255) - from) * t);
  };
  const value = (channel(16) << 16) | (channel(8) << 8) | channel(0);
  return `#${value.toString(16).padStart(6, "0")}`;
}

/**
 * The color of the grains of the delete-burden texture on a fill: the fill moved toward the ink
 * until the two differ by the wanted contrast, found by bisection, so the texture is equally quiet
 * on a pale fill and on a dark one.
 */
export function sedimentGrain(palette: Palette, fill: string, muted = false): string {
  const ink = sedimentInk(palette, fill);
  const wanted = muted ? SEDIMENT_CONTRAST.muted : SEDIMENT_CONTRAST.focused;
  let low = 0;
  let high = 1;
  for (let i = 0; i < 12; i += 1) {
    const middle = (low + high) / 2;
    if (contrast(mix(fill, ink, middle), fill) < wanted) low = middle;
    else high = middle;
  }
  return mix(fill, ink, high);
}
