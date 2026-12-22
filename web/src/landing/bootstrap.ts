// Wires the landing page to what is outside React: the theme, the motion preference and the water.
import { rememberTheme, startingTheme } from "../design/theme";
import { applyTheme } from "../design/tokens";
import type { Scenario } from "../generated/report";
import { installFavicon } from "../shell/favicon";
import { applyWaterColors, edgeMask } from "../water/css";
import type { FileGroup } from "../water/files";
import { Water } from "../water/water";
import { LandingController } from "./controller";
import { atRest, type LandingStore } from "./store";

/** The compaction plays once by itself, this long after the first frame: time to read what is there. */
const FIRST_BURST_MS = 6000;

const PAUSED = "tidewater:water-paused";

export interface LandingSetup {
  readonly store: LandingStore;
  readonly window: Window & typeof globalThis;
  readonly scenario: Scenario | null;
  readonly files: readonly FileGroup[];
}

function followTheme({ store, window: win }: LandingSetup, water: Water): void {
  const root = win.document.documentElement;
  const show = () => {
    const { theme } = store.getSnapshot();
    applyTheme(root, theme);
    applyWaterColors(root, theme);
  };
  let shown = store.getSnapshot().theme;
  show();
  store.subscribe(() => {
    const { theme } = store.getSnapshot();
    if (theme === shown) return;
    shown = theme;
    show();
    water.setTheme(theme);
    rememberTheme(win, theme);
  });
}

/** Whether the reader has paused the water on this visit. Storage can be switched off in the browser. */
function pausedBefore(win: Window): boolean {
  try {
    return win.sessionStorage.getItem(PAUSED) === "yes";
  } catch {
    return false;
  }
}

function rememberPause(win: Window, paused: boolean): void {
  try {
    win.sessionStorage.setItem(PAUSED, paused ? "yes" : "no");
  } catch {
    // Without storage the choice holds until the page is left.
  }
}

function followMotion({ store, window: win }: LandingSetup, water: Water): void {
  win.matchMedia("(prefers-reduced-motion: reduce)").addEventListener("change", ({ matches }) => {
    store.update((state) => ({
      ...state,
      reducedMotion: matches,
      lapse: { ...state.lapse, playing: state.lapse.playing && !matches },
    }));
  });
  let shown = store.getSnapshot();
  store.subscribe(() => {
    const [last, now] = [shown, store.getSnapshot()];
    shown = now;
    if (atRest(last) !== atRest(now)) water.setReducedMotion(atRest(now));
    if (last.waterPaused !== now.waterPaused) rememberPause(win, now.waterPaused);
  });
}

/** Shows the compaction once to a reader who is still looking at the hero and has not started it. */
function playOnce({ store, window: win, files }: LandingSetup, controller: LandingController): void {
  if (files.length === 0 || atRest(store.getSnapshot())) return;
  let touched = false;
  const start = () => {
    stop();
    const watched = !win.document.hidden && win.scrollY < win.innerHeight / 4;
    if (!touched && watched && store.getSnapshot().water === "running") controller.playCompaction();
  };
  let waiting = true;
  const stop = store.subscribe(() => {
    const { compacted, water } = store.getSnapshot();
    touched ||= compacted;
    if (!waiting || water !== "running") return;
    waiting = false;
    // The water has asked for this frame already. A hidden tab gets it when it is shown.
    win.requestAnimationFrame(() => win.setTimeout(start, FIRST_BURST_MS));
  });
}

export function startLanding(setup: LandingSetup): { water: Water; controller: LandingController } {
  const { store, window: win, scenario, files } = setup;
  const theme = startingTheme(win);
  const reducedMotion = win.matchMedia("(prefers-reduced-motion: reduce)").matches;
  // The time-lapse plays by itself when it is first seen: it draws only while it is on the screen.
  const waterPaused = pausedBefore(win);
  const lapse = { frame: 0, playing: !reducedMotion && !waterPaused };
  store.update((state) => ({ ...state, theme, reducedMotion, waterPaused, lapse }));
  const water = new Water({ theme, reducedMotion: atRest(store.getSnapshot()) });
  water.setFiles(files);
  water.mode.subscribe(() => {
    const mode = water.mode.getSnapshot();
    store.update((state) => (state.water === mode ? state : { ...state, water: mode }));
  });
  const controller = new LandingController({
    store,
    water,
    scenario,
    writeClipboard: (text) => win.navigator.clipboard.writeText(text),
  });
  followTheme(setup, water);
  followMotion(setup, water);
  playOnce(setup, controller);
  win.document.documentElement.style.setProperty("--water-edge", edgeMask());
  installFavicon(win.document);
  return { water, controller };
}
