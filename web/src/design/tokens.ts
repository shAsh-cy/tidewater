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
   * File size classes, from far under the target size to over it. The two classes that are too small
   * are orange, which means "needs attention" everywhere on the site; the others are blue. Each class
   * is darker than the one before it.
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
  // Daylight: a pale blue page, near-white surfaces, deep blue ink.
  light: {
    bg: "#e6f5ff",
    surface: "#f6fcff",
    surfaceRaised: "#e0f2fd",
    border: "#a9d6f3",
    borderStrong: "#3f7196",
    text: "#052a52",
    textMuted: "#2c5478",
    accent: "#0b5798",
    accentText: "#f4fbff",
    focus: "#052a52",
    sizeTiny: "#d5652a",
    sizeSmall: "#b8431a",
    sizeNear: "#0b4f8f",
    sizeOver: "#042a52",
    sizeTinyMuted: "#8a8179",
    sizeSmallMuted: "#6f6a66",
    sizeNearMuted: "#4c5a68",
    sizeOverMuted: "#2c3744",
    sedimentDark: "#052a52",
    sedimentLight: "#ffffff",
    good: "#0a5cb0",
    warning: "#463700",
    critical: "#b8431a",
    neutral: "#5a5d62",
    userBg: "#c3e6fb",
    userText: "#052a52",
    seriesA: "#08406f",
    seriesB: "#2380c4",
  },
  // Night: a deep blue page and surfaces, pale blue ink.
  dark: {
    bg: "#062547",
    surface: "#0c3d70",
    surfaceRaised: "#0a3563",
    border: "#14497a",
    borderStrong: "#6fa9d2",
    text: "#eaf7ff",
    textMuted: "#a9cfe9",
    accent: "#8fd0f6",
    accentText: "#04142b",
    focus: "#eaf7ff",
    sizeTiny: "#ffe2c7",
    sizeSmall: "#ff9e66",
    sizeNear: "#5fa9e0",
    sizeOver: "#4a8fc9",
    sizeTinyMuted: "#dcdad8",
    sizeSmallMuted: "#b3b0ae",
    sizeNearMuted: "#8f9ba6",
    sizeOverMuted: "#7a8896",
    sedimentDark: "#041730",
    sedimentLight: "#ffffff",
    good: "#62bcf7",
    warning: "#f0dc82",
    critical: "#ff9e66",
    neutral: "#b4b2ae",
    userBg: "#0b4f8f",
    userText: "#eaf7ff",
    seriesA: "#b9e3fb",
    seriesB: "#4d9ad6",
  },
};

/**
 * The page colour of each section of the landing page, from the surface to the deep. The dithered
 * edge between two sections has the colour of the lower one.
 */
export const DEPTHS: Readonly<Record<Theme, readonly string[]>> = {
  light: ["#e6f5ff", "#d5edfd", "#c3e6fb", "#b0ddf8", "#9dd5f6"],
  dark: ["#07305c", "#062b54", "#06264b", "#052142", "#041c39"],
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
  DEPTHS[theme].forEach((color, i) => {
    root.style.setProperty(`--tw-depth-${i + 1}`, color);
  });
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
