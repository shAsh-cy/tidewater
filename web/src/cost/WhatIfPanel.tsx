// The what-if panel: target file size and reads per day, computed in the page from the
// cost model's published coefficients, with the payback curve.
import { useId } from "react";
import { useController } from "../app/controller";
import { Slider, StatePanel } from "../design/components";
import { formatBytes, formatCount, formatDecimal, formatDollars, formatDuration } from "../format/format";
import type { Cost, PriceTable } from "../generated/report";
import { useStore } from "../state/store";
import {
  baselineFrom,
  daysToMs,
  paybackCurve,
  READS_PER_DAY,
  TARGET_SIZES_MB,
  whatIf,
  type WhatIf,
} from "./model";

const CHART_W = 100;
const CHART_H = 50;

function PaybackChart({ result }: { result: WhatIf }) {
  const curve = paybackCurve(result);
  const y = (dollars: number) => CHART_H - (dollars / curve.maxDollars) * CHART_H;
  const paybackX = result.paybackDays === null ? null : (result.paybackDays / curve.horizonDays) * CHART_W;
  return (
    <figure className="payback">
      <figcaption>Payback curve: cumulative request dollars against time after compaction</figcaption>
      <div className="payback__plot">
        <div className="payback__y" aria-hidden="true">
          <span>{formatDollars(curve.maxDollars)}</span>
          <span>$0</span>
        </div>
        <svg
          viewBox={`0 0 ${CHART_W} ${CHART_H}`}
          preserveAspectRatio="none"
          role="img"
          aria-label={
            result.paybackDays === null
              ? "The saving stays at zero, below the compaction cost."
              : `Cumulative saving crosses the compaction cost after ${formatDuration(daysToMs(result.paybackDays))}.`
          }
        >
          <line className="payback__grid" x1="0" x2={CHART_W} y1={CHART_H} y2={CHART_H} />
          <line className="payback__grid" x1="0" x2="0" y1="0" y2={CHART_H} />
          <line
            className="payback__cost"
            x1="0"
            x2={CHART_W}
            y1={y(result.compactionDollars)}
            y2={y(result.compactionDollars)}
          />
          <line className="payback__saving" x1="0" x2={CHART_W} y1={CHART_H} y2={y(curve.savedAtHorizon)} />
          {paybackX === null ? null : (
            <line className="payback__marker" x1={paybackX} x2={paybackX} y1="0" y2={CHART_H} />
          )}
        </svg>
        <div className="payback__x" aria-hidden="true">
          <span>0 after compaction</span>
          <span>{formatDuration(daysToMs(curve.horizonDays))} after</span>
        </div>
      </div>
      <ul className="payback__legend">
        <li>
          <span className="payback__key payback__key--cost" aria-hidden="true" />
          one-time compaction cost ({formatDollars(result.compactionDollars)})
        </li>
        <li>
          <span className="payback__key payback__key--saving" aria-hidden="true" />
          cumulative read saving ({formatDollars(result.savedDollarsPerDay)} per day)
        </li>
        <li>
          <span className="payback__key payback__key--marker" aria-hidden="true" />
          payback point
        </li>
      </ul>
    </figure>
  );
}

function Results({ result }: { result: WhatIf }) {
  return (
    <dl className="whatif__results">
      <div className="whatif__headline">
        <dt>Payback</dt>
        <dd>
          {result.paybackDays === null || result.paybackReads === null
            ? "never: this target does not reduce the file count"
            : `${formatDuration(daysToMs(result.paybackDays))} (${formatCount(Math.ceil(result.paybackReads))} full reads)`}
        </dd>
      </div>
      <div>
        <dt>Data files</dt>
        <dd>
          {formatCount(result.filesBefore)} before, {formatCount(result.filesAfter)} after
        </dd>
      </div>
      <div>
        <dt>Rows per file at target</dt>
        <dd>{formatCount(Math.round(result.rowsPerFile))} rows</dd>
      </div>
      <div>
        <dt>Saved per full read</dt>
        <dd>
          {formatDollars(result.savedDollarsPerRead)} and {formatDuration(Math.round(result.savedMsPerRead))}{" "}
          of file opens
        </dd>
      </div>
    </dl>
  );
}

export function WhatIfPanel({ cost, table }: { cost: Cost; table: PriceTable }) {
  const controller = useController();
  const selectId = useId();
  const state = useStore((s) => s.cost);
  const compactions = cost.operations.filter((o) => o.op === "compact");
  const operation = compactions.find((o) => o.id === state.operation) ?? compactions[0];
  if (!operation) {
    return (
      <StatePanel kind="empty" title="No compaction to start from">
        <p>The what-if panel starts from a measured compaction, and this cost file has none.</p>
      </StatePanel>
    );
  }
  const baseline = baselineFrom(operation, cost.coefficients);
  const targetIndex = Math.min(state.targetIndex, TARGET_SIZES_MB.length - 1);
  const readsIndex = Math.min(state.readsIndex, READS_PER_DAY.length - 1);
  const targetMb = TARGET_SIZES_MB[targetIndex] ?? 128;
  const readsPerDay = READS_PER_DAY[readsIndex] ?? 100;
  const result = whatIf(baseline, targetMb, readsPerDay, cost.coefficients, table);
  return (
    <div className="whatif">
      <div className="whatif__inputs">
        <div className="whatif__field">
          <label htmlFor={selectId}>Start from measured operation</label>
          <select
            id={selectId}
            value={operation.id}
            onChange={(event) => {
              controller.patchCost({ operation: event.currentTarget.value });
            }}
          >
            {compactions.map((o) => (
              <option key={o.id} value={o.id}>
                {o.label}
              </option>
            ))}
          </select>
          <p className="tw-muted">
            {formatBytes(baseline.rewrittenBytes)} rewritten, about {formatCount(baseline.filesBefore)} input
            files
          </p>
        </div>
        <Slider
          label="Target file size"
          min={0}
          max={TARGET_SIZES_MB.length - 1}
          value={targetIndex}
          valueText={`${targetMb} MiB`}
          onChange={(value) => {
            controller.patchCost({ targetIndex: value });
          }}
        />
        <Slider
          label="Full reads of this data per day"
          min={0}
          max={READS_PER_DAY.length - 1}
          value={readsIndex}
          valueText={`${formatCount(readsPerDay)} reads per day`}
          onChange={(value) => {
            controller.patchCost({ readsIndex: value });
          }}
        />
      </div>
      <div className="whatif__output" aria-live="polite">
        <Results result={result} />
        <PaybackChart result={result} />
      </div>
      <details className="whatif__method">
        <summary>How this is computed</summary>
        <p>
          Files after = rewritten bytes / target size, rounded up. Compaction cost = files after x{" "}
          {formatDecimal(cost.coefficients.requests_per_file_write)} Class A requests + files before x{" "}
          {formatDecimal(cost.coefficients.requests_per_file_read)} Class B requests, priced with the selected
          table. Each full read saves (files before - files after) x{" "}
          {formatDecimal(cost.coefficients.requests_per_file_read)} Class B requests and{" "}
          {formatDecimal(cost.coefficients.per_file_open_ms)} ms per file it no longer opens. Payback =
          compaction cost / saving per read. Files before is estimated as measured Class B requests / requests
          per file read. Free allowances and storage dollars are left out.
        </p>
        <p>
          Coefficients from the cost file: file open {formatDecimal(cost.coefficients.per_file_open_ms)} ms,
          scan {formatDecimal(cost.coefficients.per_mb_scan_ms)} ms per MiB, average row{" "}
          {formatDecimal(cost.coefficients.avg_row_bytes)} bytes, fit R squared{" "}
          {formatDecimal(cost.coefficients.fit_r2)}.
          {cost.coefficients.note ? ` ${cost.coefficients.note}` : ""}
        </p>
      </details>
    </div>
  );
}
