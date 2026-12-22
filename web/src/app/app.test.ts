import { afterEach, describe, expect, it, vi } from "vitest";
import { palettes } from "../design/tokens";
import { createStore, initialState, VIEW_IDS, type AppState } from "../state/store";
import { MAX_REPORT_BYTES } from "../data/parse";
import { VALIDATORS } from "../data/validators";
import { VIEW_PAGES } from "../shell/pages";
import { faviconHref } from "../shell/Mark";
import { bundle, fixtureFetch, fixtureText, makeHarness, reportFile } from "../testing/harness";
import { bootstrap } from "./bootstrap";
import type { FetchedResponse } from "./controller";

const REF = { engine: "engine-b", scenario: "race-the-merge", tier: "model" };

describe("Controller.start", () => {
  it("loads the scenario on screen and plays it", async () => {
    const { store, controller } = makeHarness();
    await controller.start();
    const state = store.getSnapshot();
    expect(state.evidence.scenarios["fragment-and-heal"]?.status).toBe("ready");
    expect(state.lapse.playing).toBe(true);
  });

  /** A fetch that records each address and answers only when the test lets it. */
  function heldFetch() {
    const asked: string[] = [];
    const waiting: (() => void)[] = [];
    const serve = fixtureFetch({
      "scenarios/tidewater-fragment-and-heal.json": fixtureText("scenarios/append-only.json"),
    });
    const fetch = (url: string) => {
      asked.push(url.replace("/evidence/", ""));
      return new Promise<Awaited<ReturnType<typeof serve>>>((resolve) => {
        waiting.push(() => {
          resolve(serve(url));
        });
      });
    };
    const release = async () => {
      for (const answer of waiting.splice(0)) answer();
      await new Promise((resolve) => setTimeout(resolve, 0));
    };
    return { asked, fetch, release };
  }

  async function heldController(state: Partial<AppState> = {}) {
    const held = heldFetch();
    const store = createStore<AppState>({ ...initialState, ...state });
    const { Controller } = await import("./controller");
    const controller = new Controller({
      store,
      fetch: held.fetch,
      evidenceUrl: "/evidence/",
      validators: VALIDATORS,
    });
    return { ...held, store, controller };
  }

  it("asks only for what the open view shows, and for a scenario under the name the harness writes", async () => {
    const { asked, release, store, controller } = await heldController();
    const done = controller.start();
    await Promise.resolve();
    expect([...asked].sort()).toEqual(["matrix.json", "scenarios/tidewater-fragment-and-heal.json"]);
    await release();
    await done;
    // The file under the harness name was there, so the plain name was never asked for.
    expect(asked).toHaveLength(2);
    expect(store.getSnapshot().evidence.scenarios["fragment-and-heal"]).toMatchObject({
      status: "ready",
      path: "scenarios/tidewater-fragment-and-heal.json",
    });
    controller.navigate("matrix");
    controller.navigate("cost");
    controller.navigate("timelapse");
    controller.navigate("bugs");
    controller.navigate("cost");
    // Each document is asked for once, when the first view that shows it opens.
    expect(asked.slice(2)).toEqual(["cost.json", "benchmarks.json", "mutants.json", "soak.json"]);
  });

  it("asks again after a failure, for the open view and for the run that is open in it", async () => {
    const replies: Record<string, string | { status: number }> = {
      "matrix.json": { status: 500 },
      "playbacks/engine-b--race-the-merge.json": { status: 500 },
    };
    const { store, controller } = makeHarness(replies, {
      view: "matrix",
      matrix: { cell: REF, step: null },
    });
    await controller.start();
    expect(store.getSnapshot().evidence.matrix.status).toBe("error");
    delete replies["matrix.json"];
    controller.retry();
    const run = () => store.getSnapshot().evidence.playbacks["engine-b/race-the-merge/model"]?.status;
    await vi.waitFor(() => {
      expect(run()).toBe("error");
    });
    delete replies["playbacks/engine-b--race-the-merge.json"];
    controller.retry();
    await vi.waitFor(() => {
      expect(run()).toBe("ready");
    });
  });

  it("falls back to the plain name of a scenario when the harness name is missing", async () => {
    const asked: string[] = [];
    const serve = fixtureFetch();
    const store = createStore<AppState>(initialState);
    const { Controller } = await import("./controller");
    const controller = new Controller({
      store,
      fetch: (url) => {
        asked.push(url.replace("/evidence/", ""));
        return serve(url);
      },
      evidenceUrl: "/evidence/",
      validators: VALIDATORS,
    });
    await controller.start();
    const scenarios = asked.filter((path) => path.startsWith("scenarios/"));
    expect(scenarios).toEqual([
      "scenarios/tidewater-fragment-and-heal.json",
      "scenarios/fragment-and-heal.json",
    ]);
    expect(store.getSnapshot().evidence.scenarios["fragment-and-heal"]).toMatchObject({
      status: "ready",
      path: "scenarios/fragment-and-heal.json",
    });
  });

  it("reports missing files, whether the host answers 404 or with the page", async () => {
    const { store, controller } = makeHarness({ "*": "missing", "matrix.json": "page" });
    await controller.start();
    const { evidence } = store.getSnapshot();
    expect(evidence.matrix).toEqual({ status: "missing", path: "matrix.json" });
    // Both names were asked for. The one reported is the name the harness writes.
    expect(evidence.scenarios["fragment-and-heal"]).toEqual({
      status: "missing",
      path: "scenarios/tidewater-fragment-and-heal.json",
    });
  });

  it("reports server errors, network errors, invalid documents and wrong kinds", async () => {
    const { store, controller } = makeHarness({
      "soak.json": { status: 500 },
      "matrix.json": new Error("offline"),
      "cost.json": "{ nope",
      "mutants.json": fixtureText("soak.json"),
    });
    for (const view of VIEW_IDS) controller.navigate(view);
    await vi.waitFor(() => {
      expect(store.getSnapshot().evidence.benchmarks.status).toBe("ready");
      const { evidence } = store.getSnapshot();
      expect(evidence.soak).toMatchObject({
        status: "error",
        reason: "The server answered with status 500.",
      });
      expect(evidence.matrix).toMatchObject({
        status: "error",
        reason: "The file could not be fetched (offline).",
      });
      expect(evidence.cost).toMatchObject({ status: "error", path: "cost.json" });
      expect(evidence.mutants).toMatchObject({
        status: "error",
        reason: "Expected a mutants document, found soak.",
      });
    });
  });

  it("reports a failure that is not an Error", async () => {
    const store = createStore<AppState>(initialState);
    const { Controller } = await import("./controller");
    const controller = new Controller({
      store,
      // A rejected promise can carry any value; the controller must not assume an Error.
      // eslint-disable-next-line @typescript-eslint/prefer-promise-reject-errors
      fetch: () => Promise.reject("boom"),
      evidenceUrl: "/evidence/",
      validators: VALIDATORS,
    });
    await controller.start();
    expect(store.getSnapshot().evidence.matrix).toMatchObject({
      reason: "The file could not be fetched (unknown error).",
    });
  });
});

describe("Controller actions", () => {
  it("navigates and toggles the theme", () => {
    const { store, controller } = makeHarness();
    controller.navigate("bugs");
    controller.toggleTheme();
    expect(store.getSnapshot()).toMatchObject({ view: "bugs", theme: "dark" });
    controller.toggleTheme();
    expect(store.getSnapshot().theme).toBe("light");
  });

  it("loads a scenario the first time it is selected", async () => {
    const { store, controller } = makeHarness();
    controller.selectScenario("merge-pressure");
    expect(store.getSnapshot().evidence.scenarios["merge-pressure"]).toEqual({ status: "loading" });
    await vi.waitFor(() => {
      expect(store.getSnapshot().evidence.scenarios["merge-pressure"]?.status).toBe("ready");
    });
    const loaded = store.getSnapshot().evidence.scenarios["merge-pressure"];
    controller.selectScenario("merge-pressure");
    expect(store.getSnapshot().evidence.scenarios["merge-pressure"]).toBe(loaded);
  });

  it("drives the time-lapse", async () => {
    const { store, controller } = makeHarness();
    await controller.start();
    controller.setFrame(9);
    expect(store.getSnapshot().lapse).toMatchObject({ frame: 9, playing: false });
    controller.togglePlaying();
    expect(store.getSnapshot().lapse.playing).toBe(true);
    controller.setFocus("region=us-east");
    expect(store.getSnapshot().lapse.focus).toBe("region=us-east");
  });

  it("loads the playback a cell names, once", async () => {
    const { store, controller } = makeHarness({}, { view: "matrix" });
    await controller.start();
    controller.openCell(REF);
    await vi.waitFor(() => {
      expect(store.getSnapshot().evidence.playbacks["engine-b/race-the-merge/model"]?.status).toBe("ready");
    });
    const first = store.getSnapshot().evidence.playbacks;
    controller.setPlaybackStep(4);
    expect(store.getSnapshot().matrix.step).toBe(4);
    controller.openCell(REF);
    expect(store.getSnapshot().evidence.playbacks).toBe(first);
    controller.openCell(null);
    expect(store.getSnapshot().matrix.cell).toBeNull();
  });

  it("fetches nothing for a cell without a playback, or before the matrix loads", async () => {
    const { store, controller } = makeHarness();
    controller.openCell(REF);
    await controller.start();
    controller.openCell({ engine: "engine-c", scenario: "merge-pressure", tier: "model" });
    await Promise.resolve();
    expect(store.getSnapshot().evidence.playbacks).toEqual({});
  });

  it("patches the cost controls", () => {
    const { store, controller } = makeHarness();
    controller.patchCost({ readsIndex: 1 });
    expect(store.getSnapshot().cost.readsIndex).toBe(1);
  });
});

describe("Controller.openFile", () => {
  it("shows a dropped bundle and stays on the current view", async () => {
    const { store, controller } = makeHarness({}, { view: "cost" });
    await controller.openFile(reportFile("mine.json", JSON.stringify(bundle())));
    const state = store.getSnapshot();
    expect(state.user?.fileName).toBe("mine.json");
    expect(state.view).toBe("cost");
    controller.openCell(REF);
    expect(state.evidence.playbacks).toEqual({});
  });

  it.each([
    ["scenarios/append-only.json", "timelapse"],
    ["matrix.json", "matrix"],
    ["benchmarks.json", "cost"],
    ["soak.json", "bugs"],
  ])("opens the view that fits a single %s document", async (path, view) => {
    const { store, controller } = makeHarness();
    await controller.openFile(reportFile("one.json", fixtureText(path)));
    expect(store.getSnapshot().view).toBe(view);
  });

  it("opens a dropped playback directly", async () => {
    const { store, controller } = makeHarness();
    await controller.openFile(reportFile("p.json", fixtureText("playbacks/engine-b--race-the-merge.json")));
    expect(store.getSnapshot()).toMatchObject({ view: "matrix", matrix: { cell: REF } });
  });

  it("records why a file was rejected", async () => {
    const { store, controller } = makeHarness();
    await controller.openFile(reportFile("bad.json", "[]"));
    expect(store.getSnapshot().dropError).toEqual({
      fileName: "bad.json",
      reason: "The file is JSON but not a report document (expected an object).",
    });
    expect(store.getSnapshot().user).toBeNull();
  });

  it("records a file that cannot be read", async () => {
    const { store, controller } = makeHarness();
    await controller.openFile({
      name: "gone.json",
      size: 2,
      text: () => Promise.reject(new Error("no access")),
    });
    expect(store.getSnapshot().dropError?.reason).toBe("The file could not be read (no access).");
  });

  it("returns to the evidence and loads the default scenario if needed", async () => {
    const { store, controller } = makeHarness();
    await controller.openFile(reportFile("mine.json", JSON.stringify(bundle())));
    controller.backToEvidence();
    expect(store.getSnapshot().user).toBeNull();
    await vi.waitFor(() => {
      expect(store.getSnapshot().evidence.scenarios["fragment-and-heal"]?.status).toBe("ready");
    });
    controller.backToEvidence();
    expect(store.getSnapshot().evidence.scenarios["fragment-and-heal"]?.status).toBe("ready");
  });
});

describe("bootstrap", () => {
  afterEach(() => {
    vi.unstubAllGlobals();
    for (const [name, listener] of listening.mock.calls) window.removeEventListener(name, listener);
    listening.mockClear();
    window.history.replaceState(null, "", "/");
  });

  // Each test starts the page again in the same window, so the listeners of the last start go.
  const listening = vi.spyOn(window, "addEventListener");
  const listeners = new Map<string, (event: { matches: boolean }) => void>();

  function boot(
    media: Record<string, boolean>,
    fetch: (url: string) => Promise<FetchedResponse> = fixtureFetch(),
  ) {
    vi.stubGlobal("matchMedia", (query: string) => ({
      matches: media[query] ?? false,
      addEventListener: (_: string, changed: (event: { matches: boolean }) => void) => {
        listeners.set(query, changed);
      },
    }));
    vi.stubGlobal("fetch", fetch);
    const store = createStore<AppState>(initialState);
    const controller = bootstrap({
      store,
      window,
      evidenceUrl: "/evidence/",
      validators: VALIDATORS,
    });
    return { store, controller };
  }

  it("follows the system theme and motion preference, and applies the theme", () => {
    const { store } = boot({
      "(prefers-color-scheme: dark)": true,
      "(prefers-reduced-motion: reduce)": true,
    });
    expect(store.getSnapshot()).toMatchObject({ theme: "dark", reducedMotion: true });
    expect(document.documentElement.dataset.theme).toBe("dark");
    store.update((s) => ({ ...s, theme: "light" }));
    expect(document.documentElement.style.getPropertyValue("--tw-bg")).toBe(palettes.light.bg);
  });

  it("sets the page icon to the mark", () => {
    boot({});
    const icon = document.head.querySelector<HTMLLinkElement>('link[rel="icon"]');
    expect(icon?.type).toBe("image/svg+xml");
    expect(icon?.getAttribute("href")).toBe(faviconHref());
  });

  it("goes still when the system asks for less motion later", () => {
    const { store } = boot({});
    listeners.get("(prefers-reduced-motion: reduce)")?.({ matches: true });
    expect(store.getSnapshot().reducedMotion).toBe(true);
  });

  async function back(): Promise<void> {
    const moved = new Promise((done) => {
      window.addEventListener("popstate", done, { once: true });
    });
    window.history.back();
    await moved;
  }

  it("keeps the view, the address and the title in step, also on the way back", async () => {
    window.history.replaceState(null, "", "/explore/cost/");
    const { store, controller } = boot({});
    expect(store.getSnapshot().view).toBe("cost");
    controller.navigate("bugs");
    expect(window.location.pathname).toBe("/explore/bugs/");
    expect(document.title).toBe(VIEW_PAGES.bugs.title);
    controller.navigate("timelapse");
    controller.selectScenario("append-only");
    expect(window.location.search).toBe("?scenario=append-only");
    controller.navigate("matrix");
    controller.openCell(REF);
    expect(window.location.search).toBe("?run=engine-b/race-the-merge/model");
    await back();
    expect(store.getSnapshot()).toMatchObject({ view: "matrix", matrix: { cell: null } });
    await back();
    expect(store.getSnapshot()).toMatchObject({ view: "timelapse", lapse: { scenario: "append-only" } });
    await back();
    expect(store.getSnapshot().lapse.scenario).toBe("fragment-and-heal");
    await back();
    expect(store.getSnapshot().view).toBe("bugs");
    expect(document.title).toBe(VIEW_PAGES.bugs.title);
  });

  it("opens the place an address names, and leads an old address to its page", async () => {
    window.history.replaceState(null, "", "/explore/#/matrix?run=engine-b/race-the-merge/model");
    document.title = VIEW_PAGES.timelapse.title;
    const { store } = boot({});
    expect(document.title).toBe(VIEW_PAGES.matrix.title);
    expect(window.location.pathname + window.location.search + window.location.hash).toBe(
      "/explore/matrix/?run=engine-b/race-the-merge/model",
    );
    expect(store.getSnapshot().matrix.cell).toEqual(REF);
    await vi.waitFor(() => {
      expect(store.getSnapshot().evidence.playbacks["engine-b/race-the-merge/model"]?.status).toBe("ready");
    });
    window.history.replaceState(null, "", "/explore/?scenario=merge-pressure");
    expect(boot({}).store.getSnapshot().lapse.scenario).toBe("merge-pressure");
  });

  it("puts no part of the reader's own report in the address", async () => {
    window.history.replaceState(null, "", "/explore/");
    const { controller } = boot({});
    await controller.openFile(reportFile("mine.json", JSON.stringify(bundle())));
    controller.navigate("matrix");
    controller.openCell(REF);
    expect(window.location.pathname + window.location.search).toBe("/explore/matrix/");
  });

  it("opens a file dropped anywhere on the page", async () => {
    const { store } = boot({});
    const over = new Event("dragover", { cancelable: true });
    window.dispatchEvent(over);
    expect(over.defaultPrevented).toBe(true);
    const drop = new Event("drop", { cancelable: true });
    Object.assign(drop, { dataTransfer: { files: [reportFile("mine.json", JSON.stringify(bundle()))] } });
    window.dispatchEvent(drop);
    await vi.waitFor(() => {
      expect(store.getSnapshot().user?.fileName).toBe("mine.json");
    });
    const empty = new Event("drop", { cancelable: true });
    window.dispatchEvent(empty);
    expect(empty.defaultPrevented).toBe(true);
  });

  it("opens the report that the address names, and keeps it in the address", async () => {
    const report = "report=/evidence/matrix.json&at=2026-12-22T19%3A36%3A00Z&commit=70f8735";
    window.history.replaceState(null, "", `/explore/matrix/?${report}`);
    const before = window.history.length;
    const { store, controller } = boot({});
    await vi.waitFor(() => {
      expect(store.getSnapshot().user?.source).toMatchObject({ live: false, commit: "70f8735" });
    });
    expect(store.getSnapshot().view).toBe("matrix");
    expect(window.history.length).toBe(before);
    controller.navigate("cost");
    expect(window.location.pathname + window.location.search).toBe(`/explore/cost/?${report}`);
    controller.backToEvidence();
    expect(window.location.search).toBe("");
  });

  it("keeps the view that the address names for a report of another kind", async () => {
    const report = "?report=/evidence/scenarios/append-only.json";
    for (const [address, view] of [
      [`/explore/matrix/${report}`, "matrix"],
      ["/explore/?report=/evidence/cost.json", "cost"],
    ] as const) {
      window.history.replaceState(null, "", address);
      const { store } = boot({});
      await vi.waitFor(() => {
        expect(store.getSnapshot().user).not.toBeNull();
      });
      expect(store.getSnapshot().view).toBe(view);
    }
  });

  it("stops reading a report at the limit when the server does not say how large it is", async () => {
    const chunk = new Uint8Array(MAX_REPORT_BYTES / 4);
    const stopped = vi.fn();
    let sent = 0;
    const body = new ReadableStream<Uint8Array<ArrayBuffer>>({
      pull(stream) {
        sent += 1;
        stream.enqueue(chunk);
      },
      cancel: stopped,
    });
    window.history.replaceState(null, "", "/explore/?report=/endless.json");
    const { store } = boot({}, () => Promise.resolve(new Response(body)));
    await vi.waitFor(() => {
      expect(store.getSnapshot().dropError?.reason).toContain("over the limit of 20 MiB");
    });
    expect(stopped).toHaveBeenCalledTimes(1);
    expect(sent).toBeLessThan(10);
  });

  it("refuses a report of another site and one that is not there, and keeps the address", async () => {
    for (const [report, reason] of [
      ["https://example.org/r.json", "from its own address only"],
      ["/evidence/nothing.json", "status 404"],
    ] as const) {
      window.history.replaceState(null, "", `/explore/?report=${report}`);
      const { store } = boot({});
      await vi.waitFor(() => {
        expect(store.getSnapshot().dropError).toMatchObject({ fileName: report });
      });
      expect(store.getSnapshot().dropError?.reason).toContain(reason);
      expect(window.location.search).toBe(`?report=${report}`);
    }
  });
});
