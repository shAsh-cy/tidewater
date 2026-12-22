// Design tokens: the single source for colors in both themes. applyTheme writes them as CSS
// custom properties, and the time-lapse draws with the same object. Contrast is checked in contrast.test.ts.

export type Theme = "light" | "dark";

export interface Palette {
  readonly bg: string;
  readonly surface: string;
  readonly border: string;
  readonly borderStrong: string;
  readonly text: string;
  readonly textMuted: string;
  readonly accent: string;
  readonly focus: string;
  /** A file of a good size, a pass, a measured value. */
  readonly fill: string;
  /** What needs attention, and nothing else: a finding, a miss, a wrong result. */
  readonly critical: string;
  /** The bar over a report of the reader. */
  readonly userBg: string;
  readonly userText: string;
}

export const palettes: Readonly<Record<Theme, Palette>> = {
  // Daylight: a pale blue page, near-white surfaces, deep blue ink.
  light: {
    bg: "#e6f5ff",
    surface: "#f6fcff",
    border: "#a9d6f3",
    borderStrong: "#3f7196",
    text: "#052a52",
    textMuted: "#2c5478",
    accent: "#0b5798",
    focus: "#052a52",
    fill: "#0b4f8f",
    critical: "#b8431a",
    userBg: "#c3e6fb",
    userText: "#052a52",
  },
  // Night: a deep blue page and surfaces, pale blue ink.
  dark: {
    bg: "#062547",
    surface: "#0c3d70",
    border: "#14497a",
    borderStrong: "#6fa9d2",
    text: "#eaf7ff",
    textMuted: "#a9cfe9",
    accent: "#8fd0f6",
    focus: "#eaf7ff",
    fill: "#5fa9e0",
    critical: "#ff9e66",
    userBg: "#0b4f8f",
    userText: "#eaf7ff",
  },
};

/**
 * The page colour of each section of a page, from the surface to the deep. The dithered
 * edge between two sections has the colour of the lower one.
 */
export const DEPTHS: Readonly<Record<Theme, readonly string[]>> = {
  light: ["#e6f5ff", "#d5edfd", "#c3e6fb", "#b0ddf8", "#9dd5f6"],
  dark: ["#07305c", "#062b54", "#06264b", "#052142", "#041c39"],
};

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
