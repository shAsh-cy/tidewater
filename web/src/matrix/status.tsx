// How a matrix cell status reads: label, tone and explanation, in one place.
import { Badge, type Tone } from "../design/components";
import type { IconName } from "../design/icons";
import { invariantLabel } from "../format/invariants";
import type { Cell, Tier } from "../generated/report";

type Status = Cell["status"];

interface StatusInfo {
  readonly label: string;
  readonly tone: Tone;
  readonly meaning: string;
}

export const STATUS_INFO: Readonly<Record<Status, StatusInfo>> = {
  pass: { label: "Pass", tone: "good", meaning: "every invariant held on every seed" },
  finding: {
    label: "Finding",
    tone: "critical",
    meaning:
      "an invariant was violated; the cell names it and opens the playback where the report holds them, or says that the report is pending",
  },
  unsupported: {
    label: "Unsupported",
    tone: "warning",
    meaning: "the engine documents no support for the operation",
  },
  observed: {
    label: "Observed",
    tone: "warning",
    meaning:
      "an invariant was violated in a run that did not repeat; the cell opens the playback where the report holds it, or says that the report is pending. Not a pass",
  },
  not_exercised: {
    label: "Not exercised",
    tone: "neutral",
    meaning: "no violation, but what the scenario exists to test did not occur. Not a pass",
  },
  not_run: {
    label: "Not run",
    tone: "neutral",
    meaning: "the scenario was not run; the reason is recorded",
  },
};

export const STATUS_ORDER: readonly Status[] = [
  "finding",
  "observed",
  "unsupported",
  "not_exercised",
  "not_run",
  "pass",
];

/** What each tier runs against, as docs/BENCHMARKS.md describes them. */
export const TIER_NOTES: Readonly<Record<Tier, string>> = {
  model: "a SQLite catalog and local files behind a counting store, with a manual clock",
  engine: "a REST catalog on PostgreSQL and an S3-compatible store behind a counting proxy",
};

/** What a finding status means. The report carries the short form only. */
const FINDING_STATUS_NOTES: Readonly<Record<string, string>> = {
  "pending report": "not yet reported to the maintainers of the engine",
  reported: "reported to the maintainers of the engine",
  fixed: "fixed in the engine after the report",
};

export function findingStatusText(status: string): string {
  const note = FINDING_STATUS_NOTES[status];
  return note ? `${status} (${note})` : status;
}

/**
 * For example "Pass", or "Finding: I5 (no resurrection)" so the invariant id is never left undecoded.
 * An observed violation names its invariant the same way. A violation whose report is pending says so.
 */
export function statusLabel(cell: Pick<Cell, "status" | "disclosure" | "invariant">): string {
  const info = STATUS_INFO[cell.status];
  if (cell.disclosure === "pending") return `${info.label}, report pending`;
  return (cell.status === "finding" || cell.status === "observed") && cell.invariant
    ? `${info.label}: ${invariantLabel(cell.invariant)}`
    : info.label;
}

/** Icons for the statuses that share a tone with another one, so no two statuses look alike. */
export const STATUS_ICONS: Readonly<Partial<Record<Status, IconName>>> = {
  observed: "observed",
  not_exercised: "partial",
};

export function StatusBadge({ cell }: { cell: Cell }) {
  const icon = STATUS_ICONS[cell.status];
  const tone = STATUS_INFO[cell.status].tone;
  return icon ? (
    <Badge tone={tone} icon={icon}>
      {statusLabel(cell)}
    </Badge>
  ) : (
    <Badge tone={tone}>{statusLabel(cell)}</Badge>
  );
}

/** Cells per status. A status is counted on its own line and never folded into the passes. */
export function statusCounts(cells: readonly Pick<Cell, "status">[]): ReadonlyMap<Status, number> {
  const counts = new Map<Status, number>();
  for (const cell of cells) counts.set(cell.status, (counts.get(cell.status) ?? 0) + 1);
  return counts;
}
