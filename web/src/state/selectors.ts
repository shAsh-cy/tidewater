// Derived reads of the state. Each returns a primitive or a reference already held in the state.
import { playbackKey, readyData, type Dataset, type Resource } from "../data/dataset";
import type { Cell, Frame, Playback, Scenario } from "../generated/report";
import type { AppState } from "./store";

export function activeData(state: AppState): Dataset {
  return state.user?.data ?? state.evidence;
}

export function isUserReport(state: AppState): boolean {
  return state.user !== null;
}

export function heroResource(state: AppState): Resource<Scenario> | undefined {
  return activeData(state).scenarios[state.hero.scenario];
}

export function heroScenario(state: AppState): Scenario | null {
  return readyData(heroResource(state));
}

export function heroFrame(state: AppState): Frame | null {
  return heroScenario(state)?.frames[state.hero.frame] ?? null;
}

/** The highlighted partition: the user's pick, else the scenario's focus, else the first band. */
export function heroFocus(state: AppState): string | null {
  const scenario = heroScenario(state);
  if (!scenario) return null;
  const names = scenario.frames[0]?.partitions.map((p) => p.partition) ?? [];
  const wanted = state.hero.focus ?? scenario.focus_partition ?? null;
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

/** The step shown in the playback: the user's pick, else the violating step, else the first. */
export function playbackStepIndex(state: AppState): number | null {
  const playback = readyData(openPlayback(state));
  if (!playback) return null;
  return state.matrix.step ?? playback.violation?.step ?? playback.steps[0]?.index ?? null;
}
