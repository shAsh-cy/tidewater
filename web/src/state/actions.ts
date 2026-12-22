// Pure state transitions. Each takes the arguments and returns a function for store.update.
import type { PointedFile } from "../basin/BasinView";
import { fullestFrame } from "../basin/plan";
import {
  playbackKey,
  readyData,
  type CellRef,
  type Dataset,
  type Resource,
  type TopLevel,
  type TopLevelKind,
} from "../data/dataset";
import type { Theme } from "../design/tokens";
import type { Playback, Scenario } from "../generated/report";
import { activeData, shownScenario } from "./selectors";
import {
  DEFAULT_SCENARIO,
  initialState,
  type AppState,
  type CostState,
  type UserReport,
  type ViewId,
} from "./store";

type Transition = (state: AppState) => AppState;

/** Shows a view. It takes the place of a message about a file that could not be read. */
export function setView(view: ViewId): Transition {
  return (state) =>
    state.view === view && state.dropError === null ? state : { ...state, view, dropError: null };
}

export function setTheme(theme: Theme): Transition {
  return (state) => (state.theme === theme ? state : { ...state, theme });
}

export function setReducedMotion(reducedMotion: boolean): Transition {
  return (state) => ({ ...state, reducedMotion });
}

export function setTopLevel<K extends TopLevelKind>(kind: K, resource: TopLevel[K]): Transition {
  return (state) => ({ ...state, evidence: { ...state.evidence, [kind]: resource } });
}

/** Where the time-lapse of a scenario begins. It plays from the first frame, or rests on the fullest. */
function beginning(
  { reducedMotion }: AppState,
  scenario: Scenario | null,
): { frame: number; playing: boolean } {
  return reducedMotion && scenario
    ? { frame: fullestFrame(scenario), playing: false }
    : { frame: 0, playing: !reducedMotion };
}

/** Stores a fetched scenario. The time-lapse starts playing when the scenario on screen arrives. */
export function setScenario(name: string, resource: Resource<Scenario>): Transition {
  return (state) => {
    const evidence = { ...state.evidence, scenarios: { ...state.evidence.scenarios, [name]: resource } };
    const onScreen = state.user === null && state.lapse.scenario === name && resource.status === "ready";
    const lapse = onScreen ? { ...state.lapse, ...beginning(state, resource.data) } : state.lapse;
    return { ...state, evidence, lapse };
  };
}

export function setPlayback(ref: CellRef, resource: Resource<Playback>): Transition {
  return (state) => ({
    ...state,
    evidence: { ...state.evidence, playbacks: { ...state.evidence.playbacks, [playbackKey(ref)]: resource } },
  });
}

export function selectScenario(name: string): Transition {
  return (state) => ({
    ...state,
    lapse: {
      scenario: name,
      focus: null,
      pointed: null,
      ...beginning(state, readyData(activeData(state).scenarios[name])),
    },
  });
}

function lastFrame(state: AppState): number {
  return Math.max(0, (shownScenario(state)?.frames.length ?? 1) - 1);
}

/** Moves the scrubber and pauses: the user has taken over. */
export function setFrame(frame: number): Transition {
  return (state) => {
    const clamped = Math.min(Math.max(0, Math.round(frame)), lastFrame(state));
    return { ...state, lapse: { ...state.lapse, frame: clamped, playing: false, pointed: null } };
  };
}

/** The next frame while the time-lapse plays. It stops on the last one. */
export function tick(): Transition {
  return (state) => {
    if (!state.lapse.playing || shownScenario(state) === null) return state;
    const last = lastFrame(state);
    const frame = Math.min(state.lapse.frame + 1, last);
    return { ...state, lapse: { ...state.lapse, frame, playing: frame < last, pointed: null } };
  };
}

/** Play and pause. Pressing play on the last frame starts again from the first. */
export function togglePlaying(): Transition {
  return (state) => {
    if (state.lapse.playing) return { ...state, lapse: { ...state.lapse, playing: false } };
    const frame = state.lapse.frame >= lastFrame(state) ? 0 : state.lapse.frame;
    return { ...state, lapse: { ...state.lapse, frame, playing: true } };
  };
}

export function setFocus(partition: string): Transition {
  return (state) => ({ ...state, lapse: { ...state.lapse, focus: partition } });
}

export function pointAt(pointed: PointedFile | null): Transition {
  return (state) =>
    state.lapse.pointed === pointed ? state : { ...state, lapse: { ...state.lapse, pointed } };
}

export function openCell(cell: CellRef | null): Transition {
  return (state) => ({ ...state, matrix: { cell, step: null } });
}

export function setPlaybackStep(step: number): Transition {
  return (state) => ({ ...state, matrix: { ...state.matrix, step } });
}

export function patchCost(patch: Partial<CostState>): Transition {
  return (state) => ({ ...state, cost: { ...state.cost, ...patch } });
}

function firstScenario(data: Dataset, preferred: string): string {
  const names = Object.keys(data.scenarios);
  return names.includes(preferred) ? preferred : (names[0] ?? preferred);
}

/** Switches every view to a report of the reader. */
export function showUserReport(report: UserReport, view: ViewId): Transition {
  return (state) => {
    const scenario = firstScenario(report.data, state.lapse.scenario);
    const held = readyData(report.data.scenarios[scenario]);
    return {
      ...state,
      view,
      user: report,
      dropError: null,
      lapse: { ...initialState.lapse, scenario, ...(held ? beginning(state, held) : {}) },
      matrix: initialState.matrix,
    };
  };
}

export function dropFailed(fileName: string, reason: string): Transition {
  return (state) => ({
    ...state,
    dropError: { fileName, reason },
    lapse: { ...state.lapse, playing: false },
  });
}

/** Leaves the dropped report (or its error) and shows the published evidence again. */
export function backToEvidence(): Transition {
  return (state) => ({
    ...state,
    user: null,
    dropError: null,
    lapse: { ...initialState.lapse, scenario: DEFAULT_SCENARIO },
    matrix: initialState.matrix,
  });
}
