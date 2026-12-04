// Advances the time-lapse while it is playing. A plain class driven by an injected timer.
import { tick } from "../state/actions";
import type { AppState, Store } from "../state/store";

export interface Timers {
  setInterval: (callback: () => void, ms: number) => unknown;
  clearInterval: (handle: unknown) => void;
}

export const FRAME_INTERVAL_MS = 600;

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
