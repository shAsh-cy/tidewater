// What an address of the explorer says, and the address of what the explorer shows.
import { playbackKey, type CellRef } from "../data/dataset";
import { VIEW_IDS, type ReportSource, type ViewId } from "../state/store";
import { explorer } from "./links";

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
  const url = URL.parse(named, origin);
  const time = Date.parse(at ?? "");
  return {
    query,
    name: named,
    path: url?.origin === origin ? url.pathname + url.search : null,
    // Only a page that this machine serves can speak of a run on this machine.
    live: THIS_MACHINE.includes(hostname),
    at: Number.isNaN(time) ? null : `${new Date(time).toISOString().slice(0, 16).replace("T", " ")} UTC`,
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
  const report = new URLSearchParams(
    REPORT_PARAMETERS.flatMap((name) => {
      const value = parameters.get(name);
      return value ? [[name, value]] : [];
    }),
  );
  return {
    view: VIEW_IDS.find((id) => explorer(id) === pathname) ?? "timelapse",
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
