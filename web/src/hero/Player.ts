// Advances the time-lapse while it is playing. A plain class driven by an injected timer.
import { tick } from "../state/actions";
import type { AppState, Store } from "../state/store";

export interface Timers {
  setInterval: (callback: () => void, ms: number) => unknown;
  clearInterval: (handle: unknown) => void;
}

export const FRAME_INTERVAL_MS = 600;

type FrameWindow = Pick<Window, "setInterval" | "clearInterval" | "requestAnimationFrame">;

/**
 * Timers of a window whose callback runs at the start of the next animation frame. A step of the
 * time-lapse then updates the page and draws the canvas inside one frame, instead of delaying the
 * frame the timer happened to fire in and the one after it. At most one callback waits for a
 * frame, so a tab that was hidden does not run a burst of steps when it is shown again.
 */
export function frameAlignedTimers(win: FrameWindow): Timers {
  return {
    setInterval: (callback, ms) => {
      let waiting = false;
      return win.setInterval(() => {
        if (waiting) return;
        waiting = true;
        win.requestAnimationFrame(() => {
          waiting = false;
          callback();
        });
      }, ms);
    },
    clearInterval: (handle) => {
      win.clearInterval(handle as number);
    },
  };
}

export class Player {
  readonly #store: Store<AppState>;
  readonly #timers: Timers;
  #handle: unknown = null;

  constructor(store: Store<AppState>, timers: Timers) {
    this.#store = store;
    this.#timers = timers;
  }

  /** Starts following the store. Returns a function that stops it. */
  attach(): () => void {
    const sync = () => {
      const playing = this.#store.getSnapshot().hero.playing;
      if (playing && this.#handle === null) {
        this.#handle = this.#timers.setInterval(() => {
          this.#store.update(tick());
        }, FRAME_INTERVAL_MS);
      } else if (!playing && this.#handle !== null) {
        this.#timers.clearInterval(this.#handle);
        this.#handle = null;
      }
    };
    const unsubscribe = this.#store.subscribe(sync);
    sync();
    return () => {
      unsubscribe();
      if (this.#handle !== null) this.#timers.clearInterval(this.#handle);
      this.#handle = null;
    };
  }
}
