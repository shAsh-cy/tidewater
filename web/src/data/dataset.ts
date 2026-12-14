// What the views read: a set of report documents, each in a load state.
import type {
  Benchmarks,
  Bundle,
  Cost,
  Matrix,
  Mutants,
  Playback,
  Scenario,
  Soak,
  Summary,
  TidewaterDocument,
} from "../generated/report";

export type Resource<T> =
  | { readonly status: "loading" }
  /** `path` is the file the data was read from, under evidence/, when it came from a file. */
  | { readonly status: "ready"; readonly data: T; readonly path?: string }
  /** The file does not exist: evidence not generated yet, or not part of a dropped report. */
  | { readonly status: "missing"; readonly path: string }
  | {
      readonly status: "error";
      readonly path: string;
      readonly reason: string;
      /** True when fetching again could succeed: a network or server failure, not a bad document. */
      readonly transient?: boolean;
    };

export interface TopLevel {
  readonly summary: Resource<Summary>;
  readonly matrix: Resource<Matrix>;
  readonly cost: Resource<Cost>;
  readonly mutants: Resource<Mutants>;
  readonly benchmarks: Resource<Benchmarks>;
  readonly soak: Resource<Soak>;
}

export type TopLevelKind = keyof TopLevel;

export interface Dataset extends TopLevel {
  /** Keyed by scenario name. */
  readonly scenarios: Readonly<Record<string, Resource<Scenario>>>;
  /** Keyed by playbackKey(). */
  readonly playbacks: Readonly<Record<string, Resource<Playback>>>;
}

export const TOP_LEVEL_KINDS: readonly TopLevelKind[] = [
  "summary",
  "matrix",
  "cost",
  "mutants",
  "benchmarks",
  "soak",
];

export const LOADING = { status: "loading" } as const;

export function ready<T>(data: T, path?: string): Resource<T> {
  return path === undefined ? { status: "ready", data } : { status: "ready", data, path };
}

export function missing(path: string): Resource<never> {
  return { status: "missing", path };
}

export function readyData<T>(resource: Resource<T> | undefined): T | null {
  return resource?.status === "ready" ? resource.data : null;
}

export interface CellRef {
  readonly engine: string;
  readonly scenario: string;
  readonly tier: string;
}

export function playbackKey(ref: CellRef): string {
  return `${ref.engine}/${ref.scenario}/${ref.tier}`;
}

export function loadingDataset(): Dataset {
  return {
    summary: LOADING,
    matrix: LOADING,
    cost: LOADING,
    mutants: LOADING,
    benchmarks: LOADING,
    soak: LOADING,
    scenarios: {},
    playbacks: {},
  };
}

function absentDataset(): Dataset {
  const absent = (kind: TopLevelKind) => missing(`${kind} (not in this report)`);
  return {
    summary: absent("summary"),
    matrix: absent("matrix"),
    cost: absent("cost"),
    mutants: absent("mutants"),
    benchmarks: absent("benchmarks"),
    soak: absent("soak"),
    scenarios: {},
    playbacks: {},
  };
}

function fromBundle(bundle: Bundle): Dataset {
  const base = absentDataset();
  const optional = <T>(doc: T | undefined, fallback: Resource<T>): Resource<T> =>
    doc ? ready(doc) : fallback;
  return {
    summary: ready(bundle.summary),
    matrix: optional(bundle.matrix, base.matrix),
    cost: optional(bundle.cost, base.cost),
    mutants: optional(bundle.mutants, base.mutants),
    benchmarks: optional(bundle.benchmarks, base.benchmarks),
    soak: optional(bundle.soak, base.soak),
    scenarios: Object.fromEntries((bundle.scenarios ?? []).map((s) => [s.name, ready(s)])),
    playbacks: Object.fromEntries((bundle.playbacks ?? []).map((p) => [playbackKey(p), ready(p)])),
  };
}

/** Builds the dataset for a document the user dropped. Anything it does not contain is missing. */
export function datasetFromDocument(doc: TidewaterDocument): Dataset {
  const base = absentDataset();
  switch (doc.kind) {
    case "bundle":
      return fromBundle(doc);
    case "scenario":
      return { ...base, scenarios: { [doc.name]: ready(doc) } };
    case "playback":
      return { ...base, playbacks: { [playbackKey(doc)]: ready(doc) } };
    case "summary":
      return { ...base, summary: ready(doc) };
    case "matrix":
      return { ...base, matrix: ready(doc) };
    case "cost":
      return { ...base, cost: ready(doc) };
    case "mutants":
      return { ...base, mutants: ready(doc) };
    case "benchmarks":
      return { ...base, benchmarks: ready(doc) };
    case "soak":
      return { ...base, soak: ready(doc) };
  }
}
