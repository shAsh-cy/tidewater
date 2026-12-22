// Where every file of the time-lapse is, in cells. Each partition is a basin and each file a block
// whose area is its bytes. Everything is computed from the scenario, a frame and how far the change
// to that frame has come, so a frame looks the same however it was reached.
import type { FileBox, Frame, Scenario } from "../generated/report";
import { isSmall } from "./size";

/** Cells between two basins, and around the blocks of a basin. */
export const GAP = 5;
const MARGIN = 2;
/** Rows of small files. */
const ROWS = 4;

export interface Block {
  readonly id: number;
  readonly x: number;
  readonly y: number;
  readonly w: number;
  readonly h: number;
  readonly small: boolean;
  /** Delete files that apply to this file: they name rows of it that a reader has to skip. */
  readonly deletes: number;
}

/** A block on the screen during a change. */
export interface Shown extends Block {
  /** 0 is solid, 1 is gone. */
  readonly gone: number;
  /** The block falls into the water, and splashes when it lands. */
  readonly falls: boolean;
}

export interface BasinPicture {
  readonly top: number;
  readonly height: number;
  /** Rows of water, counted from the bottom. */
  readonly level: number;
  /** How much the water is stirred, 0 to 1. */
  readonly stir: number;
  readonly blocks: readonly Shown[];
}

export function smoothstep(from: number, to: number, value: number): number {
  const t = Math.min(1, Math.max(0, (value - from) / (to - from)));
  return t * t * (3 - 2 * t);
}

const easeOut = (t: number) => 1 - (1 - t) ** 3;
const lerp = (a: number, b: number, t: number) => a + (b - a) * t;

const NO_FILES: readonly FileBox[] = [];

/** The files of one partition at a frame. */
export function filesOf(frame: Frame | undefined, partition: string): readonly FileBox[] {
  return frame?.partitions.find((p) => p.partition === partition)?.files ?? NO_FILES;
}

const bytesOf = (files: readonly FileBox[]) => files.reduce((sum, file) => sum + file[1], 0);

/** The names of all partitions of a scenario, in the order they appear. */
export function partitionNames(scenario: Scenario): readonly string[] {
  return [...new Set(scenario.frames.flatMap((frame) => frame.partitions.map((p) => p.partition)))];
}

/** The first frame with the most files: the moment to show where nothing plays. */
export function fullestFrame({ frames }: Scenario): number {
  const counts = frames.map((frame) => frame.partitions.reduce((sum, p) => sum + p.files.length, 0));
  return Math.max(0, counts.indexOf(Math.max(...counts)));
}

/** Where a time-lapse begins. It plays from the first frame, or rests on the fullest one. */
export function beginning(scenario: Scenario | null, still: boolean): { frame: number; playing: boolean } {
  return { frame: still && scenario ? fullestFrame(scenario) : 0, playing: !still };
}

/** Whether a frame replaced files of some partition by other files: a compaction, not a write. */
export function mergesAt(scenario: Scenario, index: number): boolean {
  const step = scenario.frames[index]?.step;
  return step?.op === "compact" && step.outcome === "committed" && index > 0;
}

/** Large files stand first, over the full height. Small ones follow in rows, each in the shortest. */
function pack(files: readonly FileBox[], target: number, height: number, cellsPerByte: number): Block[] {
  const row = Math.floor((height - MARGIN * 2 - (ROWS - 1)) / ROWS);
  const full = row * ROWS + ROWS - 1;
  const bottom = height - MARGIN;
  const block = (file: FileBox, x: number, y: number, h: number, small: boolean): Block => {
    const w = Math.max(1, Math.round((file[1] * cellsPerByte) / h));
    return { id: file[0], x, y, w, h, small, deletes: file[4] };
  };
  const ordered = [...files].sort((a, b) => a[0] - b[0]);
  const blocks: Block[] = [];
  let x = MARGIN;
  for (const file of ordered.filter((f) => !isSmall(f, target))) {
    const placed = block(file, x, bottom - full, full, false);
    blocks.push(placed);
    x += placed.w + 1;
  }
  const ends = Array.from({ length: ROWS }, () => x);
  for (const file of ordered.filter((f) => isSmall(f, target))) {
    const r = ends.indexOf(Math.min(...ends));
    const placed = block(file, ends[r] ?? x, bottom - (r + 1) * row - r, row, true);
    blocks.push(placed);
    ends[r] = placed.x + placed.w + 1;
  }
  return blocks;
}

export class BasinPlan {
  readonly names: readonly string[];
  readonly basinHeight: number;
  readonly #scenario: Scenario;
  readonly #cellsPerByte: number;
  readonly #fullest: number;

  constructor(
    scenario: Scenario,
    readonly width: number,
    height: number,
  ) {
    this.#scenario = scenario;
    this.names = partitionNames(scenario);
    const count = Math.max(1, this.names.length);
    this.basinHeight = Math.floor((height - GAP * (count - 1)) / count);
    const all = scenario.frames.flatMap((frame) => frame.partitions.map((p) => p.files));
    this.#fullest = Math.max(scenario.target_file_size_bytes, ...all.map(bytesOf));
    this.#cellsPerByte = this.#largestScale(all);
  }

  /** The largest scale at which every frame fits. All files share it. */
  #largestScale(all: readonly (readonly FileBox[])[]): number {
    let fits = 0;
    let tooLarge = (this.width * this.basinHeight) / this.#fullest;
    for (let i = 0; i < 12; i += 1) {
      const scale = (fits + tooLarge) / 2;
      if (all.every((files) => this.#pack(files, scale).every((b) => b.x + b.w <= this.width - MARGIN)))
        fits = scale;
      else tooLarge = scale;
    }
    return fits;
  }

  #pack(files: readonly FileBox[], scale = this.#cellsPerByte): Block[] {
    return pack(files, this.#scenario.target_file_size_bytes, this.basinHeight, scale);
  }

  /** The cells a file of so many bytes should cover. */
  area(bytes: number): number {
    return bytes * this.#cellsPerByte;
  }

  /** The picture of a frame when the change that led to it is a part done, 0 to 1. */
  at(index: number, progress: number): BasinPicture[] {
    return this.names.map((name, k) => {
      const files = filesOf(this.#scenario.frames[index], name);
      const before = filesOf(this.#scenario.frames[index - 1], name);
      const bytes = lerp(bytesOf(before), bytesOf(files), easeOut(progress));
      const now = this.#pack(files);
      const changing = progress < 1;
      const was = changing ? this.#pack(before) : now;
      return {
        top: k * (this.basinHeight + GAP),
        height: this.basinHeight,
        level: (this.basinHeight - MARGIN) * (bytes / this.#fullest),
        stir: changing && !sameFiles(was, now) ? Math.exp(-progress * 3.2) : 0,
        blocks: changing ? between(was, now, progress, this.basinHeight) : now.map(settled),
      };
    });
  }
}

const settled = (block: Block): Shown => ({ ...block, gone: 0, falls: false });

function sameFiles(a: readonly Block[], b: readonly Block[]): boolean {
  return a.length === b.length && a.every((block, i) => block.id === b[i]?.id);
}

/** The blocks on the way from one frame to the next. A file in both frames moves to its new place. */
function between(was: readonly Block[], now: readonly Block[], t: number, height: number): Shown[] {
  const old = new Map(was.map((block) => [block.id, block]));
  const kept = new Set(now.map((block) => block.id));
  const left = was.filter((block) => !kept.has(block.id));
  const fresh = now.filter((block) => !old.has(block.id));
  const merging = left.length > 0 && fresh.length > 0;
  const arriving = now.map((block): Shown => {
    const from = old.get(block.id);
    if (from) return { ...settled(block), x: lerp(from.x, block.x, easeOut(t)) };
    if (merging) return { ...settled(block), gone: 1 - smoothstep(0.3, 0.8, t) };
    return { ...block, y: block.y - (1 - easeOut(t)) * height, gone: 0, falls: true };
  });
  return [...arriving, ...left.map((block) => leave(block, merging ? fresh : [], t))];
}

/** A file that goes: into the file that took its rows, or out of the picture. */
function leave(block: Block, into: readonly Block[], t: number): Shown {
  const [first] = into;
  if (!first) return { ...settled(block), gone: smoothstep(0, 1, t) };
  const last = into.at(-1) ?? first;
  const room = last.x + last.w - first.x - block.w;
  // The same order as before, drawn together over the width of the merged file.
  const goal = first.x + Math.max(0, Math.min(room, (block.x - first.x) * 0.86));
  return { ...settled(block), x: lerp(block.x, goal, easeOut(t)), gone: smoothstep(0.25, 0.9, t) };
}
