// What the tide timeline draws over the scrubber, read from the frames of a scenario: the files
// the writers added in each frame (the swell line) and the frames in which a compaction committed
// (the low-tide marks). Pure functions; the sentences that describe them are built here too.
import { formatCount, plural } from "../format/format";
import { stepSucceeded } from "../format/narrate";
import type { Frame, Scenario } from "../generated/report";

/** True for a frame whose step is a compaction that committed a snapshot. */
export function isCompaction(frame: Frame): boolean {
  const step = frame.step;
  return step.lane === "maintainer" && step.op === "compact" && stepSucceeded(step);
}

/** Data and delete files a writer added in the step of a frame. Zero for any other step. */
export function writerFiles(frame: Frame): number {
  const step = frame.step;
  if (step.lane !== "writer" || !stepSucceeded(step)) return 0;
  return (step.added_data_files ?? 0) + (step.added_delete_files ?? 0);
}

export interface Tide {
  /** Files the writers added, per frame. */
  readonly swell: readonly number[];
  /** The largest value of the swell, and the first frame that has it, counted from 0. */
  readonly peak: number;
  readonly peakFrame: number;
  /** Frames in which a compaction committed, counted from 0. */
  readonly lowTides: readonly number[];
}

export function tide(scenario: Scenario): Tide {
  const swell = scenario.frames.map(writerFiles);
  const peak = Math.max(0, ...swell);
  const lowTides = scenario.frames.flatMap((frame, i) => (isCompaction(frame) ? [i] : []));
  return { swell, peak, peakFrame: Math.max(0, swell.indexOf(peak)), lowTides };
}

function frameList(frames: readonly number[]): string {
  const numbers = frames.map((i) => formatCount(i + 1));
  if (numbers.length <= 1) return `frame ${numbers.join("")}`;
  return `frames ${numbers.slice(0, -1).join(", ")} and ${numbers.at(-1) ?? ""}`;
}

/** The swell line in words, for readers who cannot see it. */
export function swellText(marks: Tide): string {
  if (marks.peak === 0) return "Files written per frame: the writers added no file in any frame.";
  return `Files written per frame: the writers added the most, ${plural(marks.peak, "file")}, in frame ${formatCount(marks.peakFrame + 1)}.`;
}

/** The low-tide marks in words. */
export function lowTideText(marks: Tide): string {
  if (marks.lowTides.length === 0) return "No compaction committed in this scenario.";
  return `A compaction committed in ${frameList(marks.lowTides)}.`;
}
