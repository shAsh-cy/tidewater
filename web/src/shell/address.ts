// What an address of the explorer says, and the address of what the explorer shows.
import { playbackKey, type CellRef } from "../data/dataset";
import { VIEW_IDS, type ReportSource, type ViewId } from "../state/store";
import { evidenceFile, explorer } from "./links";

export interface Place {
  readonly view: ViewId;
  /** The scenario of the time-lapse, or null for the one that is shown first. */
  readonly scenario: string | null;
  /** The run that is open in the matrix. */
  readonly cell: CellRef | null;
  /** The parameters that name a report to open in the place of the published evidence. */
  readonly report: string | null;
}

/** What "tidewater live" puts into the address: the report, when it was made, and the commit. */
const REPORT_PARAMETERS = ["report", "at", "commit"] as const;
const THIS_MACHINE = ["127.0.0.1", "localhost", "[::1]"];

/** A whole ISO time with its zone. The browser would read a bare number as a year. */
const ISO_TIME = /^\d{4}-\d\d-\d\dT\d\d:\d\d:\d\d(\.\d+)?(Z|[+-]\d\d:\d\d)$/;

/** A time as the page says it, or null for one that is not whole. */
function utc(said: string): string | null {
  const time = ISO_TIME.test(said) ? Date.parse(said) : Number.NaN;
  return Number.isNaN(time) ? null : `${new Date(time).toISOString().slice(0, 16).replace("T", " ")} UTC`;
}

/** The path of a report on this site, or null. A path that starts with "//" names another host. */
function pathOnSite(named: string, origin: string): string | null {
  const url = URL.parse(named, origin);
  return url?.origin === origin && !url.pathname.startsWith("//") ? url.pathname + url.search : null;
}

/** Whether a path leads to the published evidence, also when its letters are written as codes. */
function isPublished(path: string): boolean {
  try {
    return decodeURIComponent(path).startsWith(evidenceFile(""));
  } catch {
    // Nothing that cannot be read is called a live run.
    return true;
  }
}

/** The report an address names. Its path is null when it leads to another site. */
export function reportAt({
  href,
  hostname,
  origin,
}: Pick<Location, "href" | "hostname" | "origin">): ReportSource | null {
  const { search } = new URL(href);
  const parameters = new URLSearchParams(search);
  const [named, at, commit] = REPORT_PARAMETERS.map((name) => parameters.get(name) ?? "");
  const query = placeAt({ pathname: "", search }).report;
  if (!named || query === null) return null;
  const path = pathOnSite(named, origin);
  return {
    query,
    name: named,
    path,
    // Only a page that this machine serves can speak of a run on this machine.
    live: THIS_MACHINE.includes(hostname) && path !== null && !isPublished(path),
    at: utc(at ?? ""),
    commit: /^[0-9a-f]{7,40}$/.test(commit ?? "") ? (commit ?? null) : null,
  };
}

type Address = Pick<Location, "pathname" | "search" | "hash">;

const viewNamed = (name: string): ViewId =>
  name === "teeth" ? "bugs" : (VIEW_IDS.find((id) => id === name) ?? "timelapse");

/**
 * Where an address leads that has the view after the "#", or null for any other address. All views
 * had one page at that time. The parameters come along.
 */
export function oldAddress({ hash, search }: Omit<Address, "pathname">): string | null {
  if (!hash.startsWith("#/")) return null;
  const [name = "", more = ""] = hash.slice(2).split("?");
  const parameters = [search.slice(1), more].filter(Boolean).join("&");
  return explorer(viewNamed(name)) + (parameters && `?${parameters}`);
}

function cellFrom(run: string | null): CellRef | null {
  const [engine, scenario, tier] = run?.split("/") ?? [];
  return engine && scenario && tier ? { engine, scenario, tier } : null;
}

export function placeAt({ pathname, search }: Omit<Address, "hash">): Place {
  const parameters = new URLSearchParams(search);
  // A host may name the file of a page in its address.
  const page = pathname.replace(/index\.html$/, "");
  const report = new URLSearchParams(
    REPORT_PARAMETERS.flatMap((name) => {
      const value = parameters.get(name);
      return value ? [[name, value]] : [];
    }),
  );
  return {
    view: VIEW_IDS.find((id) => explorer(id) === page) ?? "timelapse",
    scenario: parameters.get("scenario"),
    cell: cellFrom(parameters.get("run")),
    report: report.has("report") ? plain(report) : null,
  };
}

/** The parameters with their slashes left readable. */
const plain = (parameters: URLSearchParams) => parameters.toString().replaceAll("%2F", "/");

/** The address of a place. Only what the view shows is in it. */
export function addressOf({ view, scenario, cell, report }: Place): string {
  const said = new URLSearchParams();
  if (view === "timelapse" && scenario !== null) said.set("scenario", scenario);
  if (view === "matrix" && cell) said.set("run", playbackKey(cell));
  const query = [report, plain(said)].filter(Boolean).join("&");
  return explorer(view) + (query && `?${query}`);
}
