// What a moment of the time-lapse shows, in words. Every count comes from the files in the picture
// or from the record of the step.
import { formatBytes, plural } from "../format/format";
import type { FileBox, Frame, Scenario } from "../generated/report";
import { operationName } from "../bugs/control";
import { mergesAt } from "./plan";
import { isSmall } from "./size";

export const filesOf = (frame: Frame): readonly FileBox[] => frame.partitions.flatMap((p) => p.files);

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

/** How many files of a partition a frame has, with their size. */
export function partitionNote(frame: Frame | undefined, name: string): string {
  const files = frame?.partitions.find((p) => p.partition === name)?.files ?? [];
  if (files.length === 0) return "no files yet";
  return `${plural(files.length, "file")}, ${formatBytes(files.reduce((sum, file) => sum + file[1], 0))}`;
}

interface Change {
  readonly frame: Frame;
  readonly added: readonly FileBox[];
  readonly gone: readonly FileBox[];
  readonly target: number;
  readonly merges: boolean;
}

/** One rule per kind of change. The first one that has something to say tells it. */
const RULES: readonly ((change: Change) => string | false)[] = [
  ({ added, gone, target, merges }) =>
    merges &&
    gone.length > 0 &&
    `Compaction replaced ${describeFiles(gone, target)} with ${describeFiles(added, target)}.`,
  ({ frame: { step }, added, target }) => {
    if (added.length === 0) return false;
    const deletes = step.added_delete_files ?? 0;
    const more = deletes > 0 ? `, and ${plural(deletes, "delete file")} for older rows` : "";
    return `${who(step.lane)} added ${describeFiles(added, target)}${more}.`;
  },
  ({ frame: { step }, gone, target }) =>
    gone.length > 0 && `${who(step.lane)} removed ${describeFiles(gone, target)}.`,
  ({ frame: { step } }) =>
    Boolean(step.added_delete_files) &&
    `${who(step.lane)} deleted rows by adding ${plural(step.added_delete_files ?? 0, "delete file")} that readers have to apply.`,
  ({ frame: { step } }) =>
    Boolean(step.removed_delete_files) &&
    `${operationName(step.op)} removed ${plural(step.removed_delete_files ?? 0, "delete file")} from the table.`,
  ({ frame: { step } }) =>
    Boolean(step.deleted_objects) &&
    `${operationName(step.op)} deleted ${plural(step.deleted_objects ?? 0, "file")} that the table no longer uses.`,
  ({ frame: { step } }) =>
    step.lane === "maintainer" &&
    !["committed", "ok"].includes(step.outcome) &&
    `${operationName(step.op)} ran and did not change the table.`,
];

const who = (lane: Frame["step"]["lane"]) => (lane === "writer" ? "A writer" : "Maintenance");

function changeOf(scenario: Scenario, index: number): string {
  const [frame, last] = [scenario.frames[index], scenario.frames[index - 1]];
  if (!frame) return "";
  const now = filesOf(frame);
  const before = last ? filesOf(last) : [];
  const ids = (files: readonly FileBox[]) => new Set(files.map((file) => file[0]));
  const [had, has] = [ids(before), ids(now)];
  const change: Change = {
    frame,
    added: now.filter((file) => !had.has(file[0])),
    gone: before.filter((file) => !has.has(file[0])),
    target: scenario.target_file_size_bytes,
    merges: mergesAt(scenario, index),
  };
  for (const rule of RULES) {
    const told = rule(change);
    if (told !== false) return told;
  }
  return "The files of the table did not change.";
}

/** What happened at a frame, and what a reader of the whole table has to open after it. */
export function tellFrame(scenario: Scenario, index: number): string {
  const frame = scenario.frames[index];
  const files = frame ? filesOf(frame) : [];
  const deletes = files.some((file) => file[4] > 0) ? " and the delete files that apply to them" : "";
  return `${changeOf(scenario, index)} A query over the whole table now opens ${plural(files.length, "file")}${deletes}.`;
}

/** The file under the pointer, in one sentence. */
export function tellFile([, bytes, rows, hidden, deletes]: FileBox, target: number): string {
  const size = `${formatBytes(bytes)}, ${plural(rows, "row")}. `;
  const kind = isSmall([0, bytes, rows, hidden, deletes], target) ? "Too small. " : "Well-sized. ";
  if (deletes === 0) return size + kind;
  return `${size}${kind}${plural(deletes, "delete file")} ${deletes === 1 ? "applies" : "apply"} to it, ${plural(hidden, "row")} hidden.`;
}
