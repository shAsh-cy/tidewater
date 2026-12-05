// Draws one frame of the table time-lapse on a canvas. A plain class: React only owns its lifecycle.
import { contrast, type Palette } from "../design/tokens";
import type { FileBox, PartitionState } from "../generated/report";
import { BAND_GUTTER, hitTest, layoutBands, type BandLayout, type FileRect, type Rect } from "./layout";
import { sizeClass, sizeColor } from "./scale";

export interface Scene {
  readonly partitions: readonly PartitionState[];
  readonly focus: string | null;
  /** Partitions the current frame changed; each gets a mark in the gutter. */
  readonly changed: readonly string[];
  readonly hoverFileId: number | null;
  readonly targetBytes: number;
  readonly maxBytes: number;
  readonly palette: Palette;
}

/** The part of the 2D context the renderer uses, so tests can pass a recorder. */
export type DrawContext = Pick<
  CanvasRenderingContext2D,
  | "setTransform"
  | "clearRect"
  | "fillRect"
  | "strokeRect"
  | "beginPath"
  | "moveTo"
  | "lineTo"
  | "rect"
  | "clip"
  | "stroke"
  | "save"
  | "restore"
  | "fillStyle"
  | "strokeStyle"
  | "lineWidth"
>;

export const FIRST_FRAME_MARK = "tidewater:hero-first-frame";

const HATCH_SPACING = 6;
const MIN_HATCH_SIDE = 5;

interface HatchLines {
  readonly width: number;
  /** Line color and its sideways shift in CSS pixels. */
  readonly colors: readonly (readonly [string, number])[];
}

/**
 * The highlighted band hatches with a dark and a light line, which shows on every fill. Muted
 * bands use one thinner line, the one with more contrast against the fill, so their hatch does
 * not outweigh the highlighted band.
 */
export function hatchLines(palette: Palette, fill: string, muted: boolean): HatchLines {
  if (!muted) {
    return {
      width: 1.5,
      colors: [
        [palette.hatchDark, 0],
        [palette.hatchLight, 1.5],
      ],
    };
  }
  const dark = contrast(palette.hatchDark, fill) >= contrast(palette.hatchLight, fill);
  return { width: 1, colors: [[dark ? palette.hatchDark : palette.hatchLight, 0]] };
}

export class TimelapseRenderer {
  readonly #ctx: DrawContext;
  readonly #onFirstFrame: () => void;
  #width = 0;
  #height = 0;
  #ratio = 1;
  #layout: BandLayout[] = [];
  #drawn = false;

  constructor(ctx: DrawContext, onFirstFrame: () => void) {
    this.#ctx = ctx;
    this.#onFirstFrame = onFirstFrame;
  }

  /** Sets the drawing size in CSS pixels and the device pixel ratio of the backing store. */
  resize(width: number, height: number, ratio: number): void {
    this.#width = width;
    this.#height = height;
    this.#ratio = ratio;
  }

  draw(scene: Scene): void {
    const ctx = this.#ctx;
    this.#layout = layoutBands(scene.partitions, this.#width, this.#height, scene.maxBytes);
    ctx.setTransform(this.#ratio, 0, 0, this.#ratio, 0, 0);
    ctx.clearRect(0, 0, this.#width, this.#height);
    for (const band of this.#layout) this.#drawBand(band, scene);
    if (!this.#drawn && this.#layout.length > 0 && this.#width > 0) {
      this.#drawn = true;
      this.#onFirstFrame();
    }
  }

  /** The file at a point in CSS pixels relative to the canvas. */
  fileAt(x: number, y: number): { partition: string; file: FileBox } | null {
    return hitTest(this.#layout, x, y);
  }

  /** The partition whose band contains a vertical position in CSS pixels. */
  partitionAt(y: number): string | null {
    return this.#layout.find((b) => y >= b.band.y && y <= b.band.y + b.band.h)?.partition ?? null;
  }

  #drawBand(band: BandLayout, scene: Scene): void {
    const ctx = this.#ctx;
    const { palette } = scene;
    const focused = band.partition === scene.focus;
    ctx.fillStyle = palette.surfaceRaised;
    ctx.fillRect(band.band.x, band.band.y, band.band.w, band.band.h);
    if (scene.changed.includes(band.partition)) {
      ctx.fillStyle = palette.accent;
      ctx.fillRect(0, band.band.y, BAND_GUTTER - 3, band.band.h);
    }
    for (const file of band.files) {
      const inner = inset(file);
      const fill = sizeColor(palette, sizeClass(file.file[1], scene.targetBytes), !focused);
      ctx.fillStyle = fill;
      ctx.fillRect(inner.x, inner.y, inner.w, inner.h);
      if (file.file[3] > 0) this.#hatch(inner, file.file, hatchLines(palette, fill, !focused));
    }
    if (focused) {
      ctx.strokeStyle = palette.text;
      ctx.lineWidth = 2;
      ctx.strokeRect(band.band.x + 1, band.band.y + 1, band.band.w - 2, band.band.h - 2);
    }
    const hovered = band.files.find((f) => f.file[0] === scene.hoverFileId);
    if (hovered) this.#outline(hovered, palette);
  }

  // Hatches the bottom share of a file that equals its share of deleted rows.
  #hatch(rect: Rect, file: FileBox, lines: HatchLines): void {
    if (rect.w < MIN_HATCH_SIDE || rect.h < MIN_HATCH_SIDE) return;
    const ctx = this.#ctx;
    const share = Math.min(1, file[3] / Math.max(1, file[2]));
    const top = rect.y + rect.h * (1 - share);
    ctx.save();
    ctx.beginPath();
    ctx.rect(rect.x, top, rect.w, rect.y + rect.h - top);
    ctx.clip();
    ctx.lineWidth = lines.width;
    for (const [color, shift] of lines.colors) {
      ctx.strokeStyle = color;
      ctx.beginPath();
      for (let d = -rect.h; d < rect.w; d += HATCH_SPACING) {
        ctx.moveTo(rect.x + d + shift, rect.y + rect.h);
        ctx.lineTo(rect.x + d + shift + rect.h, rect.y);
      }
      ctx.stroke();
    }
    ctx.restore();
  }

  #outline(file: FileRect, palette: Palette): void {
    const ctx = this.#ctx;
    ctx.strokeStyle = palette.text;
    ctx.lineWidth = 2;
    ctx.strokeRect(file.x, file.y, Math.max(2, file.w), Math.max(2, file.h));
  }
}

// Leaves a one pixel gap between neighbours when the rectangle is large enough to afford it.
function inset(rect: Rect): Rect {
  const gx = rect.w > 3 ? 0.5 : 0;
  const gy = rect.h > 3 ? 0.5 : 0;
  return { x: rect.x + gx, y: rect.y + gy, w: rect.w - 2 * gx, h: rect.h - 2 * gy };
}
