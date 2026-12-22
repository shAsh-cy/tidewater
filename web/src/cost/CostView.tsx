// The cost view of the explorer: what the model predicted against what was measured, when a
// compaction pays for itself, and the measured times.
import { useController } from "../app/controller";
import { readyData } from "../data/dataset";
import { DataTable, type Column } from "../design/DataTable";
import { StatePanel } from "../design/StatePanel";
import { Switch } from "../design/Switch";
import {
  formatBytes,
  formatCount,
  formatDollars,
  formatPercent,
  formatPredictionError,
  NOT_AVAILABLE,
  orNotAvailable,
  plural,
  predictionError,
} from "../format/format";
import type { Benchmarks, Cost, CostOperation, PriceTable, Requests } from "../generated/report";
import { PartGate, ResourceGate } from "../shell/ResourceGate";
import { Section } from "../shell/Section";
import { ViewHead } from "../shell/ViewHead";
import { activeData, isUserReport } from "../state/selectors";
import { useStore, type AppState, type CostMeasure } from "../state/store";
import { BenchmarksBody } from "./Benchmarks";
import { fullReads, measureValue, requestDollars } from "./model";
import { WhatIfPanel } from "./WhatIfPanel";

const MEASURES: readonly { id: CostMeasure; label: string }[] = [
  { id: "class_a", label: "Writes and lists" },
  { id: "class_b", label: "Reads" },
  { id: "bytes_written", label: "Bytes written" },
  { id: "dollars", label: "Dollars" },
];

const FORMATTERS: Readonly<Record<CostMeasure, (value: number) => string>> = {
  class_a: (v) => plural(v, "request"),
  class_b: (v) => plural(v, "request"),
  bytes_written: formatBytes,
  dollars: formatDollars,
};

/** The price list the reader has picked, else the first one whose prices were checked. */
function shownPrices(state: AppState): PriceTable | undefined {
  const tables = readyData(activeData(state).cost)?.price_tables;
  return (
    tables?.find((t) => t.id === state.cost.priceTable) ??
    tables?.find((t) => !t.verify_before_use) ??
    tables?.[0]
  );
}

interface BarProps {
  readonly kind: "predicted" | "measured";
  readonly share: number;
  readonly text: string;
}

function Bar({ kind, share, text }: BarProps) {
  return (
    <p className={`bar bar--${kind}`}>
      <span>{kind}</span>
      <span className="bar__track">{share > 0 ? <i style={{ width: `${share * 100}%` }} /> : null}</span>
      <strong>{text}</strong>
    </p>
  );
}

function OperationBars({ cost, table }: { cost: Cost; table: PriceTable }) {
  const measure = useStore((s) => s.cost.measure);
  const value = (requests: Requests) => measureValue(requests, measure, table);
  const max = Math.max(0, ...cost.operations.flatMap((o) => [value(o.predicted), value(o.measured)]));
  return (
    <ul className="bars">
      {cost.operations.map((o) => (
        <li key={o.id}>
          <p className="bars__label">{o.label}</p>
          {(["predicted", "measured"] as const).map((kind) => (
            <Bar
              key={kind}
              kind={kind}
              share={max > 0 ? value(o[kind]) / max : 0}
              text={FORMATTERS[measure](value(o[kind]))}
            />
          ))}
        </li>
      ))}
    </ul>
  );
}

function PriceNote({ table }: { table: PriceTable }) {
  return (
    <p className="source">
      {table.label}: {formatDollars(table.class_a_per_million)} per million writes and lists (class A),{" "}
      {formatDollars(table.class_b_per_million)} per million reads (class B),{" "}
      {formatDollars(table.storage_per_gb_month)} per GB-month stored.{" "}
      {table.verify_before_use ? (
        <strong>
          These prices were not checked against the price page, so check them before you rely on them.
        </strong>
      ) : (
        `Checked on ${table.verified_on}.`
      )}{" "}
      Source: <code>{table.source_url}</code>
    </p>
  );
}

function Comparison({ cost, table }: { cost: Cost; table: PriceTable }) {
  const controller = useController();
  const measure = useStore((s) => s.cost.measure);
  return (
    <>
      <div className="switches">
        <Switch
          label="Measure"
          options={MEASURES}
          selected={measure}
          onSelect={(next) => {
            controller.patchCost({ measure: next });
          }}
        />
        <Switch
          label="Prices"
          options={cost.price_tables}
          selected={table.id}
          onSelect={(id) => {
            controller.patchCost({ priceTable: id });
          }}
        />
      </div>
      <OperationBars cost={cost} table={table} />
      <PriceNote table={table} />
    </>
  );
}

/** Errors from this size up, in percent, are set apart in the table, so they are not read past. */
const LARGE_ERROR_PCT = 10;

/** A column that sets the predicted value of one measure beside the measured one. */
function pairColumn(
  key: string,
  header: string,
  pick: (r: Requests) => number,
  format: (v: number) => string,
): Column<CostOperation> {
  return {
    key,
    header,
    numeric: true,
    cell: (o) => {
      const [predicted, measured] = [pick(o.predicted), pick(o.measured)];
      const error = formatPredictionError(predicted, measured);
      const large = Math.abs(predictionError(predicted, measured) ?? 0) >= LARGE_ERROR_PCT;
      return (
        <>
          {format(predicted)} predicted
          <br />
          {format(measured)} measured
          <br />
          {large ? <strong>error {error}</strong> : `error ${error}`}
        </>
      );
    },
  };
}

function fewest({ minimum }: CostOperation) {
  if (!minimum) return NOT_AVAILABLE;
  return (
    <>
      {plural(minimum.class_a, "write")}
      <br />
      {plural(minimum.class_b, "read")}
    </>
  );
}

function operationColumns(table: PriceTable): Column<CostOperation>[] {
  return [
    {
      key: "label",
      header: "Operation",
      rowHeader: true,
      cell: (o) => (
        <>
          {o.label}
          <br />
          <small>
            {o.scenario}
            {o.tier ? `, ${o.tier} tier` : ""}
          </small>
        </>
      ),
    },
    pairColumn("a", "Writes and lists", (r) => r.class_a, formatCount),
    pairColumn("b", "Reads", (r) => r.class_b, formatCount),
    pairColumn("bytes", "Bytes written", (r) => r.bytes_written, formatBytes),
    pairColumn("dollars", "Request dollars", (r) => requestDollars(r, table), formatDollars),
    { key: "minimum", header: "Fewest possible requests", numeric: true, cell: fewest },
    {
      key: "payback",
      header: "Paid back after",
      numeric: true,
      cell: (o) => orNotAvailable(o.payback_reads, fullReads),
    },
  ];
}

function PredictionError({ cost }: { cost: Cost }) {
  const e = cost.prediction_error;
  if (!e) return null;
  const pct = (v: number | undefined) => orNotAvailable(v, (x) => formatPercent(x / 100));
  return (
    <p>
      The median error of the prediction over the {plural(cost.operations.length, "operation")} is{" "}
      {pct(e.class_a_median_abs_pct)} for writes and lists, {pct(e.class_b_median_abs_pct)} for reads and{" "}
      {pct(e.bytes_written_median_abs_pct)} for bytes written.
    </p>
  );
}

function EveryNumber({ cost, table }: { cost: Cost; table: PriceTable }) {
  return (
    <Section
      id="numbers"
      depth={3}
      title="Every number"
      lead="An error is how far the prediction was from the measurement: positive when the model predicted more. Errors of 10% or more are in bold."
    >
      <DataTable
        caption="All operations"
        columns={operationColumns(table)}
        rows={cost.operations}
        rowKey={(o) => o.id}
      />
      <PredictionError cost={cost} />
      <p className="source">
        Request dollars use the prices of {table.label} and leave out free allowances. The fewest possible
        requests are computed and not predicted. &quot;Paid back after&quot; counts full reads of the affected
        files, for the run as it was measured.
      </p>
    </Section>
  );
}

function CostSections({
  cost,
  table,
  benchmarks,
}: {
  cost: Cost;
  table: PriceTable;
  benchmarks: Benchmarks | null;
}) {
  return (
    <>
      <Section
        id="whatif"
        depth={2}
        title="When does a compaction pay for itself?"
        lead="A compaction costs requests once. After it, every query opens fewer files. Move the sliders to see when the saving overtakes the cost."
      >
        <WhatIfPanel cost={cost} table={table} benchmarks={benchmarks} />
      </Section>
      <EveryNumber cost={cost} table={table} />
    </>
  );
}

/** The benchmarks. A report without them has no such part. */
function Times() {
  const benchmarks = useStore((s) => activeData(s).benchmarks);
  const user = useStore(isUserReport);
  if (user && benchmarks.status === "missing") return null;
  return (
    <Section
      id="benchmarks"
      depth={4}
      title="How long it takes"
      lead="Each time stands beside a floor: the least the work can take, measured in the same run on the same files. For a rewrite that is a plain copy."
    >
      <PartGate resource={benchmarks} what="benchmark report">
        {(data) => <BenchmarksBody benchmarks={data} />}
      </PartGate>
    </Section>
  );
}

export default function CostView() {
  const resource = useStore((s) => activeData(s).cost);
  const benchmarks = useStore((s) => activeData(s).benchmarks);
  const user = useStore(isUserReport);
  const table = useStore(shownPrices);
  const cost = readyData(resource);
  const complete = table !== undefined && cost !== null && cost.operations.length > 0;
  const onlyBenchmarks = user && !cost && benchmarks.status === "ready";
  return (
    <>
      <section className="section section--1 view" aria-labelledby="view-title">
        <div className="site-wrap">
          <ViewHead
            title="What maintenance costs"
            lead="An object store bills each request. The cost model predicts the requests of an operation before it runs, and a counter in front of the store measures them."
          />
          {onlyBenchmarks ? null : (
            <ResourceGate resource={resource} what="cost report">
              {(data) =>
                complete ? (
                  <Comparison cost={data} table={table} />
                ) : (
                  <StatePanel kind="empty" title="The cost file has no measured operations">
                    <p>
                      It needs at least one operation and one price table before there is anything to compare.
                    </p>
                  </StatePanel>
                )
              }
            </ResourceGate>
          )}
        </div>
      </section>
      {complete ? <CostSections cost={cost} table={table} benchmarks={readyData(benchmarks)} /> : null}
      <Times />
    </>
  );
}
