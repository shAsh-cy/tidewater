// The state of the explorer, read through useStore(selector).
import { loadingDataset, type CellRef, type Dataset } from "../data/dataset";
import type { Theme } from "../design/tokens";
import type { FileBox } from "../generated/report";
import { bindStore, createStore } from "./external";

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

export { createStore, type Store } from "./external";

export const appStore = createStore<AppState>(initialState);

/** Tests and the entry point supply their own store through the context; the default is appStore. */
export const { StoreContext, useStore } = bindStore(appStore);
