// Asks the browser for animation frames, one after the other or one at a time.

/** Longest step of time in seconds. After a stall the water goes on, it does not catch up. */
const LONGEST = 0.05;

/** Seconds to move on, and the real time since the last frame in ms when the loop is running. */
type Draw = (seconds: number, elapsed: number | null) => void;

export class FrameLoop {
  readonly #draw: Draw;
  #request = 0;
  #continuous = false;
  #last: number | null = null;

  constructor(draw: Draw) {
    this.#draw = draw;
  }

  /** Draws from the next frame on: on every frame, or once. */
  run(continuous: boolean): void {
    this.#continuous = continuous;
    if (this.#request === 0) this.#request = requestAnimationFrame(this.#tick);
  }

  stop(): void {
    cancelAnimationFrame(this.#request);
    this.#request = 0;
    this.#last = null;
  }

  readonly #tick = (now: number): void => {
    const elapsed = this.#continuous && this.#last !== null ? Math.max(0, now - this.#last) : null;
    this.#last = this.#continuous ? now : null;
    // Asked for before drawing, so that a stop() while drawing also ends the loop.
    this.#request = this.#continuous ? requestAnimationFrame(this.#tick) : 0;
    this.#draw(Math.min(LONGEST, (elapsed ?? 0) / 1000), elapsed);
  };
}
