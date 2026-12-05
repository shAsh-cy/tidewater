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
  /** File size classes, from far under the target size to over it. */
  readonly sizeTiny: string;
  readonly sizeSmall: string;
  readonly sizeNear: string;
  readonly sizeOver: string;
  /** The same four classes for partitions that are not highlighted: same order, less color. */
  readonly sizeTinyMuted: string;
  readonly sizeSmallMuted: string;
  readonly sizeNearMuted: string;
  readonly sizeOverMuted: string;
  readonly hatchDark: string;
  readonly hatchLight: string;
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
  light: {
    bg: "#f4f6f8",
    surface: "#ffffff",
    surfaceRaised: "#eef1f4",
    border: "#d3d8de",
    borderStrong: "#7b8490",
    text: "#14181d",
    textMuted: "#4c5560",
    accent: "#1757ac",
    accentText: "#ffffff",
    focus: "#1757ac",
    sizeTiny: "#3684dc",
    sizeSmall: "#1f6fd0",
    sizeNear: "#124f9f",
    sizeOver: "#0a2f66",
    sizeTinyMuted: "#76879f",
    sizeSmallMuted: "#62748c",
    sizeNearMuted: "#475970",
    sizeOverMuted: "#2e3c4f",
    hatchDark: "#0a1a2f",
    hatchLight: "#ffffff",
    good: "#007a14",
    warning: "#8a5a00",
    critical: "#c22a2b",
    neutral: "#5a636e",
    userBg: "#fff1d6",
    userText: "#4a3000",
    seriesA: "#1b64be",
    seriesB: "#b4501a",
  },
  dark: {
    bg: "#0f1215",
    surface: "#171b1f",
    surfaceRaised: "#20252b",
    border: "#343b44",
    borderStrong: "#8b94a0",
    text: "#eceff2",
    textMuted: "#a7afba",
    accent: "#84b9f3",
    accentText: "#0a1a2f",
    focus: "#9dc8f7",
    sizeTiny: "#3d8fe8",
    sizeSmall: "#6aabf1",
    sizeNear: "#9dc8f7",
    sizeOver: "#cfe4fd",
    sizeTinyMuted: "#647489",
    sizeSmallMuted: "#7a8a9f",
    sizeNearMuted: "#929fb2",
    sizeOverMuted: "#adb7c4",
    hatchDark: "#0a1a2f",
    hatchLight: "#ffffff",
    good: "#2fc24a",
    warning: "#fbb315",
    critical: "#f07879",
    neutral: "#a7afba",
    userBg: "#3d2c05",
    userText: "#ffe2a6",
    seriesA: "#6aabf1",
    seriesB: "#f0915a",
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
  root.style.setProperty("--tw-hatch-on-small", hatchOn(palettes[theme], palettes[theme].sizeSmall));
  for (const [name, step] of Object.entries(typeScale)) {
    root.style.setProperty(`--tw-font-${name}`, `${step.size}px`);
    root.style.setProperty(`--tw-line-${name}`, `${step.line}px`);
  }
  for (let n = 1; n <= 12; n += 1) {
    root.style.setProperty(`--tw-space-${n}`, `${n * SPACE_PX}px`);
  }
}

function channel(value: number): number {
  const c = value / 255;
  return c <= 0.03928 ? c / 12.92 : ((c + 0.055) / 1.055) ** 2.4;
}

export function luminance(hex: string): number {
  const n = Number.parseInt(hex.slice(1), 16);
  return 0.2126 * channel((n >> 16) & 255) + 0.7152 * channel((n >> 8) & 255) + 0.0722 * channel(n & 255);
}

/** WCAG 2 contrast ratio between two #rrggbb colors. */
export function contrast(a: string, b: string): number {
  const la = luminance(a);
  const lb = luminance(b);
  return (Math.max(la, lb) + 0.05) / (Math.min(la, lb) + 0.05);
}

/** The hatch color that shows better on a fill. */
export function hatchOn(palette: Palette, fill: string): string {
  return contrast(palette.hatchDark, fill) >= contrast(palette.hatchLight, fill)
    ? palette.hatchDark
    : palette.hatchLight;
}
