// Draws the time-lapse on a canvas while someone can see it, and moves it on while it plays. It
// reads the frame from a source outside React, so nothing that changes per frame passes through React.
import type { Theme } from "../design/tokens";
import type { Scenario } from "../generated/report";
import { FrameLoop } from "../water/frameLoop";
import type { Attach } from "../water/useRenderer";
import { paint, SKINS } from "./paint";
import { BasinPlan, mergesAt } from "./plan";

/** CSS pixels of a cell. */
const CELL = 3;
/** Seconds a change takes, and seconds the picture then rests while the time-lapse plays. */
const WRITE = { change: 0.5, rest: 0.05 } as const;
const MERGE = { change: 1.5, rest: 1.2 } as const;
/** Without motion a frame is shown at once and stays this long. */
const STILL = { change: 0, rest: 0.8 } as const;

export interface BasinState {
  readonly frame: number;
  readonly playing: boolean;
  readonly theme: Theme;
  readonly reducedMotion: boolean;
}

export interface BasinSource {
  readonly scenario: Scenario;
  readonly read: () => BasinState;
  readonly subscribe: (listener: () => void) => () => void;
  /** The time-lapse plays and the frame on the screen has been seen. */
  readonly next: () => void;
}

export class BasinView {
  readonly #canvas: HTMLCanvasElement;
  readonly #source: BasinSource;
  readonly #loop = new FrameLoop((seconds) => {
    this.#draw(seconds);
  });
  readonly #sizes = new ResizeObserver(() => {
    this.#plan = null;
    this.#wake();
  });
  readonly #sight = new IntersectionObserver((entries) => {
    this.#seen = (entries.at(-1)?.intersectionRatio ?? 0) > 0;
    this.#wake();
  });
  readonly #unsubscribe: () => void;
  #plan: BasinPlan | null = null;
  #image: ImageData | null = null;
  #seen = false;
  #frame: number;
  /** Seconds since the change to this frame began, and since the start. Infinite after a jump. */
  #age = Number.POSITIVE_INFINITY;
  #time = 0;

  constructor(canvas: HTMLCanvasElement, source: BasinSource) {
    this.#canvas = canvas;
    this.#source = source;
    this.#frame = source.read().frame;
    this.#sizes.observe(canvas);
    this.#sight.observe(canvas);
    document.addEventListener("visibilitychange", this.#wake);
    this.#unsubscribe = source.subscribe(this.#wake);
  }

  dispose(): void {
    this.#loop.stop();
    this.#sizes.disconnect();
    this.#sight.disconnect();
    document.removeEventListener("visibilitychange", this.#wake);
    this.#unsubscribe();
  }

  readonly #wake = (): void => {
    const { frame, playing, reducedMotion } = this.#source.read();
    if (frame !== this.#frame) {
      // Only a step forward has a change to show. A jump shows the frame as it is.
      this.#age = frame === this.#frame + 1 ? 0 : Number.POSITIVE_INFINITY;
      this.#frame = frame;
    }
    if (this.#seen && !document.hidden) this.#loop.run(playing || !reducedMotion);
    else this.#loop.stop();
  };

  #fit(): BasinPlan {
    if (this.#plan) return this.#plan;
    const width = Math.max(1, Math.round(this.#canvas.clientWidth / CELL));
    const height = Math.max(1, Math.round(this.#canvas.clientHeight / CELL));
    this.#canvas.width = width;
    this.#canvas.height = height;
    this.#image = new ImageData(width, height);
    this.#plan = new BasinPlan(this.#source.scenario, width, height);
    return this.#plan;
  }

  #draw(seconds: number): void {
    const { theme, playing, reducedMotion } = this.#source.read();
    const merges = mergesAt(this.#source.scenario, this.#frame);
    const pace = reducedMotion ? STILL : merges ? MERGE : WRITE;
    // A frame that was jumped to is complete, and rests from now on.
    this.#age = this.#age === Number.POSITIVE_INFINITY ? pace.change : this.#age + seconds;
    if (!reducedMotion) this.#time += seconds;
    const plan = this.#fit();
    const progress = pace.change === 0 ? 1 : Math.min(1, this.#age / pace.change);
    const image = this.#image;
    if (image) {
      const { width, height } = image;
      const pixels = { data: new Uint32Array(image.data.buffer), width, height };
      paint(pixels, plan.at(this.#frame, progress), progress, this.#time, SKINS[theme]);
      this.#canvas.getContext("2d")?.putImageData(image, 0, 0);
    }
    if (playing && this.#age >= pace.change + pace.rest) this.#source.next();
  }
}

export const attachBasin: Attach<HTMLCanvasElement, BasinSource> = (canvas, source) => {
  const view = new BasinView(canvas, source);
  return () => {
    view.dispose();
  };
};
