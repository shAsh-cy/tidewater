// What an address of the explorer says, and the address of what the explorer shows.
import { playbackKey, type CellRef } from "../data/dataset";
import { VIEW_IDS, type ViewId } from "../state/store";
import { explorer } from "./links";

export interface Place {
  readonly view: ViewId;
  /** The scenario of the time-lapse, or null for the one that is shown first. */
  readonly scenario: string | null;
  /** The run that is open in the matrix. */
  readonly cell: CellRef | null;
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
  return {
    view: VIEW_IDS.find((id) => explorer(id) === pathname) ?? "timelapse",
    scenario: parameters.get("scenario"),
    cell: cellFrom(parameters.get("run")),
  };
}

/** The address of a place. Only what the view shows is in it. */
export function addressOf({ view, scenario, cell }: Place): string {
  const said = new URLSearchParams();
  if (view === "timelapse" && scenario !== null) said.set("scenario", scenario);
  if (view === "matrix" && cell) said.set("run", playbackKey(cell));
  const query = said.toString().replaceAll("%2F", "/");
  return explorer(view) + (query && `?${query}`);
}
