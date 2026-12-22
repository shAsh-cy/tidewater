import { describe, expect, it } from "vitest";
import { fullestFrame } from "../basin/plan";
import { datasetFromDocument, LOADING, ready } from "../data/dataset";
import { bundle, fixture } from "../testing/harness";
import * as actions from "./actions";
import {
  activeData,
  isUserReport,
  openCell,
  openPlayback,
  playbackStepIndex,
  shownPartition,
  shownScenario,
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
    expect(loaded.lapse).toMatchObject({ scenario: "append-only", frame: 0, playing: true });
    expect(shownScenario(loaded)).toBe(scenario);
  });

  it("does not autoplay under reduced motion, or for a scenario that is not on screen", () => {
    const reduced = apply(
      initialState,
      actions.setReducedMotion(true),
      actions.selectScenario("append-only"),
      actions.setScenario("append-only", ready(scenario)),
    );
    expect(reduced.lapse).toMatchObject({ frame: fullestFrame(scenario), playing: false });
    const other = actions.setScenario("append-only", ready(scenario))(initialState);
    expect(other.lapse).toBe(initialState.lapse);
    expect(actions.setScenario("fragment-and-heal", LOADING)(initialState).lapse.playing).toBe(false);
  });

  it("ticks to the last frame and stops", () => {
    let state = loaded;
    for (let i = 0; i < 10; i += 1) state = actions.tick()(state);
    expect(state.lapse).toMatchObject({ frame: scenario.frames.length - 1, playing: false });
    expect(actions.tick()(state)).toBe(state);
  });

  it("does not tick before the scenario has loaded", () => {
    const waiting = actions.selectScenario("append-only")(initialState);
    expect(actions.tick()(waiting)).toBe(waiting);
  });

  it("pauses and clamps when the user scrubs", () => {
    expect(actions.setFrame(3)(loaded).lapse).toMatchObject({ frame: 3, playing: false });
    expect(actions.setFrame(99)(loaded).lapse.frame).toBe(scenario.frames.length - 1);
    expect(actions.setFrame(-4)(loaded).lapse.frame).toBe(0);
    expect(actions.setFrame(2)(initialState).lapse.frame).toBe(0);
  });

  it("toggles play, restarting from the first frame at the end", () => {
    const paused = actions.togglePlaying()(loaded);
    expect(paused.lapse.playing).toBe(false);
    expect(actions.togglePlaying()(actions.setFrame(2)(loaded)).lapse).toMatchObject({
      frame: 2,
      playing: true,
    });
    const atEnd = actions.setFrame(99)(loaded);
    expect(actions.togglePlaying()(atEnd).lapse).toMatchObject({ frame: 0, playing: true });
  });

  it("resolves the highlighted partition", () => {
    expect(shownPartition(initialState)).toBeNull();
    expect(shownPartition(loaded)).toBe("ts_day=2026-12-01");
    expect(shownPartition(actions.setFocus("ts_day=2026-12-03")(loaded))).toBe("ts_day=2026-12-03");
    expect(shownPartition(actions.setFocus("no-such-partition")(loaded))).toBe("ts_day=2026-12-01");
    const withFocus = fixture("scenarios/merge-pressure.json", "scenario");
    const state = apply(
      initialState,
      actions.selectScenario(withFocus.name),
      actions.setScenario(withFocus.name, ready(withFocus)),
    );
    expect(shownPartition(state)).toBe(withFocus.focus_partition);
  });

  it("tracks the file under the pointer without churning the state", () => {
    const file = scenario.frames[0]?.partitions[0]?.files[0];
    if (!file) throw new Error("fixture has no file");
    const at = { partition: "ts_day=2026-12-01", file, x: 3, y: 4 };
    const pointed = actions.pointAt(at)(loaded);
    expect(pointed.lapse.pointed).toBe(at);
    expect(actions.pointAt(at)(pointed)).toBe(pointed);
    // The file under the pointer can be gone in another frame.
    expect(actions.setFrame(2)(pointed).lapse.pointed).toBeNull();
    expect(actions.pointAt(null)(loaded)).toBe(loaded);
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
  const own = (fileName: string, held: typeof data) => ({ fileName, source: null, data: held });

  it("switches every view to the dropped report", () => {
    const state = actions.showUserReport(own("mine.json", data), "matrix")(loaded);
    expect(isUserReport(state)).toBe(true);
    expect(activeData(state)).toBe(data);
    expect(state.view).toBe("matrix");
    expect(state.lapse).toMatchObject({ scenario: "merge-pressure", frame: 0, playing: true });
  });

  it("rests on the fullest moment of the report under reduced motion", () => {
    const reduced = actions.setReducedMotion(true)(loaded);
    const state = actions.showUserReport(own("mine.json", data), "timelapse")(reduced);
    const shown = shownScenario(state);
    expect(state.lapse).toMatchObject({ frame: shown && fullestFrame(shown), playing: false });
  });

  it("keeps the current scenario name when the report has it, or has none", () => {
    const same = datasetFromDocument(scenario);
    expect(actions.showUserReport(own("s.json", same), "timelapse")(loaded).lapse.scenario).toBe(
      "append-only",
    );
    const none = datasetFromDocument(fixture("soak.json", "soak"));
    expect(actions.showUserReport(own("s.json", none), "bugs")(loaded).lapse).toMatchObject({
      scenario: "append-only",
      playing: false,
    });
  });

  it("does not autoplay evidence that arrives while a report is shown", () => {
    const paused = apply(
      initialState,
      actions.showUserReport(own("mine.json", data), "timelapse"),
      actions.setFrame(1),
    );
    expect(actions.setScenario("merge-pressure", ready(scenario))(paused).lapse).toBe(paused.lapse);
  });

  it("records a rejected file and pauses", () => {
    const state = actions.dropFailed("bad.json", "not JSON")(loaded);
    expect(state.dropError).toEqual({ fileName: "bad.json", reason: "not JSON" });
    expect(state.lapse.playing).toBe(false);
  });

  it("puts a view in the place of the message about a rejected file", () => {
    const failed = actions.dropFailed("bad.json", "not JSON")(loaded);
    expect(actions.setView("timelapse")(failed).dropError).toBeNull();
  });

  it("goes back to the published evidence", () => {
    const state = apply(
      loaded,
      actions.showUserReport(own("mine.json", data), "cost"),
      actions.backToEvidence(),
    );
    expect(state.user).toBeNull();
    expect(state.dropError).toBeNull();
    expect(state.lapse.scenario).toBe("fragment-and-heal");
    expect(activeData(state)).toBe(state.evidence);
  });
});
