// The one module that turns report fields into sentences. Reports never carry prose for steps.
import type { AffectedRow, Frame, Step } from "../generated/report";
import { formatDuration, plural } from "./format";
import { plainText } from "./prose";

const OUTCOME_LABELS: Readonly<Record<string, string>> = {
  conflict: "commit conflict",
  validation: "validation conflict",
  refused: "refused",
  "safety-abort": "safety abort",
  unsupported: "unsupported",
  failed: "failed",
  crashed: "crashed",
  "nothing-to-do": "nothing to do",
};

/**
 * What an operation did, for the operations whose name alone does not say it. Used when the step
 * succeeded and changed no file counts; the step's own reason follows the phrase.
 */
const OP_PHRASES: Readonly<Partial<Record<Step["op"], string>>> = {
  "move-ref": "moved a tag or branch to another snapshot",
  "drop-ref": "dropped a tag or branch",
  rollback: "rolled main back to an earlier snapshot",
  plant: "put a file that no metadata references into the table's data directory",
  neighbour: "created another table at an overlapping location",
  hostile: "left an unreferenced snapshot that names a file by a misleading path",
};

/**
 * The number shown for a step: its place in the list, counted from 1. Documents number their
 * steps from 0 or from 1 in the `index` field, so the page never shows that field. An index that
 * names no step (a reference to a step the document does not hold) is undefined.
 */
export function stepNumber(steps: readonly Step[], index: number | null | undefined): number | undefined {
  const position = steps.findIndex((step) => step.index === index);
  return position < 0 ? undefined : position + 1;
}

/** Longest reason that is read as a sentence. */
const PLAIN_ROOM = 160;

/** Marks of tool output: stream names, line breaks, error class names, URIs and file paths. */
const TOOL_OUTPUT =
  /stdout:|stderr:|\\n|\n|[A-Za-z]+(?:Error|Exception)\b|[a-z][a-z0-9]*:\/\/|\/[\w.-]+\/[\w.-]+\//;

function isSentence(text: string): boolean {
  return text.length <= PLAIN_ROOM && !TOOL_OUTPUT.test(text);
}

/**
 * The reason of a step as recorded, when it is tool output and not a sentence: the page shows it
 * behind a disclosure, with the escaped line breaks of the report turned into lines. Null when the
 * reason is a sentence, which the narration already carries.
 */
export function rawOutput(step: Step): string | null {
  if (!step.reason || isSentence(step.reason)) return null;
  return step.reason.replace(/\\n/g, "\n");
}

/** Error class names that say nothing about what went wrong. */
const GENERIC_ERRORS = new Set(["value", "runtime", "type", "key", "os", "assertion", "internal server"]);

/** The error class a tool reported, in words: "SlotTakenException" reads "slot taken". */
function errorWords(reason: string): string | null {
  const lines = reason.split(/\\n|\n/).filter((line) => line.trim() !== "");
  const names = [...(lines.at(-1) ?? "").matchAll(/([A-Z][A-Za-z]*?)(?:Error|Exception)\b/g)]
    .map((match) => (match[1] ?? "").replace(/([a-z])([A-Z])/g, "$1 $2").toLowerCase())
    .filter((words) => words !== "" && !GENERIC_ERRORS.has(words));
  return names[0] ?? null;
}

/**
 * What the narration says about a reason. A sentence is kept. Of tool output only its leading
 * clause is kept when that is a sentence, and the error class in words for a step that did not
 * succeed.
 */
function reasonNote(step: Step): string {
  if (!step.reason) return "";
  return isSentence(step.reason) ? sentenceNote(step, step.reason) : outputNote(step, step.reason);
}

/** A reason that is a sentence, unless it only repeats the file counts the step already states. */
function sentenceNote(step: Step, reason: string): string {
  const text = plainText(reason);
  const restates = stepSucceeded(step) && fileChanges(step).length > 0 && RESTATES.test(text);
  return restates ? "" : `: ${text}`;
}

/** Of tool output: the leading clause when it is a sentence, and the error class of a failed step. */
function outputNote(step: Step, reason: string): string {
  const first = reason.split("; ")[0] ?? "";
  const lead = isSentence(first) && !/^exit \d+$/.test(first) ? `: ${plainText(first)}` : "";
  const error = stepSucceeded(step) ? null : errorWords(reason);
  const named = error !== null && error !== outcomeLabel(step.outcome) ? ` (${error})` : "";
  return `${lead}${named}`;
}

const DONE_OUTCOMES = new Set(["committed", "ok"]);

/** True when the step did what it set out to do. */
export function stepSucceeded(step: Step): boolean {
  return DONE_OUTCOMES.has(step.outcome);
}

export function outcomeLabel(outcome: string): string {
  return OUTCOME_LABELS[outcome] ?? outcome;
}

function joinClauses(clauses: string[]): string {
  if (clauses.length <= 1) return clauses.join("");
  return `${clauses.slice(0, -1).join(", ")} and ${clauses.at(-1) ?? ""}`;
}

function fileChanges(step: Step): string[] {
  const clauses: string[] = [];
  const added: string[] = [];
  if (step.added_data_files) added.push(plural(step.added_data_files, "data file"));
  if (step.added_delete_files) added.push(plural(step.added_delete_files, "delete file"));
  if (added.length > 0) clauses.push(`added ${joinClauses(added)}`);
  const removed: string[] = [];
  if (step.removed_data_files) removed.push(plural(step.removed_data_files, "data file"));
  if (step.removed_delete_files) removed.push(plural(step.removed_delete_files, "delete file"));
  if (removed.length > 0) clauses.push(`removed ${joinClauses(removed)}`);
  if (step.deleted_objects) clauses.push(`deleted ${plural(step.deleted_objects, "object")} from storage`);
  return clauses;
}

/** Maintenance operations by the name a sentence uses for them. */
const OP_NAMES: Readonly<Partial<Record<Step["op"], string>>> = {
  compact: "compaction",
  expire: "snapshot expiry",
  orphans: "orphan cleanup",
  dangling: "dangling-delete removal",
};

function runName(op: Step["op"]): string {
  const name = OP_NAMES[op] ?? op;
  return `${/^[aeiou]/.test(name) ? "an" : "a"} ${name} run`;
}

/**
 * Steps that succeed without changing a file count: the harness records them with a word or a
 * short code as the reason ("started", "armed: key: ..."). Each becomes what was done, in words.
 * Null for any other step.
 */
function quietStep(step: Step): string | null {
  if (step.outcome !== "ok") return null;
  const reason = step.reason ?? "";
  for (const rule of QUIET_RULES) {
    const text = rule(step, reason);
    if (text !== null) return text;
  }
  return null;
}

function phaseNote(step: Step): string {
  return step.phase ? ` (${step.phase} phase)` : "";
}

/** One rule per kind of quiet step: what was done in words, or null when the rule does not apply. */
type QuietRule = (step: Step, reason: string) => string | null;

const QUIET_RULES: readonly QuietRule[] = [
  (step, reason) => (reason === "started" ? `started ${runName(step.op)}` : null),
  (step, reason) =>
    reason === "parked at its first write"
      ? `${OP_NAMES[step.op] ?? step.op} paused at its first write${phaseNote(step)}`
      : null,
  (_step, reason) => {
    const skipped = /^skipped: (.+)$/.exec(reason);
    return skipped ? `skipped this step: ${skipped[1] ?? ""}` : null;
  },
  (step, reason) => (step.op === "read" && reason === "" ? "read the table" : null),
  (step, reason) =>
    (step.op === "tag" || step.op === "branch") && /^[\w.-]+$/.test(reason)
      ? `created the ${step.op} ${reason}`
      : null,
];

/** A reason that only repeats what the file counts of the step already say. */
const RESTATES = /^(?:deleted|removed|dropped) \d|^(\d+) of \1 groups? committed$/;

function action(step: Step): string {
  if (step.op === "advance-clock") return clockAction(step);
  const subject = `${step.op}${phaseNote(step)}`;
  return stepSucceeded(step) ? doneAction(step, subject) : `${subject}, ${outcomeLabel(step.outcome)}`;
}

function clockAction(step: Step): string {
  return step.amount_ms === undefined
    ? "advanced the clock"
    : `advanced the clock by ${formatDuration(step.amount_ms)}`;
}

/** What a step that succeeded did: its file changes, or the phrase of its operation. */
function doneAction(step: Step, subject: string): string {
  const changes = fileChanges(step);
  // An append that only adds data files reads as one verb: "appended 2 data files".
  if (step.op === "append" && !step.phase && changes.length === 1 && !step.added_delete_files) {
    return `appended ${plural(step.added_data_files ?? 0, "data file")}`;
  }
  if (changes.length > 0) return `${subject} ${joinClauses(changes)}`;
  return OP_PHRASES[step.op] ?? `${subject} ${step.outcome === "ok" ? "finished" : step.outcome}`;
}

/** The snapshot a step produced, for example "snapshot 41", or an empty string when it produced none. */
export function snapshotNote(step: Step): string {
  return typeof step.snapshot_seq === "number" ? `snapshot ${step.snapshot_seq}` : "";
}

/**
 * One sentence for a step, for example "duckdb merge added 2 data files in ts_day=2026-12-01".
 * It names who did what and how it ended; tool output is left to rawOutput.
 * The caller shows the position (frame or step number) next to it, so the sentence carries no index.
 */
export function narrate(step: Step, span = ""): string {
  const where = step.partition ? ` in ${step.partition}` : "";
  const violation = step.violation ? ". An invariant was violated at this step" : "";
  const fault = armedFault(step);
  if (fault !== null) return `${fault}${violation}`;
  const quiet = quietStep(step);
  if (quiet !== null) return `${actor(step)} ${quiet}${where}${violation}`;
  const reason = reasonNote(step);
  return `${actor(step)} ${action(step)}${span}${where}${reason}${violation}`;
}

/**
 * Who did the step. The harness names its own writers by a short id ("w0"), which says nothing on
 * its own, so the sentence reads "writer w0". Any other name is the name of an engine or tool.
 */
function actor(step: Step): string {
  return /^w\d+$/.test(step.by) ? `writer ${step.by}` : step.by;
}

const HARNESS = "harness";

function armedText(step: Step): RegExpExecArray | null {
  return step.outcome === "ok" ? /^armed: [\w-]+: (.+)$/.exec(step.reason ?? "") : null;
}

/** True for a step in which the harness arms a fault. The lanes draw it with its own marker. */
export function isArmedFault(step: Step): boolean {
  return armedText(step) !== null;
}

/** How often and how far the harness moved the clock in a playback, for the one-row summary. */
export function clockTicks(steps: readonly Step[]): { readonly count: number; readonly totalMs: number } {
  const ticks = steps.filter((step) => step.op === "advance-clock");
  return { count: ticks.length, totalMs: ticks.reduce((sum, step) => sum + (step.amount_ms ?? 0), 0) };
}

/**
 * A step that arms a fault is recorded with the engine the fault is aimed at in `by`, but the
 * harness is the one that arms it, so the sentence names the harness as the actor and the engine
 * as the target. Null for any other step.
 */
function armedFault(step: Step): string | null {
  const armed = armedText(step);
  if (!armed) return null;
  const target = step.by === HARNESS ? "" : ` for ${step.by}`;
  return `The harness armed a fault${target}: ${armed[1] ?? ""}`;
}

/** What a time-lapse frame changed in the picture, counted from the files drawn before and after it. */
export interface FrameChange {
  /** Data files drawn in this frame that the frame before it did not draw. */
  readonly added: number;
  /** Data files the frame before it drew that this frame does not. */
  readonly removed: number;
  /** Sequence numbers of the snapshots committed since the frame before, oldest first. */
  readonly snapshots: readonly number[];
}

function drawnIds(frame: Frame | undefined): Set<number> {
  return new Set((frame?.partitions ?? []).flatMap((p) => p.files.map((file) => file[0])));
}

/**
 * A frame is the table after a step that changed it, and one frame can span several commits (a
 * compaction commits once per group, and the document keeps one frame for the run). The counts
 * are therefore taken from the picture: the files of this frame against those of the frame before.
 */
export function frameChange(frames: readonly Frame[], index: number): FrameChange {
  const now = drawnIds(frames[index]);
  const before = drawnIds(frames[index - 1]);
  const seq = frames[index]?.step.snapshot_seq;
  const last = frames
    .slice(0, Math.max(0, index))
    .map((frame) => frame.step.snapshot_seq)
    .findLast((value) => typeof value === "number");
  const snapshots: number[] = [];
  if (typeof seq === "number") {
    const first = typeof last === "number" && last < seq && index > 0 ? last + 1 : seq;
    for (let s = first; s <= seq; s += 1) snapshots.push(s);
  }
  return {
    added: [...now].filter((id) => !before.has(id)).length,
    removed: [...before].filter((id) => !now.has(id)).length,
    snapshots,
  };
}

/**
 * One sentence for a frame. When the frame spans one commit and the step's counts are the change
 * in the picture, it is the step's own sentence. Otherwise the data file counts are those of the
 * picture and the sentence says how many commits the frame spans.
 */
export function narrateFrame(frames: readonly Frame[], index: number): string {
  const frame = frames[index];
  if (!frame) return "";
  const step = frame.step;
  const change = frameChange(frames, index);
  const same =
    (step.added_data_files ?? 0) === change.added && (step.removed_data_files ?? 0) === change.removed;
  // The first frame has no picture before it, so its step is the only account of it.
  if (index === 0 || !stepSucceeded(step) || (same && change.snapshots.length <= 1)) return narrate(step);
  const span = change.snapshots.length > 1 ? ` across ${String(change.snapshots.length)} commits` : "";
  return narrate({ ...step, added_data_files: change.added, removed_data_files: change.removed }, span);
}

/**
 * The snapshots a frame produced: "snapshot 4", "snapshots 17 and 18", "snapshots 17 to 20", or
 * "no new snapshot" for a step that commits nothing, such as orphan cleanup.
 */
export function frameSnapshots(frames: readonly Frame[], index: number): string {
  const { snapshots } = frameChange(frames, index);
  const first = snapshots[0];
  const last = snapshots.at(-1);
  if (first === undefined || last === undefined) return "no new snapshot";
  if (snapshots.length === 1) return `snapshot ${String(first)}`;
  return `snapshots ${String(first)} ${snapshots.length === 2 ? "and" : "to"} ${String(last)}`;
}

/** A run of consecutive steps that read the same, shown as one row. */
export interface StepGroup {
  /** Place of the first step of the run in the list, counted from 0. */
  readonly first: number;
  /** Place of the last step of the run. */
  readonly last: number;
  readonly step: Step;
  readonly text: string;
}

/**
 * Consecutive steps in the same lane with the same sentence become one group, so three identical
 * rows read as one row with a count. A step with a violation is never merged, and neither is a
 * step that committed a snapshot: two commits that read alike are still two events.
 */
export function groupSteps(steps: readonly Step[]): StepGroup[] {
  const groups: StepGroup[] = [];
  steps.forEach((step, place) => {
    const text = narrate(step);
    const open = groups.at(-1);
    const quiet = (s: Step) => !s.violation && typeof s.snapshot_seq !== "number";
    if (open && quiet(step) && quiet(open.step) && open.step.lane === step.lane && open.text === text) {
      groups[groups.length - 1] = { ...open, last: place };
    } else {
      groups.push({ first: place, last: place, step, text });
    }
  });
  return groups;
}

const ROW_DETAILS: Readonly<Record<AffectedRow["detail"], string>> = {
  resurrected: "reappears after its delete",
  missing: "is missing",
  unexpected: "appears unexpectedly",
  changed: "has changed",
};

/** What a reader saw for an affected row, for example "reappears after its delete". */
export function rowDetail(row: AffectedRow): string {
  return ROW_DETAILS[row.detail];
}
