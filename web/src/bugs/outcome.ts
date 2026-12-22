// How the result of an injected bug reads, for the landing page and the explorer.
import type { IconName } from "../design/icons";
import { formatCount, joined } from "../format/format";
import type { Mutant } from "../generated/report";

export type Outcome = "missed" | "by_decision" | "not_applicable" | "detected";

/**
 * How a row reads. The report states how many detecting searches each bug requires: a bug with a
 * requirement of zero is left undetected by a recorded decision, and a bug below its requirement
 * is a miss. A document without the requirement counts an undetected bug as decided when it
 * carries a decision.
 */
export function outcome(mutant: Mutant): Outcome {
  if (mutant.status === "not_applicable") return "not_applicable";
  if (mutant.detected > 0 && mutant.detected >= (mutant.required ?? 1)) return "detected";
  const decided = mutant.required === undefined ? Boolean(mutant.decision) : mutant.required === 0;
  return mutant.detected === 0 && decided ? "by_decision" : "missed";
}

/** The square of a result: its tone and its icon. */
export const SQUARES: Readonly<Record<Outcome, readonly [tone: string, icon: IconName]>> = {
  missed: ["critical", "alert"],
  detected: ["good", "check"],
  by_decision: ["neutral", "skipped"],
  not_applicable: ["neutral", "skipped"],
};

/** What one bug with this result is called, and what several are. A bug that does not apply has no word. */
const WORDS: readonly (readonly [Outcome, one: string, several: string])[] = [
  ["detected", "caught", "caught"],
  ["by_decision", "not caught, with a written reason", "not caught, each with a written reason"],
  ["missed", "missed", "missed"],
];

export const outcomeWords = (outcome: Outcome): string => WORDS.find(([kind]) => kind === outcome)?.[1] ?? "";

/** "21 caught and 5 not caught, each with a written reason". A bug that does not apply is not counted. */
export function bugCounts(outcomes: readonly Outcome[]): string {
  return joined(
    WORDS.flatMap(([kind, one, several]) => {
      const count = outcomes.filter((outcome) => outcome === kind).length;
      return count > 0 ? [`${formatCount(count)} ${count === 1 ? one : several}`] : [];
    }),
  );
}
