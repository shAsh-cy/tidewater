// The ramps and the Bayer matrix for style sheets: custom properties and a mask image.
import type { Theme } from "../design/tokens";
import { bayer, EDGE, edgeCell } from "./dither.ts";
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

/** A CSS image of so many cells, painted cell by cell. A cell without a colour stays clear. */
function cells(columns: number, rows: number, color: (column: number, row: number) => string | null): string {
  const canvas = document.createElement("canvas");
  canvas.width = columns;
  canvas.height = rows;
  const context = canvas.getContext("2d");
  for (let row = 0; row < rows; row += 1) {
    for (let column = 0; column < columns; column += 1) {
      const fill = color(column, row);
      if (!context || fill === null) continue;
      context.fillStyle = fill;
      context.fillRect(column, row, 1, 1);
    }
  }
  return `url(${canvas.toDataURL()})`;
}

/** The dithered, wave-shaped edge between two sections as a CSS image, one pixel per cell. */
export function edgeMask(): string {
  return cells(EDGE.columns, EDGE.rows, (column, row) => (edgeCell(column, row) ? "#000" : null));
}

/** Rows of the still deep water. */
const DEEP_ROWS = 160;

/** Still deep water for a page without a canvas: a strip that repeats to both sides. */
export function deepImage(theme: Theme): string {
  const { ramp } = WATER[theme];
  return cells(8, DEEP_ROWS, (column, row) => {
    const tone = 5 + (row / DEEP_ROWS) * 2;
    return ramp[Math.min(7, Math.floor(tone + bayer(column, row)))] ?? null;
  });
}
