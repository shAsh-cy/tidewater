// What the landing page can do. It changes the store, and tells the water, which lives outside React.
import type { BasinSource } from "../basin/BasinView";
import { otherTheme } from "../design/theme";
import type { Scenario } from "../generated/report";
import type { StoryState } from "../story/steps";
import type { Water } from "../water/water";
import { atRest, type LandingState, type LandingStore, type LapseState } from "./store";

/** A press this soon after the compaction has started by itself was meant to start it. */
const LATE_PRESS_MS = 1000;

export interface LandingDeps {
  readonly store: LandingStore;
  readonly water: Water;
  readonly scenario: Scenario | null;
  readonly writeClipboard: (text: string) => Promise<void>;
}

export class LandingController {
  readonly #deps: LandingDeps;
  #playedAt = Number.NEGATIVE_INFINITY;

  constructor(deps: LandingDeps) {
    this.#deps = deps;
  }

  #set(patch: Partial<LandingState>): void {
    this.#deps.store.update((state) => ({ ...state, ...patch }));
  }

  get #state(): LandingState {
    return this.#deps.store.getSnapshot();
  }

  toggleTheme(): void {
    this.#set({ theme: otherTheme(this.#state.theme) });
  }

  /** Compacts the files on the water, or breaks them up again. */
  toggleFiles(): void {
    if (performance.now() - this.#playedAt < LATE_PRESS_MS) return;
    const compacted = !this.#state.compacted;
    if (compacted) this.#deps.water.burst();
    else this.#deps.water.split();
    this.#set({ compacted });
  }

  /** Compacts the files without being asked, and so without a shock through the headline. */
  playCompaction(): void {
    this.#playedAt = performance.now();
    this.#deps.water.burst(false);
    this.#set({ compacted: true });
  }

  /** Pauses all that moves by itself. The time-lapse has a button of its own to go on. */
  toggleWater(): void {
    const { waterPaused, lapse } = this.#state;
    this.#set({ waterPaused: !waterPaused, lapse: { ...lapse, playing: lapse.playing && waterPaused } });
  }

  /** The menu of a phone covers the water, which rests until it closes. */
  setMenuOpen(open: boolean): void {
    this.#deps.water.setCovered(open);
  }

  #lapse(patch: Partial<LapseState>): void {
    this.#set({ lapse: { ...this.#state.lapse, ...patch } });
  }

  get #lastFrame(): number {
    return (this.#deps.scenario?.frames.length ?? 1) - 1;
  }

  /** Shows a frame and stops: the reader has taken over. */
  showFrame(frame: number): void {
    this.#lapse({ frame, playing: false });
  }

  /** Play and pause. After the last frame it starts again from the first. */
  togglePlaying(): void {
    const { frame, playing } = this.#state.lapse;
    this.#lapse({ playing: !playing, frame: !playing && frame === this.#lastFrame ? 0 : frame });
  }

  /** What the drawing of the time-lapse reads, and how it asks for the next frame. */
  basinSource(scenario: Scenario): BasinSource {
    const { store } = this.#deps;
    return {
      scenario,
      read: () => {
        const state = store.getSnapshot();
        return { ...state.lapse, theme: state.theme, reducedMotion: atRest(state) };
      },
      subscribe: store.subscribe,
      next: () => {
        const frame = Math.min(this.#state.lapse.frame + 1, this.#lastFrame);
        this.#lapse({ frame, playing: frame < this.#lastFrame });
      },
    };
  }

  showStory(story: StoryState): void {
    this.#set({ story });
  }

  async copy(text: string): Promise<void> {
    try {
      await this.#deps.writeClipboard(text);
      this.#set({ copy: "copied" });
    } catch {
      this.#set({ copy: "failed" });
    }
  }
}
