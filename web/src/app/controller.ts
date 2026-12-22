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
  type CellRef,
  type Resource,
  type TopLevelKind,
} from "../data/dataset";
import {
  parseDocument,
  parseReportFile,
  readReport,
  type DocumentKind,
  type ReportFile,
  type Validators,
} from "../data/parse";
import { otherTheme } from "../design/theme";
import * as actions from "../state/actions";
import type { BasinSource } from "../basin/BasinView";
import type { Scenario, TidewaterDocument } from "../generated/report";
import { shownPartition } from "../state/selectors";
import type { Place } from "../shell/address";
import {
  DEFAULT_SCENARIO,
  type AppState,
  type CostState,
  type ReportSource,
  type Store,
  type ViewId,
} from "../state/store";

export interface FetchedResponse {
  readonly ok: boolean;
  readonly status: number;
  readonly headers: { get: (name: string) => string | null };
  /** Null for an answer that carries nothing. */
  readonly body: ReadableStream<Uint8Array<ArrayBuffer>> | null;
  text: () => Promise<string>;
}

export interface ControllerDeps {
  readonly store: Store<AppState>;
  readonly fetch: (url: string) => Promise<FetchedResponse>;
  /** URL prefix of the published evidence, ending in a slash. */
  readonly evidenceUrl: string;
  readonly validators: Validators;
}

type DocumentOf<K extends DocumentKind> = Extract<TidewaterDocument, { kind: K }>;

const VIEW_FOR_KIND: Readonly<Partial<Record<DocumentKind, ViewId>>> = {
  scenario: "timelapse",
  matrix: "matrix",
  playback: "matrix",
  cost: "cost",
  benchmarks: "cost",
  mutants: "bugs",
  soak: "bugs",
};

function errorText(error: unknown): string {
  return error instanceof Error ? error.message : "unknown error";
}

/** The top-level documents a view shows. The time-lapse names its scenarios from the matrix. */
const KINDS_OF_VIEW: Readonly<Record<ViewId, readonly TopLevelKind[]>> = {
  timelapse: ["matrix"],
  matrix: ["matrix"],
  cost: ["cost", "benchmarks"],
  bugs: ["mutants", "soak"],
};

/** The engine whose runs the time-lapse shows. Its name prefixes the scenario files of the harness. */
const REFERENCE_ENGINE = "tidewater";

export class Controller {
  readonly #deps: ControllerDeps;
  readonly #asked = new Set<TopLevelKind>();
  /** One source for each scenario, so that the drawing keeps its place. */
  readonly #sources = new WeakMap<Scenario, BasinSource>();

  constructor(deps: ControllerDeps) {
    this.#deps = deps;
  }

  get store(): Store<AppState> {
    return this.#deps.store;
  }

  /** Fetches the published evidence that the open view shows. */
  start(): Promise<void> {
    return this.#need(this.store.getSnapshot().view);
  }

  /** Asks for what a view shows and nobody has asked for yet. A report of the reader has it all. */
  async #need(view: ViewId): Promise<void> {
    const { user, lapse, evidence } = this.store.getSnapshot();
    if (user !== null) return;
    const kinds = KINDS_OF_VIEW[view].filter((kind) => !this.#asked.has(kind));
    for (const kind of kinds) this.#asked.add(kind);
    const missesScenario = view === "timelapse" && evidence.scenarios[lapse.scenario] === undefined;
    await Promise.all([
      ...(missesScenario ? [this.#loadScenario(lapse.scenario)] : []),
      ...kinds.map((kind) => this.#loadTopLevel(kind)),
    ]);
    // A run that the address names can be asked for once the matrix says where it is.
    const { cell } = this.store.getSnapshot().matrix;
    if (view === "matrix" && cell) await this.#loadPlaybackFor(cell);
  }

  async #loadTopLevel(kind: TopLevelKind): Promise<void> {
    const resource = await this.#fetchDocument(`${kind}.json`, kind);
    // Each kind's resource has the type its slot expects; the union is too wide for the checker.
    this.store.update(actions.setTopLevel(kind, resource as never));
  }

  /** Fetches the evidence of the view again, for the "Try again" action of an error panel. */
  retry(): void {
    this.#asked.clear();
    const { view, lapse } = this.store.getSnapshot();
    if (view === "timelapse") void this.#loadScenario(lapse.scenario);
    void this.#need(view);
  }

  navigate(view: ViewId): void {
    this.store.update(actions.setView(view));
    void this.#need(view);
  }

  /** Goes to a place that an address names, in one change, so that no address in between is kept. */
  show({ view, scenario, cell }: Place): void {
    this.store.update((state) => {
      const { user, lapse, matrix } = state;
      if (user !== null) return actions.setView(view)(state);
      const wanted = scenario ?? DEFAULT_SCENARIO;
      const other = view === "timelapse" && lapse.scenario !== wanted;
      const placed = other ? actions.selectScenario(wanted)(state) : state;
      const [open, next] = [matrix.cell, cell].map((ref) => ref && playbackKey(ref));
      return actions.setView(view)(open === next ? placed : actions.openCell(cell)(placed));
    });
    void this.#need(view);
  }

  toggleTheme(): void {
    this.store.update((s) => actions.setTheme(otherTheme(s.theme))(s));
  }

  selectScenario(name: string): void {
    this.store.update(actions.selectScenario(name));
    void this.#need("timelapse");
  }

  setFrame(frame: number): void {
    this.store.update(actions.setFrame(frame));
  }

  togglePlaying(): void {
    this.store.update(actions.togglePlaying());
  }

  setFocus(partition: string): void {
    this.store.update(actions.setFocus(partition));
  }

  /** What the drawing of the time-lapse reads, and how it asks for the next frame. */
  basinSource(scenario: Scenario): BasinSource {
    const { store } = this.#deps;
    let source = this.#sources.get(scenario);
    if (!source) {
      source = {
        scenario,
        read: () => {
          const state = store.getSnapshot();
          const { frame, playing } = state.lapse;
          const { theme, reducedMotion } = state;
          return { frame, playing, theme, reducedMotion, focus: shownPartition(state) };
        },
        subscribe: store.subscribe,
        next: () => {
          store.update(actions.tick());
        },
        point: (at) => {
          store.update(actions.pointAt(at));
        },
      };
      this.#sources.set(scenario, source);
    }
    return source;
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
  openFile(file: ReportFile): Promise<void> {
    return this.#openReport(file, null);
  }

  /** Shows the report that the address names, from this site only. */
  async openSource(source: ReportSource): Promise<void> {
    const { name, path } = source;
    const refuse = (reason: string) => {
      this.store.update(actions.dropFailed(name, reason));
    };
    if (path === null) {
      refuse("The page opens a report from its own address only.");
      return;
    }
    try {
      const response = await this.#deps.fetch(path);
      if (!response.ok) {
        refuse(`The server answered with status ${response.status}.`);
        return;
      }
      const size = Number(response.headers.get("content-length") ?? 0);
      const { body } = response;
      await this.#openReport({ name, size, text: async () => (body ? readReport(body) : "") }, source);
    } catch (error) {
      refuse(`The report could not be fetched (${errorText(error)}).`);
    }
  }

  async #openReport(file: ReportFile, source: ReportSource | null): Promise<void> {
    let result;
    try {
      result = await parseReportFile(file, this.#deps.validators);
    } catch (error) {
      this.store.update(actions.dropFailed(file.name, `The file could not be read (${errorText(error)}).`));
      return;
    }
    if (!result.ok) {
      this.store.update(actions.dropFailed(file.name, result.reason));
      return;
    }
    const doc = result.doc;
    const { view: open } = this.store.getSnapshot();
    // The first address of the explorer leaves the view to the report. Any other one names it.
    const named = source !== null && open !== "timelapse";
    const view = named ? open : (VIEW_FOR_KIND[doc.kind] ?? open);
    this.store.update(
      actions.showUserReport({ fileName: file.name, source, data: datasetFromDocument(doc) }, view),
    );
    if (doc.kind === "playback") this.store.update(actions.openCell(doc));
  }

  backToEvidence(): void {
    this.store.update(actions.backToEvidence());
    void this.start();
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
    // With neither file there, the page names the one the harness writes.
    this.store.update(actions.setScenario(name, resource.status === "missing" ? written : resource));
  }

  async #loadPlaybackFor(ref: CellRef): Promise<void> {
    const state = this.store.getSnapshot();
    const held = state.evidence.playbacks[playbackKey(ref)];
    if (state.user !== null || (held !== undefined && held.status !== "error")) return;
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
      const { evidenceUrl, validators } = this.#deps;
      // The rules are asked for beside the file, not after it.
      const [response] = await Promise.all([this.#deps.fetch(evidenceUrl + path), validators[kind]()]);
      // A static host answers a missing file with 404, or with the page itself as a fallback.
      const isPage = response.headers.get("content-type")?.includes("text/html") ?? false;
      if (response.status === 404 || isPage) return missing(path);
      if (!response.ok) return failed(`The server answered with status ${response.status}.`, true);
      const result = await parseDocument(await response.text(), validators);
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
