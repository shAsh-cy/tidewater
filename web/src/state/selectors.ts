// Derived reads of the state. Each returns a primitive or a reference already held in the state.
import { playbackKey, readyData, type Dataset, type Resource } from "../data/dataset";
import { partitionNames } from "../basin/plan";
import { explainingSteps } from "../matrix/explain";
import type { Cell, Playback, Scenario } from "../generated/report";
import type { AppState } from "./store";

export function activeData(state: AppState): Dataset {
  return state.user?.data ?? state.evidence;
}

export function isUserReport(state: AppState): boolean {
  return state.user !== null;
}

export function shownResource(state: AppState): Resource<Scenario> | undefined {
  return activeData(state).scenarios[state.lapse.scenario];
}

/** The published evidence is complete without a scenario of the name that is asked for. */
export function isUnknownScenario(state: AppState): boolean {
  const { scenario } = state.lapse;
  const matrix = readyData(state.evidence.matrix);
  return (
    state.user === null &&
    shownResource(state)?.status === "missing" &&
    matrix !== null &&
    !matrix.scenarios.some(({ name }) => name === scenario)
  );
}

export function shownScenario(state: AppState): Scenario | null {
  return readyData(shownResource(state));
}

/** The partition whose files are listed: the reader's pick, else the scenario's focus, else the first. */
export function shownPartition(state: AppState): string | null {
  const scenario = shownScenario(state);
  if (!scenario) return null;
  const names = partitionNames(scenario);
  const wanted = state.lapse.focus ?? scenario.focus_partition ?? null;
  return wanted !== null && names.includes(wanted) ? wanted : (names[0] ?? null);
}

export function openCell(state: AppState): Cell | null {
  const ref = state.matrix.cell;
  const matrix = readyData(activeData(state).matrix);
  if (!ref || !matrix) return null;
  return matrix.cells.find((c) => playbackKey(c) === playbackKey(ref)) ?? null;
}

export function openPlayback(state: AppState): Resource<Playback> | undefined {
  const ref = state.matrix.cell;
  return ref ? activeData(state).playbacks[playbackKey(ref)] : undefined;
}

/**
 * The step shown in the playback: the user's pick, else the first step that explains the result
 * of the cell (the violating step, or the run that shows why a cell was not exercised), else the
 * first step.
 */
export function playbackStepIndex(state: AppState): number | null {
  const playback = readyData(openPlayback(state));
  if (!playback) return null;
  const explained = explainingSteps(playback, openCell(state)).find((index) =>
    playback.steps.some((step) => step.index === index),
  );
  return state.matrix.step ?? explained ?? playback.steps[0]?.index ?? null;
}
