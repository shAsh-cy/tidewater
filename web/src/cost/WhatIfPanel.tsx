// The what-if panel: target file size and reads per day, computed in the page from the
// cost model's published coefficients, with the payback curve.
import { useController } from "../app/controller";
import { StatePanel } from "../design/StatePanel";
import {
  cssPercent,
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

function Grid() {
  return (
    <>
      {TICKS.map((share) => (
        <line
          key={`h${share}`}
          className="payback__grid"
          x1="0"
          x2="100%"
          y1={cssPercent(share)}
          y2={cssPercent(share)}
        />
      ))}
      {TICKS.map((share) => (
        <line
          key={`v${share}`}
          className="payback__grid"
          x1={cssPercent(share)}
          x2={cssPercent(share)}
          y1="0"
          y2="100%"
        />
      ))}
    </>
  );
}

interface CrossingProps {
  /** Where the saving crosses the cost, as CSS percentages of the plot. */
  readonly x: string;
  readonly y: string;
  /** The label goes left of the marker when the marker is in the right part of the plot. */
  readonly left: boolean;
  readonly label: string;
}

/** The payback point: a marker line, a dot, and one text beside it. */
function Crossing({ x, y, left, label }: CrossingProps) {
  // Right of the marker the saving line runs above the cost line, so the label goes below it;
  // left of the marker it is the other way round.
  return (
    <>
      <line className="payback__marker" x1={x} x2={x} y1="0" y2="100%" />
      <circle className="payback__point" cx={x} cy={y} r="5" />
      <text
        className="payback__label"
        x={x}
        y={y}
        dx={left ? -14 : 14}
        dy={left ? -14 : 28}
        textAnchor={left ? "end" : "start"}
      >
        {label}
      </text>
    </>
  );
}

/** The title and the tick labels of the vertical axis, top to bottom. */
function DollarAxis({ maxDollars }: { maxDollars: number }) {
  return (
    <>
      <p className="payback__y-title" aria-hidden="true">
        request dollars
      </p>
      <div className="payback__y" aria-hidden="true">
        {[...TICKS].reverse().map((share) => (
          <span key={share}>{formatDollars(maxDollars * share)}</span>
        ))}
      </div>
    </>
  );
}

interface PlotProps {
  readonly result: WhatIf;
  /** The payback time in words, or null when the saving never reaches the cost. */
  readonly payback: string | null;
}

// Drawn with percentage coordinates and no viewBox, so lines stretch with the box while the
// label text keeps its size.
function PaybackPlot({ result, payback }: PlotProps) {
  const curve = paybackCurve(result);
  const y = (dollars: number) => cssPercent(1 - dollars / curve.maxDollars);
  const cost = y(result.compactionDollars);
  const crossing = result.paybackDays === null ? null : result.paybackDays / curve.horizonDays;
  const label =
    payback === null
      ? "The saving stays at zero, below the compaction cost."
      : `Cumulative saving crosses the compaction cost after ${payback}.`;
  return (
    <div className="payback__plot">
      <DollarAxis maxDollars={curve.maxDollars} />
      <svg role="img" aria-label={label}>
        <Grid />
        <line className="payback__cost" x1="0" x2="100%" y1={cost} y2={cost} />
        <line className="payback__saving" x1="0" x2="100%" y1="100%" y2={y(curve.savedAtHorizon)} />
        {crossing === null || payback === null ? null : (
          <Crossing
            x={cssPercent(crossing)}
            y={cost}
            left={crossing > 0.6}
            label={`paid back after ${payback}, at ${formatDollars(result.compactionDollars)}`}
          />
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
  );
}

function PaybackLegend({ result }: { result: WhatIf }) {
  return (
    <ul className="payback__legend">
      <li className="payback__key payback__key--cost">
        What the compaction costs once: {formatDollars(result.compactionDollars)}
      </li>
      <li className="payback__key payback__key--saving">
        What readers have saved: {formatDollars(result.savedDollarsPerDay)} per day
      </li>
    </ul>
  );
}

function PaybackChart({ result }: { result: WhatIf }) {
  const payback = result.paybackDays === null ? null : formatDuration(daysToMs(result.paybackDays));
  return (
    <figure className="payback">
      <PaybackLegend result={result} />
      <PaybackPlot result={result} payback={payback} />
      {payback === null ? null : (
        <p className="payback__crossing">
          Paid back after {payback}, at {formatDollars(result.compactionDollars)}.
        </p>
      )}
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
    <dl className="facts whatif__results">
      <div className="whatif__headline">
        <dt>The compaction has paid for itself</dt>
        <dd>{paybackHeadline(result, readsPerDay)}</dd>
      </div>
      <div>
        <dt>Data files</dt>
        <dd>
          {formatCount(result.filesBefore)} before ({baseline.source === "recorded" ? "recorded" : "estimate"}
          ), {formatCount(result.filesAfter)} after at this target
          {baseline.recordedFilesAfter === null ? null : (
            <span> (the run itself ended with {formatCount(baseline.recordedFilesAfter)})</span>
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
    <details className="whatif__bases">
      <summary>Two payback figures, two bases</summary>
      <dl className="facts">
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
    </details>
  );
}

interface WhatIfPanelProps {
  readonly cost: Cost;
  readonly table: PriceTable;
  /** The benchmarks document, when there is one: its engine comparison records file counts. */
  readonly benchmarks: Benchmarks | null;
}

/** Where the input file count of the starting point comes from, in one sentence. */
function baselineSentence(baseline: Baseline): string {
  const rewritten = formatBytes(baseline.rewrittenBytes);
  const files = plural(baseline.filesBefore, "input file");
  return baseline.source === "recorded"
    ? `${rewritten} rewritten from ${files}, the count recorded for this run in the engine comparison below.`
    : `${rewritten} rewritten from an estimated ${files}. No document here records the input file count of this run, so it is measured Class B requests divided by requests per file read. The real count can differ, because that divisor is an average and a rewrite also reads delete files and manifests.`;
}

interface OperationPickerProps {
  readonly compactions: readonly CostOperation[];
  readonly operation: CostOperation;
  readonly baseline: Baseline;
}

function OperationPicker({ compactions, operation, baseline }: OperationPickerProps) {
  const controller = useController();
  return (
    <>
      <label className="choice whatif__start">
        Start from this measured run
        <select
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
      </label>
      <p className="source">{baselineSentence(baseline)}</p>
    </>
  );
}

interface SliderProps {
  readonly label: string;
  /** The number of values the slider steps through. */
  readonly count: number;
  readonly value: number;
  /** The value as the reader should read it, with its unit. */
  readonly text: string;
  readonly onChange: (value: number) => void;
}

function Slider({ label, count, value, text, onChange }: SliderProps) {
  return (
    <label className="slider">
      <span>{label}</span>
      <strong>{text}</strong>
      <input
        type="range"
        min={0}
        max={count - 1}
        value={value}
        aria-label={label}
        aria-valuetext={text}
        onChange={(event) => {
          onChange(Number(event.currentTarget.value));
        }}
      />
    </label>
  );
}

/** The two sliders: target file size and reads per day, each over a fixed list of values. */
function Settings({ targetIndex, readsIndex }: { targetIndex: number; readsIndex: number }) {
  const controller = useController();
  return (
    <>
      <Slider
        label="Target file size"
        count={TARGET_SIZES_MB.length}
        value={targetIndex}
        text={`${TARGET_SIZES_MB[targetIndex] ?? DEFAULT_TARGET_MB} MiB`}
        onChange={(value) => {
          controller.patchCost({ targetIndex: value });
        }}
      />
      <Slider
        label="Full reads of this data per day"
        count={READS_PER_DAY.length}
        value={readsIndex}
        text={`${plural(READS_PER_DAY[readsIndex] ?? DEFAULT_READS_PER_DAY, "read")} per day`}
        onChange={(value) => {
          controller.patchCost({ readsIndex: value });
        }}
      />
    </>
  );
}

function Method({ coefficients: c }: { coefficients: Cost["coefficients"] }) {
  return (
    <details>
      <summary>How this is computed</summary>
      <p>
        Files after = rewritten bytes / target size, rounded up. Compaction cost = files after x{" "}
        {formatDecimal(c.requests_per_file_write)} Class A requests + files before x{" "}
        {formatDecimal(c.requests_per_file_read)} Class B requests, priced with the selected table. Each full
        read saves (files before - files after) x {formatDecimal(c.requests_per_file_read)} Class B requests
        and {formatDecimal(c.per_file_open_ms)} ms per file it no longer opens. Payback = compaction cost /
        saving per read. Files before is the count recorded in the engine comparison when it holds this run,
        and otherwise an estimate: measured Class B requests / requests per file read. Free allowances and
        storage dollars are left out.
      </p>
      <p>
        Coefficients from the cost file: file open {formatDecimal(c.per_file_open_ms)} ms, scan{" "}
        {formatDecimal(c.per_mb_scan_ms)} ms per MiB, average row {formatDecimal(c.avg_row_bytes)} bytes, fit
        R squared {formatDecimal(c.fit_r2)}.{c.note ? ` ${c.note}` : ""}
      </p>
    </details>
  );
}

const DEFAULT_TARGET_MB = 128;
const DEFAULT_READS_PER_DAY = 100;

export function WhatIfPanel({ cost, table, benchmarks }: WhatIfPanelProps) {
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
  const targetMb = TARGET_SIZES_MB[targetIndex] ?? DEFAULT_TARGET_MB;
  const readsPerDay = READS_PER_DAY[readsIndex] ?? DEFAULT_READS_PER_DAY;
  const result = whatIf(baseline, targetMb, readsPerDay, cost.coefficients, table);
  return (
    <div className="whatif">
      <div className="whatif__inputs">
        <Settings targetIndex={targetIndex} readsIndex={readsIndex} />
        <OperationPicker compactions={compactions} operation={operation} baseline={baseline} />
      </div>
      <div className="whatif__output" aria-live="polite">
        <Results result={result} baseline={baseline} readsPerDay={readsPerDay} />
        <PaybackChart result={result} />
      </div>
      <div className="whatif__more">
        <TwoBases operation={operation} result={result} table={table} />
        <Method coefficients={cost.coefficients} />
      </div>
    </div>
  );
}
