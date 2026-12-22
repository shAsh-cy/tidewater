import { act, cleanup, screen, within } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { fullestFrame } from "../basin/plan";
import { fakeBrowser, type FakeBrowser } from "../water/testing/fakeBrowser";
import type { LandingEvidence } from "./evidence";
import { COMMANDS } from "./RunIt";
import session from "./session.json";
import { openLanding, readPublished } from "./testing/openLanding";

const published = await readPublished();
const NOTHING: LandingEvidence = { scenario: null, matrix: null, bugs: null, cost: null };

let browser: FakeBrowser;
let motion: EventTarget & { matches: boolean };
const writeText = vi.fn<(text: string) => Promise<void>>();

beforeEach(() => {
  vi.useFakeTimers();
  browser = fakeBrowser();
  localStorage.clear();
  sessionStorage.clear();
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

const open = (evidence = published) => openLanding(evidence);

const click = (name: string | RegExp) => {
  act(() => {
    screen.getByRole("button", { name }).click();
  });
};
/** Draws the first frame, if there is one to draw, and lets the time pass. */
const seconds = (n: number) => {
  act(() => {
    browser.frame();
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

  it("plays the compaction once by itself, six seconds after the first frame", () => {
    const { store, water } = open();
    const burst = vi.spyOn(water, "burst");
    act(() => {
      vi.advanceTimersByTime(20_000);
    });
    // Nothing has been drawn yet, as in a tab that opened in the background.
    expect(store.getSnapshot().compacted).toBe(false);
    seconds(5.9);
    expect(store.getSnapshot().compacted).toBe(false);
    seconds(0.2);
    expect(store.getSnapshot().compacted).toBe(true);
    // Without the shock, which would break the headline up.
    expect(burst).toHaveBeenCalledExactlyOnceWith(false);
    seconds(2);
    click("Break them up");
    seconds(20);
    expect(store.getSnapshot().compacted).toBe(false);
  });

  it("does not undo the compaction for a press that came just after it had started", () => {
    const { store } = open();
    seconds(6);
    click("Break them up");
    expect(store.getSnapshot().compacted).toBe(true);
    seconds(1);
    click("Break them up");
    expect(store.getSnapshot().compacted).toBe(false);
  });

  it("does not play it in a hidden tab, nor when the reader comes back", () => {
    const { store } = open();
    seconds(5);
    act(() => {
      browser.hide(true);
    });
    seconds(2);
    act(() => {
      browser.hide(false);
    });
    seconds(20);
    expect(store.getSnapshot().compacted).toBe(false);
  });

  it("still tells how many files there were after it has played the compaction", () => {
    open();
    seconds(7);
    expect(screen.getByText("2 well-sized files")).toBeTruthy();
    // The reader may look at the panel for the first time now.
    expect(document.querySelector(".hero__files")?.textContent).toMatch(/\b30\b/);
  });

  it("does not play it for a reader who has used the control, scrolled on, or wants no motion", () => {
    const used = open();
    click("Compact them");
    click("Break them up");
    seconds(8);
    expect(used.store.getSnapshot().compacted).toBe(false);
    cleanup();

    vi.stubGlobal("scrollY", 700);
    const gone = open();
    seconds(8);
    expect(gone.store.getSnapshot().compacted).toBe(false);
    cleanup();

    vi.stubGlobal("scrollY", 0);
    motion.matches = true;
    const still = open();
    seconds(8);
    expect(still.store.getSnapshot()).toMatchObject({ compacted: false, water: "still" });
  });

  it("tells the same without WebGL2, with no control that does nothing", () => {
    browser.support.webgl2 = false;
    const { store } = open();
    seconds(8);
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

describe("the pause of the water", () => {
  it("stops the water, the basins and the first compaction, and is kept for the visit", () => {
    const { store, controller } = open();
    expect(store.getSnapshot().lapse.playing).toBe(true);
    click("Pause the water");
    expect(store.getSnapshot()).toMatchObject({
      water: "still",
      waterPaused: true,
      lapse: { playing: false },
    });
    if (published.scenario)
      expect(controller.basinSource(published.scenario).read().reducedMotion).toBe(true);
    seconds(10);
    expect(store.getSnapshot().compacted).toBe(false);
    cleanup();

    const again = open();
    expect(again.store.getSnapshot()).toMatchObject({ water: "still", lapse: { playing: false } });
    click("Resume the water");
    seconds(10);
    expect(again.store.getSnapshot()).toMatchObject({ water: "running", compacted: false });
  });

  it("is not offered where the water does not move anyway", () => {
    motion.matches = true;
    open();
    expect(screen.queryByRole("button", { name: /the water/ })).toBeNull();
    cleanup();
    motion.matches = false;
    browser.support.webgl2 = false;
    open();
    expect(screen.queryByRole("button", { name: /the water/ })).toBeNull();
  });

  it("works without storage", () => {
    vi.stubGlobal("sessionStorage", undefined);
    const { store } = open();
    click("Pause the water");
    expect(store.getSnapshot().waterPaused).toBe(true);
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

  it("stops the time-lapse that plays by itself when the system asks for less motion", () => {
    const { store } = open();
    expect(store.getSnapshot().lapse.playing).toBe(true);
    act(() => {
      motion.dispatchEvent(Object.assign(new Event("change"), { matches: true }));
    });
    expect(store.getSnapshot().lapse.playing).toBe(false);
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

  it("rests on the fullest moment where nothing moves by itself", () => {
    const { scenario } = published;
    if (!scenario) throw new Error("no scenario");
    motion.matches = true;
    expect(open().store.getSnapshot().lapse).toEqual({ frame: fullestFrame(scenario), playing: false });
    cleanup();
    motion.matches = false;
    open();
    click("Pause the water");
    cleanup();
    expect(open().store.getSnapshot().lapse).toEqual({ frame: fullestFrame(scenario), playing: false });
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

  it("sets a missed bug apart from one that is left with a reason", () => {
    const bugs = (["detected", "by_decision", "missed"] as const).map((outcome) => ({
      id: outcome,
      name: outcome,
      outcome,
    }));
    open({ ...published, bugs });
    const squares = [...document.querySelectorAll(".bugs .square")];
    expect(squares.map((square) => square.className)).toEqual([
      "square square--good",
      "square square--neutral",
      "square square--critical",
    ]);
    expect(squares.map((square) => square.textContent)).toEqual([
      "detected: caught",
      "by_decision: not caught, with a written reason",
      "missed: missed",
    ]);
    expect(new Set(squares.map((square) => square.querySelector("path")?.getAttribute("d"))).size).toBe(3);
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

describe("the recorded session", () => {
  it("shows the command and every line that it printed", () => {
    open();
    const shown = document.querySelector(".session pre")?.textContent;
    expect(shown).toBe(["$ " + session.command, ...session.output].join("\n"));
    expect(document.querySelector(".session figcaption")?.textContent).toContain(session.commit);
  });
});
