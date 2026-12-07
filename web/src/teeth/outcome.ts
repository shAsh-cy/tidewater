// How a row of the injected-bug table reads. Apart from the view so the evidence strip can count
// the rows left undetected by decision without loading the view.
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

/** Rows that ran and were left undetected by a recorded decision. */
export function undetectedByDecision(mutants: readonly Mutant[]): number {
  return mutants.filter((mutant) => outcome(mutant) === "by_decision").length;
}
