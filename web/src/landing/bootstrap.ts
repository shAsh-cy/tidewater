// Wires the landing page to what is outside React: the theme, the motion preference and the water.
import { rememberTheme, startingTheme } from "../design/theme";
import { applyTheme } from "../design/tokens";
import type { Scenario } from "../generated/report";
import { installFavicon } from "../shell/favicon";
import { applyWaterColors, edgeMask } from "../water/css";
import type { FileGroup } from "../water/files";
import { Water } from "../water/water";
import { LandingController } from "./controller";
import type { LandingStore } from "./store";

/** The compaction plays once by itself, this long after the page opened. */
const FIRST_BURST_MS = 3200;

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

function followMotion({ store, window: win }: LandingSetup, water: Water): void {
  win.matchMedia("(prefers-reduced-motion: reduce)").addEventListener("change", ({ matches }) => {
    store.update((state) => ({
      ...state,
      reducedMotion: matches,
      lapse: { ...state.lapse, playing: state.lapse.playing && !matches },
    }));
    water.setReducedMotion(matches);
  });
}

/** Shows the compaction once to a reader who is still looking at the hero and has not started it. */
function playOnce({ store, window: win, files }: LandingSetup, controller: LandingController): void {
  if (files.length === 0) return;
  let touched = false;
  const stop = store.subscribe(() => {
    touched ||= store.getSnapshot().compacted;
  });
  win.setTimeout(() => {
    stop();
    const atTop = win.scrollY < win.innerHeight / 4;
    if (!touched && atTop && store.getSnapshot().water === "running") controller.toggleFiles();
  }, FIRST_BURST_MS);
}

export function startLanding(setup: LandingSetup): { water: Water; controller: LandingController } {
  const { store, window: win, scenario, files } = setup;
  const theme = startingTheme(win);
  const reducedMotion = win.matchMedia("(prefers-reduced-motion: reduce)").matches;
  // The time-lapse plays by itself when it is first seen: it draws only while it is on the screen.
  const lapse = { frame: 0, playing: !reducedMotion };
  store.update((state) => ({ ...state, theme, reducedMotion, lapse }));
  const water = new Water({ theme, reducedMotion });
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
