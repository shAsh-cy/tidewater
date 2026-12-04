import { describe, expect, it } from "vitest";
import { datasetFromDocument, LOADING, ready } from "../data/dataset";
import { bundle, fixture } from "../testing/harness";
import * as actions from "./actions";
import {
  activeData,
  heroFocus,
  heroFrame,
  heroScenario,
  isUserReport,
  openCell,
  openPlayback,
  playbackStepIndex,
} from "./selectors";
import { initialState, type AppState } from "./store";

const scenario = fixture("scenarios/append-only.json", "scenario");
const matrix = fixture("matrix.json", "matrix");
const playback = fixture("playbacks/engine-b--race-the-merge.json", "playback");

function apply(state: AppState, ...transitions: ((s: AppState) => AppState)[]): AppState {
  return transitions.reduce((s, t) => t(s), state);
}

const loaded = apply(
  initialState,
  actions.selectScenario("append-only"),
  actions.setScenario("append-only", ready(scenario)),
);

describe("view, theme and motion", () => {
  it("keeps the same state object when nothing changes", () => {
    expect(actions.setView("timelapse")(initialState)).toBe(initialState);
    expect(actions.setTheme("light")(initialState)).toBe(initialState);
    expect(actions.setView("cost")(initialState).view).toBe("cost");
    expect(actions.setTheme("dark")(initialState).theme).toBe("dark");
    expect(actions.setReducedMotion(true)(initialState).reducedMotion).toBe(true);
  });
});

describe("time-lapse", () => {
  it("starts playing when the scenario on screen arrives", () => {
    expect(loaded.hero).toMatchObject({ scenario: "append-only", frame: 0, playing: true });
    expect(heroScenario(loaded)).toBe(scenario);
    expect(heroFrame(loaded)).toBe(scenario.frames[0]);
  });

  it("does not autoplay under reduced motion, or for a scenario that is not on screen", () => {
    const reduced = apply(
      initialState,
      actions.setReducedMotion(true),
      actions.selectScenario("append-only"),
      actions.setScenario("append-only", ready(scenario)),
    );
    expect(reduced.hero.playing).toBe(false);
    const other = actions.setScenario("append-only", ready(scenario))(initialState);
    expect(other.hero).toBe(initialState.hero);
    expect(actions.setScenario("fragment-and-heal", LOADING)(initialState).hero.playing).toBe(false);
  });

  it("ticks to the last frame and stops", () => {
    let state = loaded;
    for (let i = 0; i < 10; i += 1) state = actions.tick()(state);
    expect(state.hero).toMatchObject({ frame: scenario.frames.length - 1, playing: false });
    expect(actions.tick()(state)).toBe(state);
  });

  it("does not tick before the scenario has loaded", () => {
    const waiting = actions.selectScenario("append-only")(initialState);
    expect(actions.tick()(waiting)).toBe(waiting);
  });

  it("pauses and clamps when the user scrubs", () => {
    expect(actions.setFrame(3)(loaded).hero).toMatchObject({ frame: 3, playing: false });
    expect(actions.setFrame(99)(loaded).hero.frame).toBe(scenario.frames.length - 1);
    expect(actions.setFrame(-4)(loaded).hero.frame).toBe(0);
    expect(actions.stepFrame(1)(actions.setFrame(2)(loaded)).hero.frame).toBe(3);
    expect(actions.setFrame(2)(initialState).hero.frame).toBe(0);
  });

  it("toggles play, restarting from the first frame at the end", () => {
    const paused = actions.togglePlaying()(loaded);
    expect(paused.hero.playing).toBe(false);
    expect(actions.togglePlaying()(actions.setFrame(2)(loaded)).hero).toMatchObject({
      frame: 2,
      playing: true,
    });
    const atEnd = actions.setFrame(99)(loaded);
    expect(actions.togglePlaying()(atEnd).hero).toMatchObject({ frame: 0, playing: true });
  });

  it("resolves the highlighted partition", () => {
    expect(heroFocus(initialState)).toBeNull();
    expect(heroFocus(loaded)).toBe("ts_day=2026-12-01");
    expect(heroFocus(actions.setFocus("ts_day=2026-12-03")(loaded))).toBe("ts_day=2026-12-03");
    expect(heroFocus(actions.setFocus("no-such-partition")(loaded))).toBe("ts_day=2026-12-01");
    const withFocus = fixture("scenarios/merge-pressure.json", "scenario");
    const state = apply(
      initialState,
      actions.selectScenario(withFocus.name),
      actions.setScenario(withFocus.name, ready(withFocus)),
    );
    expect(heroFocus(state)).toBe(withFocus.focus_partition);
  });

  it("tracks the hovered file without churning the state", () => {
    const file = scenario.frames[0]?.partitions[0]?.files[0];
    if (!file) throw new Error("fixture has no file");
    const hovered = actions.setHover({ partition: "ts_day=2026-12-01", file })(loaded);
    expect(hovered.hero.hover?.file).toBe(file);
    expect(actions.setHover({ partition: "ts_day=2026-12-01", file })(hovered)).toBe(hovered);
    expect(actions.setHover(null)(hovered).hero.hover).toBeNull();
    expect(actions.setHover(null)(loaded)).toBe(loaded);
  });
});

describe("matrix", () => {
  const ref = { engine: "engine-b", scenario: "race-the-merge", tier: "model" };
  const withMatrix = actions.setTopLevel("matrix", ready(matrix))(initialState);

  it("opens a cell and finds its playback", () => {
    const state = apply(withMatrix, actions.openCell(ref), actions.setPlayback(ref, ready(playback)));
    expect(openCell(state)?.status).toBe("finding");
    expect(openPlayback(state)).toEqual(ready(playback));
    expect(playbackStepIndex(state)).toBe(8);
    expect(playbackStepIndex(actions.setPlaybackStep(3)(state))).toBe(3);
  });

  it("selects the first step when nothing was violated", () => {
    const clean = fixture("playbacks/tidewater--race-the-merge.json", "playback");
    const state = apply(withMatrix, actions.openCell(clean), actions.setPlayback(clean, ready(clean)));
    expect(playbackStepIndex(state)).toBe(1);
    const empty = actions.setPlayback(clean, ready({ ...clean, steps: [] }))(state);
    expect(playbackStepIndex(empty)).toBeNull();
  });

  it("has nothing open by default", () => {
    expect(openCell(withMatrix)).toBeNull();
    expect(openCell(actions.openCell(ref)(initialState))).toBeNull();
    expect(openPlayback(withMatrix)).toBeUndefined();
    expect(playbackStepIndex(withMatrix)).toBeNull();
    expect(openCell(actions.openCell({ ...ref, engine: "nobody" })(withMatrix))).toBeNull();
  });
});

describe("cost", () => {
  it("patches the cost controls", () => {
    expect(actions.patchCost({ measure: "dollars", targetIndex: 2 })(initialState).cost).toMatchObject({
      measure: "dollars",
      targetIndex: 2,
      readsIndex: initialState.cost.readsIndex,
    });
  });
});

describe("user report", () => {
  const data = datasetFromDocument(bundle());

  it("switches every view to the dropped report", () => {
    const state = actions.showUserReport("mine.json", data, "matrix")(loaded);
    expect(isUserReport(state)).toBe(true);
    expect(activeData(state)).toBe(data);
    expect(state.view).toBe("matrix");
    expect(state.hero).toMatchObject({ scenario: "merge-pressure", frame: 0, playing: false });
  });

  it("keeps the current scenario name when the report has it, or has none", () => {
    const same = datasetFromDocument(scenario);
    expect(actions.showUserReport("s.json", same, "timelapse")(loaded).hero.scenario).toBe("append-only");
    const none = datasetFromDocument(fixture("soak.json", "soak"));
    expect(actions.showUserReport("s.json", none, "teeth")(loaded).hero.scenario).toBe("append-only");
  });

  it("does not autoplay evidence that arrives while a report is shown", () => {
    const state = apply(
      initialState,
      actions.showUserReport("mine.json", data, "timelapse"),
      actions.setScenario("merge-pressure", ready(scenario)),
    );
    expect(state.hero.playing).toBe(false);
  });

  it("records a rejected file and pauses", () => {
    const state = actions.dropFailed("bad.json", "not JSON")(loaded);
    expect(state.dropError).toEqual({ fileName: "bad.json", reason: "not JSON" });
    expect(state.hero.playing).toBe(false);
  });

  it("goes back to the published evidence", () => {
    const state = apply(loaded, actions.showUserReport("mine.json", data, "cost"), actions.backToEvidence());
    expect(state.user).toBeNull();
    expect(state.dropError).toBeNull();
    expect(state.hero.scenario).toBe("fragment-and-heal");
    expect(activeData(state)).toBe(state.evidence);
  });
});
