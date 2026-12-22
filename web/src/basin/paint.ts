// Paints the basins of a frame into the pixels of a small image, one pixel per cell.
import { palettes, type Theme } from "../design/tokens";
import { bayer } from "../water/dither";
import { rgb, WATER } from "../water/ramps";
import type { BasinPicture, Shown } from "./plan";

/** Colours as the 32-bit values of an image on a little-endian machine, which every browser runs on. */
export interface Skin {
  readonly air: number;
  readonly foam: number;
  readonly water: number;
  readonly deeper: number;
  readonly vein: number;
  readonly ink: number;
  /** Light, body and edge. */
  readonly small: readonly [number, number, number];
  readonly good: readonly [number, number, number];
}

export interface Pixels {
  readonly data: Uint32Array;
  readonly width: number;
  readonly height: number;
}

export function pack(hex: string): number {
  const [r, g, b] = rgb(hex);
  return ((255 << 24) | (b << 16) | (g << 8) | r) >>> 0;
}

function skin(theme: Theme): Skin {
  const { ramp, warm, deep, night, ink } = WATER[theme];
  const tone = (i: number) => pack(ramp[i] ?? "#000000");
  const shades = ([light, body, edge]: typeof warm) => [pack(light), pack(body), pack(edge)] as const;
  return {
    air: pack(palettes[theme].surface),
    foam: tone(night ? 1 : 0),
    water: tone(night ? 5 : 2),
    deeper: tone(night ? 6 : 3),
    vein: tone(night ? 4 : 1),
    ink: pack(ink),
    small: shades(warm),
    good: shades(deep),
  };
}

export const SKINS: Readonly<Record<Theme, Skin>> = { light: skin("light"), dark: skin("dark") };

/** How far down the water of each column begins. */
function surfaceOf(
  { height, level, stir }: BasinPicture,
  k: number,
  time: number,
  width: number,
): Float64Array {
  return Float64Array.from({ length: width }, (_, c) => {
    const calm = Math.sin(c * 0.07 + time * 1.3 + k) * 1.2 + Math.sin(c * 0.16 - time * 2.1) * 0.7;
    return height - level + calm + stir * Math.sin(c * 0.22 + stir * 12) * 3.2;
  });
}

/** Half the width of a vein, as a part of the way to the next one. */
const VEIN = 0.022;

/** The water of one basin: its surface moves with time, and more when it is stirred. */
function paintWater(to: Pixels, basin: BasinPicture, k: number, time: number, colors: Skin): void {
  const { data, width } = to;
  const { top, height, level } = basin;
  const surface = surfaceOf(basin, k, time, width);
  // Everything above the highest wave is air, and so is a basin without files.
  const crest = level > 0 ? Math.floor(Math.min(...surface)) : height;
  const highest = Math.min(height, Math.max(0, crest));
  data.fill(colors.air, top * width, (top + highest) * width);
  for (let r = highest; r < height; r += 1) {
    const bend = (Math.sin(r * 0.13 + time * 0.7) * 1.6 + k) / Math.PI + 0.5;
    const start = (top + r) * width;
    for (let c = 0; c < width; c += 1) {
      const depth = r - (surface[c] ?? 0);
      let color = colors.air;
      if (depth >= 1.2) {
        const threshold = bayer(c, r);
        const turn = c * (0.06 / Math.PI) + bend;
        if (threshold > 0.5 && Math.abs(turn - Math.floor(turn) - 0.5) < VEIN) color = colors.vein;
        else color = threshold < (depth / height) * 1.5 - 0.1 ? colors.deeper : colors.water;
      } else if (depth >= 0) color = colors.foam;
      data[start + c] = color;
    }
  }
}

/** A delete file hangs from the upper edge of its data file as a notch of so many cells, with room beside it. */
const NOTCH = { width: 2, height: 4, step: 4 } as const;

/** Whether a cell belongs to a notch. There is one for each delete file, as many as the block has room for. */
function notched({ w, deletes }: Shown, c: number, r: number): boolean {
  if (deletes === 0 || r >= NOTCH.height) return false;
  const shown = Math.min(deletes, Math.max(1, Math.floor((w - 1) / NOTCH.step)));
  return c >= 2 && (c - 2) % NOTCH.step < NOTCH.width && Math.floor((c - 2) / NOTCH.step) < shown;
}

function shade(block: Shown, c: number, r: number, threshold: number, colors: Skin): number {
  const [light, body, edge] = block.small ? colors.small : colors.good;
  if (r === 0 || c === 0 || r === block.h - 1 || c === block.w - 1 || notched(block, c, r)) return edge;
  return threshold < 1.1 - (r + 1) / block.h ? light : body;
}

function paintBlock(to: Pixels, { top, height }: BasinPicture, block: Shown, colors: Skin): void {
  const [left, up] = [Math.round(block.x), Math.round(block.y)];
  for (let r = Math.max(0, -up); r < block.h && up + r < height; r += 1) {
    for (let c = 0; c < block.w; c += 1) {
      const threshold = bayer(left + c, up + r);
      // Cells of a file that goes away drift apart before they vanish.
      if (threshold < block.gone) continue;
      const drift = block.gone * (threshold - 0.5) * 9;
      const x = left + c + Math.round(drift);
      const y = up + r - Math.round(block.gone * threshold * 6);
      if (x < 0 || x >= to.width || y < 0 || y >= height) continue;
      to.data[(top + y) * to.width + x] = shade(block, c, r, threshold, colors);
    }
  }
}

/** Drops thrown up where a file falls in. Their paths depend on the file and the progress only. */
function paintSpray(to: Pixels, basin: BasinPicture, block: Shown, progress: number, color: number): void {
  const surface = basin.height - basin.level;
  for (let i = 0; i < 12; i += 1) {
    const chance = Math.abs(Math.sin((block.id * 31 + i + 1) * 12.9898) * 43758.5453) % 1;
    const x = Math.round(block.x + block.w / 2 + (chance - 0.5) * 48 * progress);
    const y = Math.round(surface - (12 + chance * 26) * progress + 40 * progress * progress);
    if (x < 0 || x >= to.width || y < 0 || y > Math.min(surface + 1, basin.height - 1)) continue;
    to.data[(basin.top + y) * to.width + x] = color;
  }
}

/** A line around the basin a reader has picked. */
export function outline({ data, width }: Pixels, { top, height }: BasinPicture, { ink }: Skin): void {
  const last = top + height - 1;
  data.fill(ink, top * width, (top + 1) * width);
  data.fill(ink, last * width, (last + 1) * width);
  for (let r = top; r < last; r += 1) data[r * width] = data[(r + 1) * width - 1] = ink;
}

/** Paints all basins. The rows between two basins stay as they are, clear. */
export function paint(
  to: Pixels,
  basins: readonly BasinPicture[],
  progress: number,
  time: number,
  colors: Skin,
): void {
  basins.forEach((basin, k) => {
    paintWater(to, basin, k, time, colors);
    for (const block of basin.blocks) {
      paintBlock(to, basin, block, colors);
      if (block.falls) paintSpray(to, basin, block, progress, colors.foam);
    }
  });
}
