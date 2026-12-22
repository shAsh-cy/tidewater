// What the landing page knows. The build reads it from evidence/ (scripts/landing-evidence.ts) and
// puts it into the script, so the page makes no request for data and can never show an older file.
import type { Cell, Cost, Scenario } from "../generated/report";
import type { ShownMatrix } from "../matrix/RunTable";
import type { Outcome } from "../bugs/outcome";

export type LandingCell = Pick<Cell, "engine" | "scenario" | "status" | "disclosure">;

export interface LandingMatrix extends ShownMatrix {
  readonly cells: readonly LandingCell[];
}

export interface PlantedBug {
  readonly id: string;
  readonly name: string;
  readonly outcome: Outcome;
}

/** Null stands for a file that has not been generated. */
export interface LandingEvidence {
  readonly scenario: Scenario | null;
  readonly matrix: LandingMatrix | null;
  readonly bugs: readonly PlantedBug[] | null;
  readonly cost: Pick<Cost, "operations" | "price_tables"> | null;
}
