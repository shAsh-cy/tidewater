// The matrix in sentences.
import { formatCount, joined } from "../format/format";
import type { ShownMatrix } from "./RunTable";
import { STATUS_INFO, STATUS_ORDER, statusCounts } from "./status";

/** "24 pass, 1 finding and 3 not exercised", with the passes first. */
export function matrixCounts({ cells }: Pick<ShownMatrix, "cells">): string {
  const counts = statusCounts(cells);
  const rest = STATUS_ORDER.filter((status) => status !== "pass");
  return joined(
    (["pass", ...rest] as const).flatMap((status) => {
      const count = counts.get(status);
      return count ? [`${formatCount(count)} ${STATUS_INFO[status].label.toLowerCase()}`] : [];
    }),
  );
}

/** The counts, and what may be read from them. */
export function matrixReading(matrix: Pick<ShownMatrix, "cells">): string {
  const counts = matrixCounts(matrix);
  return counts ? `${counts}. Only a pass counts as a pass.` : "No run has a result yet.";
}
