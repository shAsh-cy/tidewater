import { afterEach, describe, expect, it, vi } from "vitest";
import { readyData } from "../data/dataset";
import { palettes } from "../design/tokens";
import { faviconHref } from "../design/water";
import { createStore, initialState, type AppState } from "../state/store";
import { bundle, fixtureFetch, fixtureText, makeHarness, reportFile, validators } from "../testing/harness";
import { bootstrap, hashForView, viewFromHash } from "./bootstrap";

const REF = { engine: "engine-b", scenario: "race-the-merge", tier: "model" };

describe("Controller.start", () => {
  it("loads the hero scenario and every top-level document", async () => {
    const { store, controller } = makeHarness();
    await controller.start();
    const state = store.getSnapshot();
    expect(state.evidence.scenarios["fragment-and-heal"]?.status).toBe("ready");
    expect(state.hero.playing).toBe(true);
    for (const kind of ["summary", "matrix", "cost", "mutants", "benchmarks", "soak"] as const) {
      expect(state.evidence[kind].status).toBe("ready");
    }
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
      loadValidators: () => Promise.resolve(validators),
    });
    return { ...held, store, controller };
  }

  it("asks first for the scenario under the name the harness writes, the summary and the matrix", async () => {
    const { asked, release, store, controller } = await heldController();
    const done = controller.start();
    await Promise.resolve();
    expect([...asked].sort()).toEqual([
      "matrix.json",
      "scenarios/tidewater-fragment-and-heal.json",
      "summary.json",
    ]);
    await release();
    // The other documents follow once the first screen has what it needs.
    expect([...asked].slice(3).sort()).toEqual(["benchmarks.json", "cost.json", "mutants.json", "soak.json"]);
    expect(store.getSnapshot().evidence.cost.status).toBe("loading");
    await release();
    await done;
    const { evidence } = store.getSnapshot();
    for (const kind of ["summary", "matrix", "cost", "mutants", "benchmarks", "soak"] as const) {
      expect(evidence[kind].status).toBe("ready");
    }
    // The file under the harness name was there, so the plain name was never asked for.
    expect(asked).not.toContain("scenarios/fragment-and-heal.json");
    expect(evidence.scenarios["fragment-and-heal"]).toMatchObject({
      status: "ready",
      path: "scenarios/tidewater-fragment-and-heal.json",
    });
  });

  it("asks for the documents of the open view in the first round", async () => {
    const cost = await heldController({ view: "cost" });
    void cost.controller.start();
    await Promise.resolve();
    expect(cost.asked).toContain("cost.json");
    expect(cost.asked).toContain("benchmarks.json");
    expect(cost.asked).not.toContain("mutants.json");
    const teeth = await heldController({ view: "teeth" });
    void teeth.controller.start();
    await Promise.resolve();
    expect(teeth.asked).toContain("mutants.json");
    expect(teeth.asked).toContain("soak.json");
    expect(teeth.asked).not.toContain("cost.json");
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
      loadValidators: () => Promise.resolve(validators),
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
    const { store, controller } = makeHarness({ "*": "missing", "cost.json": "page" });
    await controller.start();
    const { evidence } = store.getSnapshot();
    expect(evidence.summary).toEqual({ status: "missing", path: "summary.json" });
    expect(evidence.cost).toEqual({ status: "missing", path: "cost.json" });
    // Both names were asked for. The one reported is the name the harness writes, which is the
    // name the error state and the strip give for the same file.
    expect(evidence.scenarios["fragment-and-heal"]).toEqual({
      status: "missing",
      path: "scenarios/tidewater-fragment-and-heal.json",
    });
  });

  it("reports server errors, network errors, invalid documents and wrong kinds", async () => {
    const { store, controller } = makeHarness({
      "summary.json": { status: 500 },
      "matrix.json": new Error("offline"),
      "cost.json": "{ nope",
      "mutants.json": fixtureText("soak.json"),
    });
    await controller.start();
    const { evidence } = store.getSnapshot();
    expect(evidence.summary).toMatchObject({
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
    expect(evidence.benchmarks.status).toBe("ready");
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
      loadValidators: () => Promise.resolve(validators),
    });
    await controller.start();
    expect(store.getSnapshot().evidence.soak).toMatchObject({
      reason: "The file could not be fetched (unknown error).",
    });
  });
});

describe("Controller actions", () => {
  it("navigates and toggles the theme", () => {
    const { store, controller } = makeHarness();
    controller.navigate("teeth");
    controller.toggleTheme();
    expect(store.getSnapshot()).toMatchObject({ view: "teeth", theme: "dark" });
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
    controller.setFrame(10);
    controller.stepFrame(-1);
    expect(store.getSnapshot().hero).toMatchObject({ frame: 9, playing: false });
    controller.togglePlaying();
    expect(store.getSnapshot().hero.playing).toBe(true);
    controller.setFocus("region=us-east");
    expect(store.getSnapshot().hero.focus).toBe("region=us-east");
    const file = readyData(store.getSnapshot().evidence.scenarios["fragment-and-heal"])?.frames[9]
      ?.partitions[0]?.files[0];
    if (!file) throw new Error("fixture has no file");
    controller.setHover({ partition: "region=ap-east", file });
    expect(store.getSnapshot().hero.hover?.file).toBe(file);
  });

  it("loads the playback a cell names, once", async () => {
    const { store, controller } = makeHarness();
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
    ["soak.json", "teeth"],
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

describe("hash routing", () => {
  it("maps hashes to views and back", () => {
    expect(viewFromHash("#/matrix")).toBe("matrix");
    expect(viewFromHash("#cost")).toBe("cost");
    expect(viewFromHash("")).toBe("timelapse");
    expect(viewFromHash("#/nowhere")).toBe("timelapse");
    expect(hashForView("teeth")).toBe("#/teeth");
  });
});

describe("bootstrap", () => {
  afterEach(() => {
    vi.unstubAllGlobals();
    window.location.hash = "";
  });

  function boot(media: Record<string, boolean>) {
    vi.stubGlobal("matchMedia", (query: string) => ({ matches: media[query] ?? false }));
    const fetchFixture = fixtureFetch();
    vi.stubGlobal("fetch", (url: string) => fetchFixture(url));
    const store = createStore<AppState>(initialState);
    const controller = bootstrap({
      store,
      window,
      evidenceUrl: "/evidence/",
      loadValidators: () => Promise.resolve(validators),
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

  it("keeps the view and the hash in step", () => {
    window.location.hash = "#/cost";
    const { store, controller } = boot({});
    expect(store.getSnapshot().view).toBe("cost");
    controller.navigate("teeth");
    expect(window.location.hash).toBe("#/teeth");
    window.location.hash = "#/matrix";
    window.dispatchEvent(new HashChangeEvent("hashchange"));
    expect(store.getSnapshot().view).toBe("matrix");
  });

  it("fetches the evidence and plays the time-lapse on a timer", async () => {
    vi.useFakeTimers();
    try {
      const { store } = boot({});
      await vi.waitFor(() => {
        expect(store.getSnapshot().hero.playing).toBe(true);
      });
      vi.advanceTimersByTime(1300);
      expect(store.getSnapshot().hero.frame).toBe(2);
      // The page says that the time-lapse is playing, so that decorative loops can rest.
      expect(document.documentElement.hasAttribute("data-playing")).toBe(true);
      store.update((s) => ({ ...s, hero: { ...s.hero, playing: false } }));
      expect(document.documentElement.hasAttribute("data-playing")).toBe(false);
      vi.advanceTimersByTime(1300);
      expect(store.getSnapshot().hero.frame).toBe(2);
    } finally {
      vi.useRealTimers();
    }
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
});
