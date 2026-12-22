// What happens on the water, without any drawing: time, the calm after a compaction, the camera,
// and the drops that disturb the ripple fields. Everything is a function of the inputs and the
// time they came at, so the same inputs and time always give the same picture.
import type { FileLayout } from "./files";
import { EYE, type Point } from "./stage";

/** Seconds of one step of the ripple fields. */
const STEP = 1 / 60;
/** Seconds a burst ring lives. */
const RING_LIFE = 4;
const MAX_DROPS = 40;
const LONG_AGO = -99;

export const MAX_RINGS = 6;

/** Part of the sea with ripples: x, z, width and depth in world units. */
export const PATCH = [-15, 2.5, 30, 21] as const;

/** A push on a ripple field: place from 0 to 1, radius and force. */
export type Drop = readonly [number, number, number, number];

/** Moves the two ripple fields on by one step, with at most one drop each. */
export type StepFields = (sea: Drop | undefined, glass: Drop | undefined) => void;

interface Ring {
  readonly at: Point;
  readonly since: number;
  /** When its shock went through the headline. */
  readonly shock: number;
}

/** A value on its way to a target. Its course does not depend on how often it is read. */
class Ease {
  #from: number;
  #to: number;
  #since = 0;
  readonly #rate: number;

  constructor(value: number, rate: number) {
    this.#from = value;
    this.#to = value;
    this.#rate = rate;
  }

  at(time: number): number {
    return this.#to + (this.#from - this.#to) * Math.exp(-this.#rate * (time - this.#since));
  }

  aim(target: number, time: number): void {
    this.#from = this.at(time);
    this.#to = target;
    this.#since = time;
  }

  finish(): void {
    this.#from = this.#to;
  }
}

function seaDrop([x, z]: Point, radius: number, force: number): Drop {
  return [(x - PATCH[0]) / PATCH[2], (z - PATCH[1]) / PATCH[3], radius, force];
}

export class Timeline {
  now = 0;
  compacted = false;
  compactAt = LONG_AGO;
  splitAt = LONG_AGO;
  splash: { at: Point; since: number } = { at: [0, 0], since: LONG_AGO };
  layout: FileLayout = { boxes: [], berths: [] };
  #rings: Ring[] = [];
  #steps = 0;
  #later: { readonly due: number; readonly drop: Drop }[] = [];
  #sea: Drop[] = [];
  #glass: Drop[] = [];
  readonly #chop = new Ease(1, 1.3);
  readonly #eyeX = new Ease(0, 2.2);
  readonly #eyeY = new Ease(EYE, 2.2);

  /** 1 while the files are fragmented and the sea is restless, 0 when it has calmed down. */
  get chop(): number {
    return this.#chop.at(this.now);
  }

  get eye(): Point {
    return [this.#eyeX.at(this.now), this.#eyeY.at(this.now)];
  }

  /** The rings still spreading, newest first. */
  get rings(): readonly Ring[] {
    return this.#rings.filter((ring) => this.now - ring.since <= RING_LIFE);
  }

  /** Moves to a later time and runs the ripple steps on the way. */
  advance(time: number, step: StepFields): void {
    this.now = time;
    // The small margin keeps 1/60 added up n times at step n.
    const target = Math.floor(time / STEP + 1e-6);
    while (this.#steps < target) {
      this.#steps += 1;
      this.#release(this.#steps * STEP);
      step(this.#sea.shift(), this.#glass.shift());
    }
  }

  /** A burst can leave the headline alone, for one that nobody asked for. */
  burst(shock = true): void {
    if (this.compacted) return;
    this.#turn(true);
    this.compactAt = this.now;
    for (const { x, z } of this.layout.berths) {
      this.#rings.unshift({ at: [x, z], since: this.now, shock: shock ? this.now : LONG_AGO });
      this.#later.push({ due: this.now + 0.85, drop: seaDrop([x, z], 1.1, 0.5) });
    }
    this.#rings.length = Math.min(this.#rings.length, MAX_RINGS);
  }

  split(): void {
    if (!this.compacted) return;
    this.#turn(false);
    this.splitAt = this.now;
    for (const box of this.layout.boxes) {
      if (box.merged) continue;
      this.#later.push({ due: this.now + box.seed * 1.1 + 0.6, drop: seaDrop([box.x, box.z], 0.34, -0.42) });
    }
  }

  /** Turns the camera a little toward a point of the screen, -1 to 1 on both axes. */
  look(x: number, y: number): void {
    this.#eyeX.aim(x * 0.55, this.now);
    this.#eyeY.aim(EYE - y * 0.16, this.now);
  }

  /** The wake of a pointer that moved some pixels. */
  wake(screen: Point, sea: Point | null, pixels: number): void {
    this.#push(this.#glass, [...screen, 0.035, -Math.min(0.3, pixels * 0.006)]);
    if (sea) this.#push(this.#sea, seaDrop(sea, 0.42, -Math.min(0.2, pixels * 0.005)));
  }

  press(screen: Point, sea: Point | null): void {
    this.#push(this.#glass, [...screen, 0.06, -0.7]);
    if (!sea) return;
    this.splash = { at: sea, since: this.now };
    this.#push(this.#sea, seaDrop(sea, 0.6, -0.9));
  }

  /** Ends every movement at once and keeps the state it was leading to. */
  settle(): void {
    this.compactAt = LONG_AGO;
    this.splitAt = LONG_AGO;
    this.splash = { at: [0, 0], since: LONG_AGO };
    this.#rings = [];
    this.#later = [];
    this.#sea = [];
    this.#glass = [];
    for (const ease of [this.#chop, this.#eyeX, this.#eyeY]) ease.finish();
  }

  #turn(compacted: boolean): void {
    this.compacted = compacted;
    this.#chop.aim(compacted ? 0 : 1, this.now);
  }

  #release(time: number): void {
    this.#later = this.#later.filter(({ due, drop }) => {
      if (due > time) return true;
      this.#push(this.#sea, drop);
      return false;
    });
  }

  #push(queue: Drop[], drop: Drop): void {
    if (queue.length < MAX_DROPS) queue.push(drop);
  }
}
