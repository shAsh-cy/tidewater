// Everything the views can ask for. Built once at the entry point with its dependencies passed in;
// side effects (fetching evidence, reading a dropped file) live here, state transitions in actions.ts.
import { createContext, useContext } from "react";
import {
  datasetFromDocument,
  LOADING,
  missing,
  playbackKey,
  ready,
  readyData,
  TOP_LEVEL_KINDS,
  type CellRef,
  type Resource,
  type TopLevelKind,
} from "../data/dataset";
import {
  parseDocument,
  parseReportFile,
  type DocumentKind,
  type ReportFile,
  type Validators,
} from "../data/parse";
import { otherTheme } from "../design/theme";
import type { TidewaterDocument } from "../generated/report";
import * as actions from "../state/actions";
import type { AppState, CostState, HoveredFile, Store, ViewId } from "../state/store";

export interface FetchedResponse {
  readonly ok: boolean;
  readonly status: number;
  readonly headers: { get: (name: string) => string | null };
  text: () => Promise<string>;
}

export interface ControllerDeps {
  readonly store: Store<AppState>;
  readonly fetch: (url: string) => Promise<FetchedResponse>;
  /** URL prefix of the published evidence, ending in a slash. */
  readonly evidenceUrl: string;
  /** Loads the precompiled validators (a separate chunk, so it stays out of the initial script). */
  readonly loadValidators: () => Promise<Validators>;
}

type DocumentOf<K extends DocumentKind> = Extract<TidewaterDocument, { kind: K }>;

const VIEW_FOR_KIND: Readonly<Partial<Record<DocumentKind, ViewId>>> = {
  scenario: "timelapse",
  matrix: "matrix",
  playback: "matrix",
  cost: "cost",
  benchmarks: "cost",
  mutants: "teeth",
  soak: "teeth",
};

function errorText(error: unknown): string {
  return error instanceof Error ? error.message : "unknown error";
}

/**
 * The top-level documents a view shows itself. The summary and the matrix are not listed: the
 * strip and the scenario picker need them on every view.
 */
const KINDS_OF_VIEW: Readonly<Record<ViewId, readonly TopLevelKind[]>> = {
  timelapse: [],
  matrix: [],
  cost: ["cost", "benchmarks"],
  teeth: ["mutants", "soak"],
};

/** The engine whose runs the time-lapse shows. Its name prefixes the scenario files of the harness. */
const REFERENCE_ENGINE = "tidewater";

export class Controller {
  readonly #deps: ControllerDeps;

  constructor(deps: ControllerDeps) {
    this.#deps = deps;
  }

  get store(): Store<AppState> {
    return this.#deps.store;
  }

  /**
   * Fetches the published evidence in two rounds. First what the first screen needs: the hero
   * scenario, which gates the first painted frame, the summary, the matrix, and the documents of
   * the view that is open. The other documents follow once those have arrived, so reading and
   * validating them does not compete with the first frame.
   */
  async start(): Promise<void> {
    const { hero, view } = this.store.getSnapshot();
    const first = new Set<TopLevelKind>(["summary", "matrix", ...KINDS_OF_VIEW[view]]);
    await Promise.all([
      this.#loadScenario(hero.scenario),
      ...TOP_LEVEL_KINDS.filter((kind) => first.has(kind)).map((kind) => this.#loadTopLevel(kind)),
    ]);
    await Promise.all(
      TOP_LEVEL_KINDS.filter((kind) => !first.has(kind)).map((kind) => this.#loadTopLevel(kind)),
    );
  }

  async #loadTopLevel(kind: TopLevelKind): Promise<void> {
    const resource = await this.#fetchDocument(`${kind}.json`, kind);
    // Each kind's resource has the type its slot expects; the union is too wide for the checker.
    this.store.update(actions.setTopLevel(kind, resource as never));
  }

  /** Fetches the published evidence again, for the "Try again" action of an error panel. */
  retry(): void {
    void this.start();
  }

  navigate(view: ViewId): void {
    this.store.update(actions.setView(view));
  }

  toggleTheme(): void {
    this.store.update((s) => actions.setTheme(otherTheme(s.theme))(s));
  }

  selectScenario(name: string): void {
    this.store.update(actions.selectScenario(name));
    const state = this.store.getSnapshot();
    if (state.user === null && state.evidence.scenarios[name] === undefined) void this.#loadScenario(name);
  }

  setFrame(frame: number): void {
    this.store.update(actions.setFrame(frame));
  }

  stepFrame(delta: number): void {
    this.store.update(actions.stepFrame(delta));
  }

  togglePlaying(): void {
    this.store.update(actions.togglePlaying());
  }

  setFocus(partition: string): void {
    this.store.update(actions.setFocus(partition));
  }

  setHover(hover: HoveredFile | null): void {
    this.store.update(actions.setHover(hover));
  }

  openCell(cell: CellRef | null): void {
    this.store.update(actions.openCell(cell));
    if (cell) void this.#loadPlaybackFor(cell);
  }

  setPlaybackStep(step: number): void {
    this.store.update(actions.setPlaybackStep(step));
  }

  patchCost(patch: Partial<CostState>): void {
    this.store.update(actions.patchCost(patch));
  }

  /** Validates a file the user chose and shows it. The file is read in the page and sent nowhere. */
  async openFile(file: ReportFile): Promise<void> {
    let result;
    try {
      result = await parseReportFile(file, await this.#deps.loadValidators());
    } catch (error) {
      this.store.update(actions.dropFailed(file.name, `The file could not be read (${errorText(error)}).`));
      return;
    }
    if (!result.ok) {
      this.store.update(actions.dropFailed(file.name, result.reason));
      return;
    }
    const doc = result.doc;
    const view = VIEW_FOR_KIND[doc.kind] ?? this.store.getSnapshot().view;
    this.store.update(actions.showUserReport(file.name, datasetFromDocument(doc), view));
    if (doc.kind === "playback") this.store.update(actions.openCell(doc));
  }

  backToEvidence(): void {
    this.store.update(actions.backToEvidence());
    const state = this.store.getSnapshot();
    if (state.evidence.scenarios[state.hero.scenario] === undefined)
      void this.#loadScenario(state.hero.scenario);
  }

  async #loadScenario(name: string): Promise<void> {
    this.store.update(actions.setScenario(name, LOADING));
    const file = encodeURIComponent(name);
    // The harness writes the time-lapse of its own engine as <engine>-<scenario>.json, so that
    // name is asked for first. The plain name is the fallback, for evidence put together by hand.
    const written = await this.#fetchDocument(`scenarios/${REFERENCE_ENGINE}-${file}.json`, "scenario");
    let resource = written;
    if (resource.status === "missing") {
      resource = await this.#fetchDocument(`scenarios/${file}.json`, "scenario");
    }
    // With neither file there, the page names the one the harness writes: one name for the
    // time-lapse file in the empty state, the error state and the strip.
    this.store.update(actions.setScenario(name, resource.status === "missing" ? written : resource));
  }

  async #loadPlaybackFor(ref: CellRef): Promise<void> {
    const state = this.store.getSnapshot();
    if (state.user !== null || state.evidence.playbacks[playbackKey(ref)] !== undefined) return;
    const cell = readyData(state.evidence.matrix)?.cells.find((c) => playbackKey(c) === playbackKey(ref));
    if (!cell?.playback) return;
    this.store.update(actions.setPlayback(ref, LOADING));
    const resource = await this.#fetchDocument(
      `playbacks/${encodeURIComponent(cell.playback)}.json`,
      "playback",
    );
    this.store.update(actions.setPlayback(ref, resource));
  }

  async #fetchDocument<K extends DocumentKind>(path: string, kind: K): Promise<Resource<DocumentOf<K>>> {
    const failed = (reason: string, transient = false): Resource<DocumentOf<K>> => ({
      status: "error",
      path,
      reason,
      transient,
    });
    try {
      const [response, validators] = await Promise.all([
        this.#deps.fetch(`${this.#deps.evidenceUrl}${path}`),
        this.#deps.loadValidators(),
      ]);
      // A static host answers a missing file with 404, or with the page itself as a fallback.
      const isPage = response.headers.get("content-type")?.includes("text/html") ?? false;
      if (response.status === 404 || isPage) return missing(path);
      if (!response.ok) return failed(`The server answered with status ${response.status}.`, true);
      const result = parseDocument(await response.text(), validators);
      if (!result.ok) return failed(result.reason);
      if (result.doc.kind !== kind) return failed(`Expected a ${kind} document, found ${result.doc.kind}.`);
      return ready(result.doc as DocumentOf<K>, path);
    } catch (error) {
      return failed(`The file could not be fetched (${errorText(error)}).`, true);
    }
  }
}

export const ControllerContext = createContext<Controller | null>(null);

export function useController(): Controller {
  const controller = useContext(ControllerContext);
  if (!controller) throw new Error("ControllerContext is not provided");
  return controller;
}
