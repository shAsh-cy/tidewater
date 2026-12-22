// The ramps and the Bayer matrix for style sheets: custom properties and a mask image.
import type { Theme } from "../design/tokens";
import { EDGE, edgeCell } from "./dither.ts";
import { WATER } from "./ramps.ts";

/** Writes the colours of a theme as --water-tone-0 to 7, --water-warm-0 to 2, --water-deep-0 to 2 and --water-ink. */
export function applyWaterColors(element: HTMLElement, theme: Theme): void {
  const { ramp, warm, deep, ink } = WATER[theme];
  for (const [name, colors] of Object.entries({ tone: ramp, warm, deep })) {
    colors.forEach((color, i) => {
      element.style.setProperty(`--water-${name}-${i}`, color);
    });
  }
  element.style.setProperty("--water-ink", ink);
}

/** The dithered, wave-shaped edge between two sections as a CSS image, one pixel per cell. */
export function edgeMask(): string {
  const canvas = document.createElement("canvas");
  canvas.width = EDGE.columns;
  canvas.height = EDGE.rows;
  const context = canvas.getContext("2d");
  for (let row = 0; row < EDGE.rows; row += 1) {
    for (let column = 0; column < EDGE.columns; column += 1) {
      if (edgeCell(column, row)) context?.fillRect(column, row, 1, 1);
    }
  }
  return `url(${canvas.toDataURL()})`;
}
