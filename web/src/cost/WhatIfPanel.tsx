// The what-if panel: target file size and reads per day, computed in the page from the
// cost model's published coefficients, with the payback curve.
import { useId } from "react";
import { useController } from "../app/controller";
import { Slider, StatePanel } from "../design/components";
import {
  formatBytes,
  formatCount,
  formatDecimal,
  formatDollars,
  formatDuration,
  orNotAvailable,
  plural,
} from "../format/format";
import type { Benchmarks, Cost, CostOperation, PriceTable } from "../generated/report";
import { useStore } from "../state/store";
import {
  baselineFrom,
  daysToMs,
  fullReads,
  paybackHeadline,
  paybackCurve,
  READS_PER_DAY,
  requestDollars,
  TARGET_SIZES_MB,
  whatIf,
  type Baseline,
  type WhatIf,
} from "./model";

/** Gridlines and tick labels sit at these shares of each axis. */
const TICKS: readonly number[] = [0, 0.5, 1];

function percent(share: number): string {
  return `${(share * 100).toFixed(2)}%`;
}

// Drawn with percentage coordinates and no viewBox, so lines stretch with the box while the
// label text keeps its size.
function PaybackChart({ result }: { result: WhatIf }) {
  const curve = paybackCurve(result);
  const y = (dollars: number) => percent(1 - dollars / curve.maxDollars);
  const crossing = result.paybackDays === null ? null : result.paybackDays / curve.horizonDays;
  const payback = result.paybackDays === null ? null : formatDuration(daysToMs(result.paybackDays));
  const labelBox = useId();
  return (
    <figure className="payback">
      <figcaption>Payback curve: cumulative request dollars against time after compaction</figcaption>
      <div className="payback__plot">
        <p className="payback__y-title" aria-hidden="true">
          cumulative request dollars
        </p>
        <div className="payback__y" aria-hidden="true">
          {[...TICKS].reverse().map((share) => (
            <span key={share}>{formatDollars(curve.maxDollars * share)}</span>
          ))}
        </div>
        <svg
          role="img"
          aria-label={
            payback === null
              ? "The saving stays at zero, below the compaction cost."
              : `Cumulative saving crosses the compaction cost after ${payback}.`
          }
        >
          {TICKS.map((share) => (
            <line
              key={`h${share}`}
              className="payback__grid"
              x1="0"
              x2="100%"
              y1={percent(share)}
              y2={percent(share)}
            />
          ))}
          {TICKS.map((share) => (
            <line
              key={`v${share}`}
              className="payback__grid"
              x1={percent(share)}
              x2={percent(share)}
              y1="0"
              y2="100%"
            />
          ))}
          <line
            className="payback__cost"
            x1="0"
            x2="100%"
            y1={y(result.compactionDollars)}
            y2={y(result.compactionDollars)}
          />
          <line className="payback__saving" x1="0" x2="100%" y1="100%" y2={y(curve.savedAtHorizon)} />
          {crossing === null || payback === null ? null : (
            <>
              <line
                className="payback__marker"
                x1={percent(crossing)}
                x2={percent(crossing)}
                y1="0"
                y2="100%"
              />
              <circle
                className="payback__point"
                cx={percent(crossing)}
                cy={y(result.compactionDollars)}
                r="4"
              />
              {/* One text run on one filled box. Right of the marker the saving line runs above the
                  cost line, so the label goes below it; left of the marker it is the other way round. */}
              <filter id={labelBox} x="-0.03" y="-0.2" width="1.06" height="1.4">
                <feFlood className="payback__label-box" result="box" />
                <feComposite in="SourceGraphic" in2="box" operator="over" />
              </filter>
              <text
                className="payback__label"
                filter={`url(#${labelBox})`}
                x={percent(crossing)}
                y={y(result.compactionDollars)}
                dx={crossing > 0.6 ? -12 : 12}
                dy={crossing > 0.6 ? -12 : 22}
                textAnchor={crossing > 0.6 ? "end" : "start"}
              >
                paid back after {payback}, at {formatDollars(result.compactionDollars)}
              </text>
            </>
          )}
        </svg>
        <div className="payback__x" aria-hidden="true">
          {TICKS.map((share) => (
            <span key={share}>{formatDuration(daysToMs(curve.horizonDays * share))}</span>
          ))}
        </div>
        <p className="payback__x-title" aria-hidden="true">
          time after compaction
        </p>
      </div>
      {payback === null ? null : (
        <p className="payback__crossing">
          Crossing: paid back after {payback}, at {formatDollars(result.compactionDollars)}.
        </p>
      )}
      <ul className="payback__legend">
        <li>
          <span className="payback__key payback__key--cost" aria-hidden="true" />
          one-time compaction cost in this model ({formatDollars(result.compactionDollars)})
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

interface ResultsProps {
  readonly result: WhatIf;
  readonly baseline: Baseline;
  readonly readsPerDay: number;
}

function Results({ result, baseline, readsPerDay }: ResultsProps) {
  return (
    <dl className="whatif__results">
      <div className="whatif__headline">
        <dt>Payback in this model</dt>
        <dd>{paybackHeadline(result, readsPerDay)}</dd>
      </div>
      <div>
        <dt>Data files</dt>
        <dd>
          {formatCount(result.filesBefore)} before ({baseline.source === "recorded" ? "recorded" : "estimate"}
          ), {formatCount(result.filesAfter)} after at this target
          {baseline.recordedFilesAfter === null ? null : (
            <span className="whatif__recorded">
              {" "}
              (the run itself ended with {formatCount(baseline.recordedFilesAfter)})
            </span>
          )}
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

/** Says in one place why the table's payback and this panel's payback are different numbers. */
function TwoBases({
  operation,
  result,
  table,
}: {
  operation: CostOperation;
  result: WhatIf;
  table: PriceTable;
}) {
  return (
    <div className="whatif__bases">
      <h4>Two payback figures, two bases</h4>
      <dl>
        <div>
          <dt>Report, as measured</dt>
          <dd>
            {orNotAvailable(operation.payback_reads, fullReads)}, for{" "}
            {formatDollars(requestDollars(operation.measured, table))} of requests
          </dd>
        </div>
        <div>
          <dt>This model, at your settings</dt>
          <dd>
            {orNotAvailable(result.paybackReads, fullReads)}, for {formatDollars(result.compactionDollars)} of
            requests
          </dd>
        </div>
      </dl>
      <p>
        The report figure is the harness's own, for the run as it happened: every request the rewrite sent, at
        the target size it ran with. The model figure recomputes cost and saving from the per-file
        coefficients for the target size you choose and counts only data file reads and writes, so the two
        agree only where the model matches the run.
      </p>
    </div>
  );
}

interface WhatIfPanelProps {
  readonly cost: Cost;
  readonly table: PriceTable;
  /** The benchmarks document, when there is one: its engine comparison records file counts. */
  readonly benchmarks: Benchmarks | null;
}

export function WhatIfPanel({ cost, table, benchmarks }: WhatIfPanelProps) {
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
  const baseline = baselineFrom(operation, cost.coefficients, benchmarks);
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
            {baseline.source === "recorded"
              ? `${formatBytes(baseline.rewrittenBytes)} rewritten from ${plural(baseline.filesBefore, "input file")}, the count recorded for this run in the engine comparison below.`
              : `${formatBytes(baseline.rewrittenBytes)} rewritten from an estimated ${plural(baseline.filesBefore, "input file")}. No document here records the input file count of this run, so it is measured Class B requests divided by requests per file read. The real count can differ, because that divisor is an average and a rewrite also reads delete files and manifests.`}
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
          valueText={`${plural(readsPerDay, "read")} per day`}
          onChange={(value) => {
            controller.patchCost({ readsIndex: value });
          }}
        />
        <TwoBases operation={operation} result={result} table={table} />
      </div>
      <div className="whatif__output" aria-live="polite">
        <Results result={result} baseline={baseline} readsPerDay={readsPerDay} />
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
          compaction cost / saving per read. Files before is the count recorded in the engine comparison when
          it holds this run, and otherwise an estimate: measured Class B requests / requests per file read.
          Free allowances and storage dollars are left out.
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
