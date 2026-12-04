// Pure state transitions. Each takes the arguments and returns a function for store.update.
import {
  playbackKey,
  type CellRef,
  type Dataset,
  type Resource,
  type TopLevel,
  type TopLevelKind,
} from "../data/dataset";
import type { Theme } from "../design/tokens";
import type { Playback, Scenario } from "../generated/report";
import { heroScenario } from "./selectors";
import {
  DEFAULT_SCENARIO,
  initialState,
  type AppState,
  type CostState,
  type HoveredFile,
  type ViewId,
} from "./store";

type Transition = (state: AppState) => AppState;

export function setView(view: ViewId): Transition {
  return (state) => (state.view === view ? state : { ...state, view });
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

/** Stores a fetched scenario. The time-lapse starts playing when the scenario on screen arrives. */
export function setScenario(name: string, resource: Resource<Scenario>): Transition {
  return (state) => {
    const evidence = { ...state.evidence, scenarios: { ...state.evidence.scenarios, [name]: resource } };
    const onScreen = state.user === null && state.hero.scenario === name && resource.status === "ready";
    const hero = onScreen ? { ...state.hero, frame: 0, playing: !state.reducedMotion } : state.hero;
    return { ...state, evidence, hero };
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
    hero: { scenario: name, frame: 0, playing: !state.reducedMotion, focus: null, hover: null },
  });
}

function lastFrame(state: AppState): number {
  return Math.max(0, (heroScenario(state)?.frames.length ?? 1) - 1);
}

/** Moves the scrubber and pauses: the user has taken over. */
export function setFrame(frame: number): Transition {
  return (state) => {
    const clamped = Math.min(Math.max(0, Math.round(frame)), lastFrame(state));
    return { ...state, hero: { ...state.hero, frame: clamped, playing: false, hover: null } };
  };
}

export function stepFrame(delta: number): Transition {
  return (state) => setFrame(state.hero.frame + delta)(state);
}

/** One playback tick: advance while playing and stop on the last frame. */
export function tick(): Transition {
  return (state) => {
    if (!state.hero.playing || heroScenario(state) === null) return state;
    const last = lastFrame(state);
    const frame = Math.min(state.hero.frame + 1, last);
    return { ...state, hero: { ...state.hero, frame, playing: frame < last, hover: null } };
  };
}

/** Play and pause. Pressing play on the last frame starts again from the first. */
export function togglePlaying(): Transition {
  return (state) => {
    if (state.hero.playing) return { ...state, hero: { ...state.hero, playing: false } };
    const frame = state.hero.frame >= lastFrame(state) ? 0 : state.hero.frame;
    return { ...state, hero: { ...state.hero, frame, playing: true } };
  };
}

export function setFocus(partition: string): Transition {
  return (state) => ({ ...state, hero: { ...state.hero, focus: partition } });
}

export function setHover(hover: HoveredFile | null): Transition {
  return (state) => {
    const same =
      state.hero.hover?.file[0] === hover?.file[0] && state.hero.hover?.partition === hover?.partition;
    return same ? state : { ...state, hero: { ...state.hero, hover } };
  };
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

/** Switches every view to the dropped report. */
export function showUserReport(fileName: string, data: Dataset, view: ViewId): Transition {
  return (state) => ({
    ...state,
    view,
    user: { fileName, data },
    dropError: null,
    hero: { ...initialState.hero, scenario: firstScenario(data, state.hero.scenario) },
    matrix: initialState.matrix,
  });
}

export function dropFailed(fileName: string, reason: string): Transition {
  return (state) => ({ ...state, dropError: { fileName, reason }, hero: { ...state.hero, playing: false } });
}

/** Leaves the dropped report (or its error) and shows the published evidence again. */
export function backToEvidence(): Transition {
  return (state) => ({
    ...state,
    user: null,
    dropError: null,
    hero: { ...initialState.hero, scenario: DEFAULT_SCENARIO },
    matrix: initialState.matrix,
  });
}
