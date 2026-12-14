// Draws one frame of the table time-lapse on a canvas. A plain class: React only owns its lifecycle.
import { sedimentGrain, sedimentInk, type Palette } from "../design/tokens";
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
  | "stroke"
  | "setLineDash"
  | "lineDashOffset"
  | "fillStyle"
  | "strokeStyle"
  | "lineWidth"
>;

export const FIRST_FRAME_MARK = "tidewater:hero-first-frame";

/** Distance between two rows of grains, and the length of a grain and of the gap after it. */
const GRAIN_ROW = 3;
const GRAIN_DASH = 2;
const MIN_TEXTURE_SIDE = 5;

/** Corner to corner of a rectangle: how far a ripple from its center must reach, times two. */
function reach(rect: Rect): number {
  return Math.hypot(rect.w, rect.h);
}

export class TimelapseRenderer {
  readonly #ctx: DrawContext;
  readonly #onFirstFrame: () => void;
  #width = 0;
  #height = 0;
  #ratio = 1;
  #layout: BandLayout[] = [];
  /** What the layout was computed for. A hover or a theme change draws again on the same layout. */
  #laidOut: { partitions: readonly PartitionState[]; maxBytes: number } | null = null;
  #drawn = false;
  /** Texture colors by fill, so the search for a grain color runs once per fill and theme. */
  readonly #grains = new Map<string, readonly [string, string]>();

  constructor(ctx: DrawContext, onFirstFrame: () => void) {
    this.#ctx = ctx;
    this.#onFirstFrame = onFirstFrame;
  }

  /** Sets the drawing size in CSS pixels and the device pixel ratio of the backing store. */
  resize(width: number, height: number, ratio: number): void {
    this.#width = width;
    this.#height = height;
    this.#ratio = ratio;
    this.#laidOut = null;
  }

  #layOut(scene: Scene): void {
    const { partitions, maxBytes } = scene;
    if (this.#laidOut?.partitions === partitions && this.#laidOut.maxBytes === maxBytes) return;
    this.#layout = layoutBands(partitions, this.#width, this.#height, maxBytes);
    this.#laidOut = { partitions, maxBytes };
  }

  draw(scene: Scene): void {
    const ctx = this.#ctx;
    this.#layOut(scene);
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
      if (file.file[3] > 0) this.#sediment(inner, file.file, this.#texture(palette, fill, !focused));
    }
    if (focused) {
      ctx.strokeStyle = palette.text;
      ctx.lineWidth = 2;
      ctx.strokeRect(band.band.x + 1, band.band.y + 1, band.band.w - 2, band.band.h - 2);
    }
    const hovered = band.files.find((f) => f.file[0] === scene.hoverFileId);
    if (hovered) this.#outline(hovered, palette);
  }

  /** The filled part of a band and the size of a ripple that covers it, for the overlay above the canvas. */
  bandCenter(partition: string): { x: number; y: number; size: number } | null {
    const band = this.#layout.find((b) => b.partition === partition)?.band;
    return band ? { x: band.x + band.w / 2, y: band.y + band.h / 2, size: reach(band) } : null;
  }

  #texture(palette: Palette, fill: string, muted: boolean): readonly [string, string] {
    const key = `${fill}|${palette.sedimentDark}|${String(muted)}`;
    let colors = this.#grains.get(key);
    if (!colors) {
      colors = [sedimentInk(palette, fill), sedimentGrain(palette, fill, muted)];
      this.#grains.set(key, colors);
    }
    return colors;
  }

  /**
   * The delete burden of a file, as sediment at its bottom: the share of the rectangle equal to
   * its share of deleted rows. A full-strength line marks the top of the share, which is the
   * quantity; rows of fine grains in a quiet color fill it, each row shifted against the last.
   */
  #sediment(rect: Rect, file: FileBox, [ink, grain]: readonly [string, string]): void {
    if (rect.w < MIN_TEXTURE_SIDE || rect.h < MIN_TEXTURE_SIDE) return;
    const ctx = this.#ctx;
    const share = Math.min(1, file[3] / Math.max(1, file[2]));
    const top = rect.y + rect.h * (1 - share);
    const bottom = rect.y + rect.h;
    ctx.lineWidth = 1;
    ctx.strokeStyle = grain;
    ctx.setLineDash([GRAIN_DASH, GRAIN_DASH]);
    for (const shift of [0, GRAIN_DASH]) {
      ctx.lineDashOffset = shift;
      ctx.beginPath();
      for (let y = top + GRAIN_ROW * (shift === 0 ? 1 : 2); y < bottom; y += 2 * GRAIN_ROW) {
        ctx.moveTo(rect.x, y);
        ctx.lineTo(rect.x + rect.w, y);
      }
      ctx.stroke();
    }
    ctx.setLineDash([]);
    ctx.lineDashOffset = 0;
    ctx.strokeStyle = ink;
    ctx.beginPath();
    ctx.moveTo(rect.x, top + 0.5);
    ctx.lineTo(rect.x + rect.w, top + 0.5);
    ctx.stroke();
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
