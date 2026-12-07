// Names of the harness invariants, by the id used in reports.
import type { InvariantId } from "../generated/report";

const NAMES: Readonly<Record<InvariantId, string>> = {
  I1: "logical content invariant",
  I2: "time travel",
  I3: "no live file is missing",
  I4: "orphan safety",
  I5: "no resurrection",
  I6: "row lineage",
  I7: "metadata validity",
  I8: "honest outcome",
  I9: "reclamation accounting",
  "reader-disagreement": "readers disagree",
};

/** For example "I5 (no resurrection)". */
export function invariantLabel(id: InvariantId): string {
  return id === "reader-disagreement" ? NAMES[id] : `${id} (${NAMES[id]})`;
}

export function invariantList(ids: readonly InvariantId[]): string {
  return ids.length === 0 ? "none" : ids.map(invariantLabel).join(", ");
}

/** Every invariant id, in the order of the names above. */
export const INVARIANT_IDS = Object.keys(NAMES) as InvariantId[];

/** Ids alone, in the order of the key, for a table that explains them once: "I1, I5". */
export function invariantIds(ids: readonly InvariantId[]): string {
  const ordered = [...ids].sort((a, b) => INVARIANT_IDS.indexOf(a) - INVARIANT_IDS.indexOf(b));
  return ordered.length === 0
    ? "none"
    : ordered.map((id) => (id === "reader-disagreement" ? NAMES[id] : id)).join(", ");
}
