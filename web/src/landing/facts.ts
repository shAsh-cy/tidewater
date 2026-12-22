// The numbers and sentences of the landing page, each computed from the evidence. A fact the
// evidence does not hold is left out, never filled in.
import { isSmall, mergesAt } from "../basin/plan";
import { fullReads, requestDollars } from "../cost/model";
import { formatBytes, formatCount, plural } from "../format/format";
import type {
  Cell,
  Cost,
  CostOperation,
  FileBox,
  Frame,
  PriceTable,
  Requests,
  Scenario,
} from "../generated/report";
import { STATUS_INFO, STATUS_ORDER, statusCounts } from "../matrix/status";
import { operationName } from "../teeth/control";
import type { Outcome } from "../teeth/outcome";
import type { FileGroup } from "../water/files";
import type { LandingMatrix, PlantedBug } from "./evidence";

const sum = (values: readonly number[]) => values.reduce((a, b) => a + b, 0);
const filesOf = (frame: Frame) => frame.partitions.flatMap((p) => p.files);
const joined = (parts: readonly string[]) =>
  parts.length < 2 ? parts.join("") : `${parts.slice(0, -1).join(", ")} and ${parts.at(-1) ?? ""}`;

/** "1 December" for the partition of a day, and the name itself for any other. */
export function partitionLabel(name: string): string {
  const day = /=(\d{4}-\d{2}-\d{2})$/.exec(name)?.[1];
  if (day === undefined) return name;
  const date = new Date(`${day}T00:00:00Z`);
  return date.toLocaleDateString("en-GB", { day: "numeric", month: "long", timeZone: "UTC" });
}

/** "30 small files", "2 well-sized files", or "5 files" when both kinds are there. */
export function describeFiles(files: readonly FileBox[], target: number): string {
  const small = files.filter((file) => isSmall(file, target)).length;
  const kind = small === files.length ? "small " : small === 0 ? "well-sized " : "";
  return plural(files.length, `${kind}file`);
}

export interface HeroFacts {
  readonly groups: readonly FileGroup[];
  readonly before: string;
  readonly after: string;
  /** What the compaction did to the number of files. */
  readonly became: string;
  /** What it did not change. Empty when the two frames hold different rows. */
  readonly rows: string;
}

/** The first compaction of the scenario: the files it found and the files it left. */
export function heroFacts(scenario: Scenario | null): HeroFacts | null {
  if (!scenario) return null;
  const at = scenario.frames.findIndex((_, i) => mergesAt(scenario, i));
  const [found, left] = [scenario.frames[at - 1], scenario.frames[at]];
  if (!found || !left) return null;
  const bytes = (frame: Frame, name: string) =>
    frame.partitions.find((p) => p.partition === name)?.files.map((file) => file[1]) ?? [];
  const [before, after] = [filesOf(found), filesOf(left)];
  const rows = (files: readonly FileBox[]) => sum(files.map((file) => file[2]));
  const small = describeFiles(before, scenario.target_file_size_bytes);
  return {
    groups: found.partitions.map(({ partition }) => ({
      small: bytes(found, partition),
      merged: bytes(left, partition),
    })),
    before: small,
    after: describeFiles(after, scenario.target_file_size_bytes),
    became: `${small} became ${formatCount(after.length)}.`,
    rows: rows(before) === rows(after) ? `The same ${formatCount(rows(after))} rows.` : "",
  };
}

/** How many files of a partition a frame has, with their size. */
export function partitionNote(frame: Frame | undefined, name: string): string {
  const files = frame?.partitions.find((p) => p.partition === name)?.files ?? [];
  if (files.length === 0) return "no files yet";
  return `${plural(files.length, "file")}, ${formatBytes(sum(files.map((file) => file[1])))}`;
}

function changeOf(scenario: Scenario, index: number): string {
  const [frame, last] = [scenario.frames[index], scenario.frames[index - 1]];
  if (!frame) return "";
  const target = scenario.target_file_size_bytes;
  const now = filesOf(frame);
  const before = last ? filesOf(last) : [];
  const ids = (files: readonly FileBox[]) => new Set(files.map((file) => file[0]));
  const [had, has] = [ids(before), ids(now)];
  const added = now.filter((file) => !had.has(file[0]));
  const gone = before.filter((file) => !has.has(file[0]));
  if (mergesAt(scenario, index) && gone.length > 0)
    return `Compaction replaced ${describeFiles(gone, target)} with ${describeFiles(added, target)}.`;
  if (added.length > 0) return `A writer added ${describeFiles(added, target)}.`;
  const cleaned = frame.step.deleted_objects ?? 0;
  if (cleaned > 0)
    return `${operationName(frame.step.op)} deleted ${plural(cleaned, "file")} that the table no longer uses.`;
  return "The files of the table did not change.";
}

/** What happened at a frame, and what a reader of the whole table has to open after it. */
export function tellFrame(scenario: Scenario, index: number): string {
  const count = scenario.frames[index] ? filesOf(scenario.frames[index]).length : 0;
  return `${changeOf(scenario, index)} A query over the whole table now opens ${plural(count, "file")}.`;
}

/** "24 pass, 1 finding and 3 not exercised", in the order of the matrix legend. */
export function matrixCounts({ cells }: LandingMatrix): string {
  const counts = statusCounts(cells);
  const rest = STATUS_ORDER.filter((status) => status !== "pass");
  return joined(
    (["pass", ...rest] as const).flatMap((status) => {
      const count = counts.get(status);
      return count ? [`${formatCount(count)} ${STATUS_INFO[status].label.toLowerCase()}`] : [];
    }),
  );
}

/** A run with one of these results ended without the case its scenario is about. */
const WITHOUT_CASE: readonly Cell["status"][] = ["not_exercised", "not_run", "unsupported"];

/** "every engine", or how many of them ran into the case of a scenario. */
export function enginesWithCase({ cells }: LandingMatrix, scenario: string): string {
  const runs = cells.filter((cell) => cell.scenario === scenario);
  const met = runs.filter((cell) => !WITHOUT_CASE.includes(cell.status));
  if (runs.length > 0 && met.length === runs.length) return "every engine";
  return `${formatCount(met.length)} of ${plural(runs.length, "engine")}`;
}

/** The part of an engine's note that says what its column does and does not judge. */
export function engineNotes({ engines }: LandingMatrix): readonly string[] {
  return engines.flatMap(({ name, note }) => {
    const [claim] = (note ?? "").split("; observation");
    return claim
      ? [`${name}: ${claim.replace(/ \(docs\/adr\/\d+\)/, "").replace("this row", "this column")}.`]
      : [];
  });
}

/** The bugs that ran. One that does not apply to the engine was never planted. */
export function planted(bugs: readonly PlantedBug[]): readonly PlantedBug[] {
  return bugs.filter((bug) => bug.outcome !== "not_applicable");
}

const BUG_WORDS: readonly (readonly [Outcome, string])[] = [
  ["detected", "caught"],
  ["by_decision", "not caught, each with a written reason"],
  ["missed", "missed"],
];

export function bugCounts(bugs: readonly PlantedBug[]): string {
  const counts = BUG_WORDS.map(([outcome, words]) => {
    return [bugs.filter((bug) => bug.outcome === outcome).length, words] as const;
  });
  return joined(counts.flatMap(([count, words]) => (count > 0 ? [`${formatCount(count)} ${words}`] : [])));
}

export interface CostRow {
  readonly name: string;
  readonly requests: Requests;
  readonly dollars: number;
}

export interface CostFacts {
  readonly prices: PriceTable;
  readonly rows: readonly CostRow[];
  readonly total: CostRow;
  /** Whole runs a dollar pays for. */
  readonly runsPerDollar: number;
  /** Bytes the compaction read, which says how large the table was. */
  readonly bytes: number;
  /** After how many full reads the compaction has paid for itself, in words. */
  readonly payback: string | null;
}

function total(operations: readonly CostOperation[]): Requests {
  const add = (key: keyof Requests) => sum(operations.map((op) => op.measured[key]));
  return {
    class_a: add("class_a"),
    class_b: add("class_b"),
    free_ops: add("free_ops"),
    bytes_read: add("bytes_read"),
    bytes_written: add("bytes_written"),
  };
}

/** One maintenance run: every operation measured on the same table, at the first price list that was checked. */
export function costFacts(cost: Pick<Cost, "operations" | "price_tables"> | null): CostFacts | null {
  const prices = cost?.price_tables.find((table) => !table.verify_before_use);
  const run = cost?.operations.filter((op) => op.tier === "model") ?? [];
  const compaction = run.find((op) => op.op === "compact");
  if (!prices || !compaction) return null;
  const row = (name: string, requests: Requests): CostRow => {
    return { name, requests, dollars: requestDollars(requests, prices) };
  };
  const all = row("The whole run", total(run));
  return {
    prices,
    rows: run.map((op) => row(operationName(op.op), op.measured)),
    total: all,
    runsPerDollar: all.dollars > 0 ? Math.floor(1 / all.dollars) : 0,
    bytes: compaction.measured.bytes_read,
    payback: typeof compaction.payback_reads === "number" ? fullReads(compaction.payback_reads) : null,
  };
}
