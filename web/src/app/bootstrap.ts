// Wires the explorer to the things outside React: the theme, the motion preference, the address and
// file drops. Called once from main.tsx with the window passed in.
import type { Validators } from "../data/parse";
import { startingTheme } from "../design/theme";
import { addressOf, oldAddress, placeAt, reportAt } from "../shell/address";
import { dressPage, followTheme } from "../shell/page";
import { VIEW_PAGES } from "../shell/pages";
import { openCell, selectScenario, setReducedMotion, setTheme, setView } from "../state/actions";
import { DEFAULT_SCENARIO, type AppState, type Store } from "../state/store";
import { Controller } from "./controller";

export interface BootstrapDeps {
  readonly store: Store<AppState>;
  readonly window: Window & typeof globalThis;
  readonly evidenceUrl: string;
  readonly validators: Validators;
}

function followSystem({ store, window: win }: BootstrapDeps): void {
  store.update(setTheme(startingTheme(win)));
  const less = win.matchMedia("(prefers-reduced-motion: reduce)");
  store.update(setReducedMotion(less.matches));
  less.addEventListener("change", ({ matches }) => {
    store.update(setReducedMotion(matches));
  });
}

/** The address of what the page shows. A scenario or a run of the reader's own file has none. */
function addressOfState({ view, user, lapse, matrix }: AppState): string {
  const own = user !== null;
  const scenario = own || lapse.scenario === DEFAULT_SCENARIO ? null : lapse.scenario;
  return addressOf({
    view,
    scenario,
    cell: own ? null : matrix.cell,
    report: user?.source?.query ?? null,
  });
}

/** Opens the place that the address of the page names, before anything is fetched. */
function readAddress({ store, window: win }: BootstrapDeps): void {
  const moved = oldAddress(win.location);
  if (moved !== null) win.history.replaceState(null, "", moved);
  const { view, scenario, cell } = placeAt(win.location);
  // The page of an old address was built with the title of the time-lapse.
  win.document.title = VIEW_PAGES[view].title;
  store.update(setView(view));
  if (scenario !== null) store.update(selectScenario(scenario));
  if (cell) store.update(openCell(cell));
}

/** Keeps the address, the title and the way back in step with what the page shows. */
function followAddress({ store, window: win }: BootstrapDeps, controller: Controller): void {
  // A report that the address names is still on its way.
  let shown = addressOf(placeAt(win.location));
  const reflect = () => {
    const state = store.getSnapshot();
    const address = addressOfState(state);
    // A report that was refused keeps its address, so that loading the page again tries it again.
    if (address === shown || state.dropError !== null) return;
    shown = address;
    win.history.pushState(null, "", address);
    win.document.title = VIEW_PAGES[state.view].title;
  };
  store.subscribe(reflect);
  win.addEventListener("popstate", () => {
    const place = placeAt(win.location);
    // The report of the address is another one than the page holds, so the page starts anew.
    if (place.report !== (store.getSnapshot().user?.source?.query ?? null)) {
      win.location.reload();
      return;
    }
    shown = addressOf(place);
    controller.show(place);
    win.document.title = VIEW_PAGES[place.view].title;
  });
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
  followSystem(deps);
  readAddress(deps);
  const controller = new Controller({
    store,
    fetch: (url) => win.fetch(url),
    evidenceUrl: deps.evidenceUrl,
    validators: deps.validators,
  });
  followTheme(store, win);
  followAddress(deps, controller);
  installDropTarget(win, controller);
  dressPage(win);
  const report = reportAt(win.location);
  void (report ? controller.openSource(report) : controller.start());
  return controller;
}
