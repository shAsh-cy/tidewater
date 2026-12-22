// How the result of an injected bug reads, for the landing page and the explorer.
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

const WORDS: readonly (readonly [Outcome, string])[] = [
  ["detected", "caught"],
  ["by_decision", "not caught, each with a written reason"],
  ["missed", "missed"],
];

/** "21 caught and 5 not caught, each with a written reason". A bug that does not apply is not counted. */
export function bugCounts(outcomes: readonly Outcome[]): string {
  return joined(
    WORDS.flatMap(([kind, words]) => {
      const count = outcomes.filter((one) => one === kind).length;
      return count > 0 ? [`${formatCount(count)} ${words}`] : [];
    }),
  );
}
