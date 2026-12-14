// Wires the page to the things outside React: theme, motion preference, the URL hash, file drops
// and the playback timer. Called once from main.tsx with the window passed in.
import type { Validators } from "../data/parse";
import { installLoopGuard, installRipple } from "../design/motion";
import { applyTheme } from "../design/tokens";
import { faviconHref } from "../design/water";
import { frameAlignedTimers, Player } from "../hero/Player";
import { setReducedMotion, setTheme, setView } from "../state/actions";
import { VIEW_IDS, type AppState, type Store, type ViewId } from "../state/store";
import { Controller } from "./controller";

export function viewFromHash(hash: string): ViewId {
  const name = hash.replace(/^#\/?/, "");
  return VIEW_IDS.find((id) => id === name) ?? "timelapse";
}

export function hashForView(view: ViewId): string {
  return `#/${view}`;
}

export interface BootstrapDeps {
  readonly store: Store<AppState>;
  readonly window: Window & typeof globalThis;
  readonly evidenceUrl: string;
  readonly loadValidators: () => Promise<Validators>;
}

function followSystem(deps: BootstrapDeps): void {
  const { store, window: win } = deps;
  store.update(setTheme(win.matchMedia("(prefers-color-scheme: dark)").matches ? "dark" : "light"));
  store.update(setReducedMotion(win.matchMedia("(prefers-reduced-motion: reduce)").matches));
}

function followHash({ store, window: win }: BootstrapDeps): void {
  const read = () => {
    store.update(setView(viewFromHash(win.location.hash)));
  };
  win.addEventListener("hashchange", read);
  read();
}

/** The page icon is the mark of the header, drawn from the same lines. */
function installFavicon(doc: Document): void {
  const link = doc.createElement("link");
  link.rel = "icon";
  link.type = "image/svg+xml";
  link.href = faviconHref();
  doc.head.append(link);
}

function installDropTarget(win: Window, controller: Controller): void {
  win.addEventListener("dragover", (event) => {
    event.preventDefault();
  });
  win.addEventListener("drop", (event) => {
    event.preventDefault();
    const file = event.dataTransfer?.files[0];
    if (file) void controller.openFile(file);
  });
}

/** Starts everything and returns the controller for the React tree. */
export function bootstrap(deps: BootstrapDeps): Controller {
  const { store, window: win } = deps;
  const controller = new Controller({
    store,
    fetch: (url) => win.fetch(url),
    evidenceUrl: deps.evidenceUrl,
    loadValidators: deps.loadValidators,
  });
  followSystem(deps);
  followHash(deps);
  let applied: unknown = null;
  const reflect = () => {
    const state = store.getSnapshot();
    if (state.theme !== applied) {
      applied = state.theme;
      applyTheme(win.document.documentElement, state.theme);
    }
    // Decorative loops rest while the time-lapse plays (design/components.css), so one thing moves.
    win.document.documentElement.toggleAttribute("data-playing", state.hero.playing);
    const hash = hashForView(state.view);
    if (viewFromHash(win.location.hash) !== state.view) win.history.replaceState(null, "", hash);
  };
  store.subscribe(reflect);
  reflect();
  installDropTarget(win, controller);
  installFavicon(win.document);
  installRipple(win.document, () => !store.getSnapshot().reducedMotion);
  installLoopGuard(win);
  new Player(store, frameAlignedTimers(win)).attach();
  void controller.start();
  return controller;
}
