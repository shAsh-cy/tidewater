import { act, cleanup, render, screen, within } from "@testing-library/react";
import { resolve } from "node:path";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { readLandingEvidence } from "../../scripts/landing-evidence.ts";
import { createStore } from "../state/external";
import { validators } from "../testing/harness";
import { fakeBrowser, type FakeBrowser } from "../water/testing/fakeBrowser";
import { startLanding } from "./bootstrap";
import type { LandingEvidence } from "./evidence";
import { costFacts, heroFacts } from "./facts";
import { LandingPage } from "./LandingPage";
import { COMMANDS } from "./RunIt";
import { initialLanding, StoreContext } from "./store";

const published = readLandingEvidence(resolve(process.cwd(), "../evidence"), validators);
const NOTHING: LandingEvidence = { scenario: null, matrix: null, bugs: null, cost: null };

let browser: FakeBrowser;
let motion: EventTarget & { matches: boolean };
const writeText = vi.fn<(text: string) => Promise<void>>();

beforeEach(() => {
  vi.useFakeTimers();
  browser = fakeBrowser();
  localStorage.clear();
  motion = Object.assign(new EventTarget(), { matches: false });
  vi.stubGlobal("matchMedia", (query: string) => {
    if (query.includes("reduced-motion")) return motion;
    return Object.assign(new EventTarget(), { matches: false });
  });
  vi.stubGlobal("navigator", { clipboard: { writeText } });
  writeText.mockReset().mockResolvedValue();
  vi.spyOn(console, "warn").mockImplementation(() => undefined);
  vi.spyOn(HTMLCanvasElement.prototype, "toDataURL").mockReturnValue("data:,");
});
afterEach(() => {
  cleanup();
  vi.useRealTimers();
  vi.unstubAllGlobals();
});

function open(evidence: LandingEvidence = published) {
  const store = createStore(initialLanding);
  const { scenario } = evidence;
  const hero = heroFacts(scenario);
  const { water, controller } = startLanding({ store, window, scenario, files: hero?.groups ?? [] });
  const lapse = scenario && { scenario, source: controller.basinSource(scenario) };
  render(
    <StoreContext.Provider value={store}>
      <LandingPage
        water={water}
        controller={controller}
        evidence={evidence}
        hero={hero}
        lapse={lapse}
        cost={costFacts(evidence.cost)}
      />
    </StoreContext.Provider>,
  );
  return { store, water, controller };
}

const click = (name: string | RegExp) => {
  act(() => {
    screen.getByRole("button", { name }).click();
  });
};
const seconds = (n: number) => {
  act(() => {
    vi.advanceTimersByTime(n * 1000);
  });
};

describe("the hero", () => {
  it("has one headline, and compacts the files and breaks them up on request", () => {
    const { store } = open();
    expect(screen.getByRole("heading", { level: 1 }).textContent).toBe(
      "Does table maintenance lose your data?",
    );
    expect(screen.getByText("30 small files")).toBeTruthy();
    click("Compact them");
    expect(store.getSnapshot().compacted).toBe(true);
    expect(screen.getByText("2 well-sized files")).toBeTruthy();
    click("Break them up");
    expect(screen.getByText("30 small files")).toBeTruthy();
  });

  it("plays the compaction once by itself", () => {
    const { store } = open();
    seconds(3);
    expect(store.getSnapshot().compacted).toBe(false);
    seconds(1);
    expect(store.getSnapshot().compacted).toBe(true);
    click("Break them up");
    seconds(20);
    expect(store.getSnapshot().compacted).toBe(false);
  });

  it("does not play it for a reader who has used the control, scrolled on, or wants no motion", () => {
    const used = open();
    click("Compact them");
    click("Break them up");
    seconds(5);
    expect(used.store.getSnapshot().compacted).toBe(false);
    cleanup();

    vi.stubGlobal("scrollY", 700);
    const gone = open();
    seconds(5);
    expect(gone.store.getSnapshot().compacted).toBe(false);
    cleanup();

    vi.stubGlobal("scrollY", 0);
    motion.matches = true;
    const still = open();
    seconds(5);
    expect(still.store.getSnapshot()).toMatchObject({ compacted: false, water: "still" });
  });

  it("tells the same without WebGL2, with no control that does nothing", () => {
    browser.support.webgl2 = false;
    const { store } = open();
    seconds(5);
    expect(store.getSnapshot()).toMatchObject({ water: "unavailable", compacted: false });
    expect(screen.getByText("30 small files, compacted into 2 well-sized files")).toBeTruthy();
    expect(screen.queryByRole("button", { name: "Compact them" })).toBeNull();
  });

  it("follows a lost and a restored context", () => {
    open();
    const canvas = browser.contexts[0]?.canvas;
    act(() => {
      canvas?.dispatchEvent(new Event("webglcontextlost", { cancelable: true }));
    });
    expect(screen.queryByRole("button", { name: "Compact them" })).toBeNull();
    act(() => {
      canvas?.dispatchEvent(new Event("webglcontextrestored"));
    });
    expect(screen.getByRole("button", { name: "Compact them" })).toBeTruthy();
  });
});

describe("the theme and the motion preference", () => {
  it("changes the page and the water, and is kept for the next page", () => {
    const { store, water } = open();
    const setTheme = vi.spyOn(water, "setTheme");
    click("Dark theme");
    expect(store.getSnapshot().theme).toBe("dark");
    expect(document.documentElement.dataset.theme).toBe("dark");
    expect(setTheme).toHaveBeenCalledExactlyOnceWith("dark");
    cleanup();
    expect(open().store.getSnapshot().theme).toBe("dark");
  });

  it("goes still when the system asks for it", () => {
    const { store } = open();
    act(() => {
      motion.dispatchEvent(Object.assign(new Event("change"), { matches: true }));
    });
    expect(store.getSnapshot()).toMatchObject({ reducedMotion: true, water: "still" });
  });

  it("works without storage", () => {
    vi.stubGlobal("localStorage", undefined);
    open();
    click("Dark theme");
    expect(document.documentElement.dataset.theme).toBe("dark");
  });
});

describe("the time-lapse", () => {
  it("steps by the slider, plays on request and starts again after the last frame", () => {
    const { store, controller } = open();
    const last = (published.scenario?.frames.length ?? 0) - 1;
    act(() => {
      controller.showFrame(last);
    });
    expect(screen.getByRole<HTMLInputElement>("slider").value).toBe(String(last));
    expect(store.getSnapshot().lapse).toEqual({ frame: last, playing: false });
    click("Play");
    expect(store.getSnapshot().lapse).toEqual({ frame: 0, playing: true });
    click("Pause");
    expect(store.getSnapshot().lapse.playing).toBe(false);
  });

  it("stops on the last frame", () => {
    const { store, controller } = open();
    const { scenario } = published;
    if (!scenario) throw new Error("no scenario");
    const source = controller.basinSource(scenario);
    act(() => {
      for (let i = 0; i < scenario.frames.length + 3; i += 1) source.next();
    });
    expect(store.getSnapshot().lapse).toEqual({
      frame: scenario.frames.length - 1,
      playing: false,
    });
  });
});

describe("the findings", () => {
  it("shows one cell for every run, and a pending one without a detail", () => {
    open();
    const table = screen.getByRole("columnheader", { name: "Scenario" }).closest("table") as HTMLElement;
    const cells = within(table)
      .getAllByRole("cell")
      .map((cell) => cell.textContent);
    expect(cells).toHaveLength(published.matrix?.cells.length ?? 0);
    const pending = published.matrix?.cells.filter((c) => c.disclosure === "pending") ?? [];
    expect(cells.filter((text) => text.includes("Finding"))).toEqual(
      pending.map(() => "Finding, report pending"),
    );
  });

  it("does not name an engine in the story of the deleted row", () => {
    open();
    const story = document.getElementById("story")?.textContent ?? "";
    for (const { name } of published.matrix?.engines ?? []) expect(story.toLowerCase()).not.toContain(name);
    expect(story).toContain("This is an example");
  });
});

describe("the commands", () => {
  it("copies them, and says so when it cannot", async () => {
    open();
    await act(async () => {
      screen.getByRole("button", { name: "Copy" }).click();
      await Promise.resolve();
    });
    expect(writeText).toHaveBeenCalledWith(COMMANDS);
    expect(screen.getByRole("button", { name: "Copied" })).toBeTruthy();
    writeText.mockRejectedValue(new Error("denied"));
    await act(async () => {
      screen.getByRole("button", { name: "Copied" }).click();
      await Promise.resolve();
    });
    expect(screen.getByRole("button", { name: "Select the text to copy it" })).toBeTruthy();
  });
});

it("says what is missing when nothing has been generated", () => {
  open(NOTHING);
  expect(screen.getAllByText(/has not been generated yet/)).toHaveLength(4);
  expect(screen.queryByRole("button", { name: "Compact them" })).toBeNull();
});
