// The state of the landing page: only what can change while it is open. The evidence cannot.
import type { Theme } from "../design/tokens";
import { bindStore, createStore, type Store } from "../state/external";
import type { StoryState } from "../story/steps";
import type { WaterMode } from "../water/water";

export interface LapseState {
  readonly frame: number;
  readonly playing: boolean;
}

export interface LandingState {
  readonly theme: Theme;
  readonly reducedMotion: boolean;
  readonly water: WaterMode;
  /** Whether the files of the hero are compacted. */
  readonly compacted: boolean;
  readonly lapse: LapseState;
  readonly story: StoryState;
  readonly copy: "ready" | "copied" | "failed";
}

export const initialLanding: LandingState = {
  theme: "light",
  reducedMotion: false,
  water: "unavailable",
  compacted: false,
  lapse: { frame: 0, playing: false },
  story: { checks: false, step: 0 },
  copy: "ready",
};

export type LandingStore = Store<LandingState>;

export const { StoreContext, useStore } = bindStore(createStore(initialLanding));
