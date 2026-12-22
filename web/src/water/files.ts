// Lays the files of a table out as boxes on the sea. The volume of a box is proportional to its
// bytes, so the small files of a partition hold what their merged file holds.
import { LENS, type Point } from "./stage";

/** The files of one partition in bytes, before and after a compaction. */
export interface FileGroup {
  readonly small: readonly number[];
  readonly merged: readonly number[];
}

export interface Box {
  readonly x: number;
  readonly z: number;
  readonly merged: boolean;
  /** 0 to 1. Decides turn, wobble and the moment the box moves. */
  readonly seed: number;
  /** Width, height and depth. */
  readonly size: readonly [number, number, number];
}

/** The water one partition floats on. */
export interface Berth {
  readonly x: number;
  readonly z: number;
  readonly width: number;
  readonly depth: number;
}

export interface FileLayout {
  readonly boxes: readonly Box[];
  readonly berths: readonly Berth[];
}

type Size = readonly [number, number, number];

const MERGED_SHAPE: Size = [2.5, 1, 1.3];

/** A repeatable number from 0 to 1. */
function random(n: number): number {
  return Math.abs(Math.sin(n * 12.9898) * 43758.5453) % 1;
}

function mix(a: number, b: number, t: number): number {
  return a + (b - a) * t;
}

/** A box of the given proportions and volume. */
function sized([w, h, d]: Size, volume: number): Size {
  const scale = Math.cbrt(volume / (w * h * d));
  return [w * scale, h * scale, d * scale];
}

function berth(index: number, count: number, aspect: number): Berth {
  const tall = aspect < 1;
  const at = count > 1 ? index / (count - 1) : 0.5;
  const share = 2 / Math.max(2, count);
  const half = (z: number) => (z * aspect) / LENS;
  if (tall)
    return { x: mix(-0.2, 0.25, at), z: mix(8.6, 12.6, at), width: half(8.6) * 1.5, depth: 2.4 * share };
  const z = mix(9.8, 10.6, at);
  return { x: half(z) * mix(-0.47, 0.5, at), z, width: half(10) * 0.66 * share, depth: 3.8 };
}

/** The place of small file i of n: a loose grid of about five columns to three rows. */
function smallPlace(home: Berth, i: number, n: number, key: number): Point {
  const columns = Math.ceil(Math.sqrt((n * 5) / 3));
  const rows = Math.ceil(n / columns);
  const column = i % columns;
  const row = Math.floor(i / columns);
  const across = (column + 0.5) / columns - 0.5 + (random(key + 70) - 0.5) * 0.09;
  const along = (row + 0.5) / rows - 0.5 + (random(key + 40) - 0.5) * 0.12;
  return [home.x + (across + (row - (rows - 1) / 2) * 0.035) * home.width, home.z + along * home.depth];
}

function sum(values: readonly number[]): number {
  return values.reduce((a, b) => a + b, 0);
}

export function layoutFiles(groups: readonly FileGroup[], aspect: number): FileLayout {
  const berths = groups.map((_, g) => berth(g, groups.length, aspect));
  const largest = Math.max(1, ...groups.map((group) => Math.max(sum(group.small), sum(group.merged))));
  // The fullest partition takes the room of fifteen boxes of this side.
  const side = aspect < 1 ? 0.42 : 0.64;
  const perByte = (15 * side ** 3) / largest;
  let key = 0;
  const boxes = berths.flatMap((home, g) => {
    const { small, merged } = groups[g] ?? { small: [], merged: [] };
    const loose = small.map((bytes, i): Box => {
      key += 1;
      const [x, z] = smallPlace(home, i, small.length, key);
      const shape: Size = [mixShape(key * 3), mixShape(key * 3 + 1), mixShape(key * 3 + 2)];
      return { x, z, merged: false, seed: random(key + 9), size: sized(shape, bytes * perByte) };
    });
    const solid = merged.map((bytes, i): Box => {
      const x = home.x + ((i + 0.5) / merged.length - 0.5) * home.width;
      return {
        x,
        z: home.z,
        merged: true,
        seed: mix(0.2, 0.82, g / Math.max(1, berths.length - 1)),
        size: sized(MERGED_SHAPE, bytes * perByte),
      };
    });
    return [...loose, ...solid];
  });
  return { boxes, berths };
}

function mixShape(n: number): number {
  return mix(0.78, 1.22, random(n));
}
