// Which steps of a playback explain the result of its cell, so the detail can open on one of
// them and tag them in the step list.
import type { Cell, Playback, Step } from "../generated/report";

/** Steps that begin or pause a run say nothing about how it ended. */
function ended(step: Step): boolean {
  return step.outcome !== "ok";
}

/**
 * The `index` values of the steps that explain a status that is not a pass.
 *
 * A violation is explained by its own step. A cell that was not exercised lists the facts that did
 * not occur as "operation:fact" ("dangling:committed"); the steps that explain it are the ended
 * maintenance steps of that operation, which show how those runs ended instead. When no fact
 * names an operation of the playback, the last maintenance step is the one to read. A pass has
 * nothing to explain.
 */
export function explainingSteps(playback: Playback, cell: Cell | null): readonly number[] {
  if (playback.violation) return [playback.violation.step];
  if (cell?.status !== "not_exercised") return [];
  const maintenance = playback.steps.filter((step) => step.lane === "maintainer");
  const operations = new Set((cell.missing ?? []).map((fact) => fact.split(":")[0] ?? ""));
  const named = maintenance.filter((step) => operations.has(step.op));
  const closing = named.filter(ended);
  const chosen = closing.length > 0 ? closing : named;
  if (chosen.length > 0) return chosen.map((step) => step.index);
  const last = maintenance.filter(ended).at(-1) ?? maintenance.at(-1);
  return last ? [last.index] : [];
}
