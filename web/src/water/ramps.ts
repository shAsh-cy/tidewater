// The colours of the water, once: the shaders, the 2D canvas code and the style sheets read these.
import type { Theme } from "../design/tokens";

/** Light, body and edge colour of a file box. */
type Shades = readonly [string, string, string];

export interface WaterColors {
  /** Eight tones from bright to deep. */
  readonly ramp: readonly string[];
  /** Tone of the sky at the horizon and at the top. */
  readonly sky: readonly [number, number];
  /** Tone of the sea far away and close by. */
  readonly sea: readonly [number, number];
  /** Files that are too small. The colour means "needs attention" everywhere on the site. */
  readonly warm: Shades;
  /** Files of a good size. */
  readonly deep: Shades;
  readonly ink: string;
  readonly night: boolean;
}

export const WATER: Readonly<Record<Theme, WaterColors>> = {
  light: {
    ramp: ["#ffffff", "#e2f4ff", "#bde4fb", "#8ccff6", "#4fb0ea", "#2389d0", "#0f62a4", "#08406f"],
    sky: [0.35, 3.1],
    sea: [3.1, 5.6],
    warm: ["#ffe2c7", "#ffa66f", "#b8431a"],
    deep: ["#6fbcf0", "#1769b0", "#042a52"],
    ink: "#052a52",
    night: false,
  },
  dark: {
    ramp: ["#ffffff", "#b9e3fb", "#6db9ee", "#2f86c8", "#155f9c", "#0b4171", "#072a4f", "#041730"],
    sky: [4.3, 7.2],
    sea: [4.4, 6.9],
    warm: ["#ffe2c7", "#ff9e66", "#6e260a"],
    deep: ["#d9f1ff", "#74c0f2", "#0b3a68"],
    ink: "#eaf7ff",
    night: true,
  },
};

/** A #rrggbb colour as three channels from 0 to 255. */
export function rgb(hex: string): readonly [number, number, number] {
  const n = Number.parseInt(hex.slice(1), 16);
  return [n >> 16, (n >> 8) & 255, n & 255];
}

/** A #rrggbb colour as three channels from 0 to 1. */
export function unit(hex: string): readonly number[] {
  return rgb(hex).map((channel) => channel / 255);
}
