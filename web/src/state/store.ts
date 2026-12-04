// A small external store: subscribe and snapshot, read through useStore(selector).
import { createContext, useContext, useSyncExternalStore } from "react";
import { loadingDataset, type CellRef, type Dataset } from "../data/dataset";
import type { Theme } from "../design/tokens";
import type { FileBox } from "../generated/report";

export type ViewId = "timelapse" | "matrix" | "cost" | "teeth";

export const VIEW_IDS: readonly ViewId[] = ["timelapse", "matrix", "cost", "teeth"];

export const DEFAULT_SCENARIO = "fragment-and-heal";

export interface HoveredFile {
  readonly partition: string;
  readonly file: FileBox;
}

export interface HeroState {
  readonly scenario: string;
  readonly frame: number;
  readonly playing: boolean;
  /** Partition the user picked; null follows the scenario's own focus. */
  readonly focus: string | null;
  readonly hover: HoveredFile | null;
}

export interface MatrixState {
  readonly cell: CellRef | null;
  /** Selected step index in the open playback; null selects the violating step or the first. */
  readonly step: number | null;
}

export type CostMeasure = "class_a" | "class_b" | "bytes_written" | "dollars";

export interface CostState {
  /** Price table id; null selects the first table in the document. */
  readonly priceTable: string | null;
  readonly measure: CostMeasure;
  /** Operation id the what-if panel starts from; null selects the first compaction. */
  readonly operation: string | null;
  readonly targetIndex: number;
  readonly readsIndex: number;
}

export interface UserReport {
  readonly fileName: string;
  readonly data: Dataset;
}

export interface DropError {
  readonly fileName: string;
  readonly reason: string;
}

export interface AppState {
  readonly view: ViewId;
  readonly theme: Theme;
  readonly reducedMotion: boolean;
  /** Published evidence fetched from /evidence/. */
  readonly evidence: Dataset;
  /** A report the user dropped. While set, every view reads it instead of the evidence. */
  readonly user: UserReport | null;
  readonly dropError: DropError | null;
  readonly hero: HeroState;
  readonly matrix: MatrixState;
  readonly cost: CostState;
}

export const initialState: AppState = {
  view: "timelapse",
  theme: "light",
  reducedMotion: false,
  evidence: loadingDataset(),
  user: null,
  dropError: null,
  hero: { scenario: DEFAULT_SCENARIO, frame: 0, playing: false, focus: null, hover: null },
  matrix: { cell: null, step: null },
  cost: { priceTable: null, measure: "class_a", operation: null, targetIndex: 4, readsIndex: 6 },
};

type Listener = () => void;

export interface Store<S> {
  getSnapshot: () => S;
  subscribe: (listener: Listener) => () => void;
  update: (fn: (state: S) => S) => void;
}

export function createStore<S>(initial: S): Store<S> {
  let state = initial;
  const listeners = new Set<Listener>();
  return {
    getSnapshot: () => state,
    subscribe: (listener) => {
      listeners.add(listener);
      return () => {
        listeners.delete(listener);
      };
    },
    update: (fn) => {
      const next = fn(state);
      if (next !== state) {
        state = next;
        listeners.forEach((listener) => {
          listener();
        });
      }
    },
  };
}

export const appStore = createStore<AppState>(initialState);

/** Lets tests and the entry point supply their own store; the default is appStore. */
export const StoreContext = createContext<Store<AppState>>(appStore);

/** Selectors must return a primitive or a reference held in the state, never a new object. */
export function useStore<T>(selector: (state: AppState) => T, store?: Store<AppState>): T {
  const fromContext = useContext(StoreContext);
  const source = store ?? fromContext;
  return useSyncExternalStore(source.subscribe, () => selector(source.getSnapshot()));
}
