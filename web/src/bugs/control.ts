// What the control searches show, derived from their rows. The section never states a conclusion
// that a row beside it contradicts: an operation with no work, with no finished run, or absent
// from the document is named, and the sentence about the others covers only those.
import { formatCount, plural } from "../format/format";
import type { Mutants } from "../generated/report";

export type Control = NonNullable<Mutants["control"]>;

/** Names for the maintenance operations of the control table, in the order they are listed. */
export const CONTROL_OPS: Readonly<Record<string, string>> = {
  compact: "Compaction",
  dangling: "Dangling-delete removal",
  expire: "Snapshot expiry",
  orphans: "Orphan cleanup",
};

/** worked: some run had work. idle: runs finished and none had work. not_run: no finished run. */
export type WorkState = "worked" | "idle" | "not_run";

export interface ControlRow {
  readonly op: string;
  readonly name: string;
  readonly runs: number;
  readonly withWork: number;
  readonly state: WorkState;
}

export function operationName(op: string): string {
  return CONTROL_OPS[op] ?? op;
}

/**
 * One row per maintenance operation: those the document lists, then the known operations it does
 * not list, which are shown as not run so that an absent row cannot pass unnoticed.
 */
export function controlRows(control: Control): ControlRow[] {
  const listed = control.work.map((work): ControlRow => ({
    op: work.op,
    name: operationName(work.op),
    runs: work.runs,
    withWork: work.with_work,
    state: work.runs === 0 ? "not_run" : work.with_work === 0 ? "idle" : "worked",
  }));
  const absent = Object.keys(CONTROL_OPS)
    .filter((op) => !control.work.some((work) => work.op === op))
    .map((op): ControlRow => ({ op, name: operationName(op), runs: 0, withWork: 0, state: "not_run" }));
  return [...listed, ...absent];
}

function joinNames(names: readonly string[]): string {
  if (names.length <= 1) return names.join("");
  return `${names.slice(0, -1).join(", ")} and ${names.at(-1) ?? ""}`;
}

/** The first letter in lower case, for a name that is not at the start of its sentence. */
function inSentence(name: string): string {
  return name.charAt(0).toLowerCase() + name.slice(1);
}

/**
 * The sentences under the heading. The first gives the counts. The rest say what the rows show:
 * which operations had work, and by name which had none or did not run, since for those a result
 * without violations says nothing.
 */
export function controlReading(control: Control): string[] {
  const rows = controlRows(control);
  const sentences = [
    `The same searches with no bug injected: ${plural(control.searches, "search", "searches")}, ${plural(control.violations, "violation")}.`,
  ];
  if (control.violations > 0) {
    sentences.push(
      "A violation with no bug injected is a defect in the engine or in the harness, so the detections above cannot be read as caused by the injected bugs alone.",
    );
  }
  const worked = rows.filter((row) => row.state === "worked");
  const clean = control.violations === 0;
  if (worked.length === rows.length) {
    sentences.push(
      clean
        ? "Every maintenance operation had work to do in some of its runs, so the clean result is not an idle one."
        : "Every maintenance operation had work to do in some of its runs.",
    );
    return sentences;
  }
  if (worked.length > 0) {
    const names = joinNames(worked.map((row, i) => (i === 0 ? row.name : inSentence(row.name))));
    sentences.push(`${names} had work to do in some of ${worked.length === 1 ? "its" : "their"} runs.`);
  }
  for (const row of rows) {
    if (row.state === "idle") {
      sentences.push(
        `${row.name} had no work in any of its ${plural(row.runs, "run")}, so the result of these searches says nothing about it.`,
      );
    }
    if (row.state === "not_run") {
      sentences.push(
        `${row.name} did not finish a run in these searches, so their result says nothing about it.`,
      );
    }
  }
  return sentences;
}

/** The text of the "runs that had work" cell, which also carries the mark of a row without work. */
export function workText(row: ControlRow): string {
  if (row.state === "not_run") return "not run";
  const counts = `${formatCount(row.withWork)} of ${plural(row.runs, "run")}`;
  return row.state === "idle" ? `${counts}, no work` : counts;
}
