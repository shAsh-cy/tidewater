// View 3, cost: predicted against measured requests, bytes and dollars per operation, and what-if.
import { useController } from "../app/controller";
import { readyData } from "../data/dataset";
import {
  Badge,
  DataTable,
  panelId,
  Lede,
  StatePanel,
  tabId,
  Tabs,
  type Column,
  type TabItem,
} from "../design/components";
import {
  formatBytes,
  formatCount,
  formatPredictionError,
  formatDollars,
  formatPercent,
  predictionError,
  NOT_AVAILABLE,
  orNotAvailable,
  plural,
} from "../format/format";
import type { Benchmarks, Cost, CostOperation, PriceTable, Requests } from "../generated/report";
import { ResourceGate, SectionStatus } from "../shell/ResourceGate";
import { activeData, isUserReport } from "../state/selectors";
import { useStore, type CostMeasure } from "../state/store";
import { BENCHMARKS_INTRO, BenchmarksBody } from "./Benchmarks";
import { fullReads, measureValue, requestDollars } from "./model";
import { WhatIfPanel } from "./WhatIfPanel";

const MEASURES: readonly TabItem<CostMeasure>[] = [
  { id: "class_a", label: "Class A" },
  { id: "class_b", label: "Class B" },
  { id: "bytes_written", label: "Bytes written" },
  { id: "dollars", label: "Dollars" },
];

const FORMATTERS: Readonly<Record<CostMeasure, (value: number) => string>> = {
  class_a: (v) => plural(v, "request"),
  class_b: (v) => plural(v, "request"),
  bytes_written: formatBytes,
  dollars: formatDollars,
};

function Bar({
  kind,
  value,
  max,
  text,
}: {
  kind: "predicted" | "measured";
  value: number;
  max: number;
  text: string;
}) {
  const width = max > 0 ? (value / max) * 100 : 0;
  return (
    <div className="bars__row">
      <span className="bars__kind">{kind}</span>
      <svg className="bars__bar" viewBox="0 0 100 10" preserveAspectRatio="none" aria-hidden="true">
        <rect className="bars__track" width="100" height="10" />
        <rect className={`bars__fill bars__fill--${kind}`} width={width} height="10" />
      </svg>
      <span className="bars__value">{text}</span>
    </div>
  );
}

function OperationBars({ cost, table, measure }: { cost: Cost; table: PriceTable; measure: CostMeasure }) {
  const value = (requests: Requests) => measureValue(requests, measure, table);
  const max = Math.max(0, ...cost.operations.flatMap((o) => [value(o.predicted), value(o.measured)]));
  const format = FORMATTERS[measure];
  return (
    <ul className="bars">
      {cost.operations.map((o) => (
        <li key={o.id}>
          <p className="bars__label">
            {o.label} <span className="tw-muted">({o.scenario})</span>
          </p>
          <Bar kind="predicted" value={value(o.predicted)} max={max} text={format(value(o.predicted))} />
          <Bar kind="measured" value={value(o.measured)} max={max} text={format(value(o.measured))} />
        </li>
      ))}
    </ul>
  );
}

function Pair({
  predicted,
  measured,
  format,
}: {
  predicted: number;
  measured: number;
  format: (v: number) => string;
}) {
  return (
    <span className="cost__pair">
      <span>{format(predicted)} predicted</span>
      <span>
        {format(measured)} measured (error{" "}
        <span className={largeError(predicted, measured) ? "cost__error cost__error--large" : "cost__error"}>
          {formatPredictionError(predicted, measured)}
        </span>
        )
      </span>
    </span>
  );
}

/** Errors from this size up, in percent, are set apart in the table, so they are not read past. */
const LARGE_ERROR_PCT = 10;

function largeError(predicted: number, measured: number): boolean {
  const pct = predictionError(predicted, measured);
  return pct !== null && Math.abs(pct) >= LARGE_ERROR_PCT;
}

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
    detail: true,
    cell: (o) => <Pair predicted={pick(o.predicted)} measured={pick(o.measured)} format={format} />,
  };
}

function minimumCell(o: CostOperation) {
  if (!o.minimum) return NOT_AVAILABLE;
  return (
    <span className="cost__minimum">
      <span>{formatCount(o.minimum.class_a)} Class A</span>
      <span>{formatCount(o.minimum.class_b)} Class B</span>
    </span>
  );
}

function operationColumns(table: PriceTable): Column<CostOperation>[] {
  return [
    { key: "label", header: "Operation", rowHeader: true, cell: (o) => o.label },
    {
      key: "scenario",
      header: "Scenario",
      detail: true,
      cell: (o) => `${o.scenario}${o.tier ? `, ${o.tier} tier` : ""}`,
    },
    pairColumn("a", "Class A requests", (r) => r.class_a, formatCount),
    pairColumn("b", "Class B requests", (r) => r.class_b, formatCount),
    pairColumn("bytes", "Bytes written", (r) => r.bytes_written, formatBytes),
    // Request dollars stay on the row itself; the other measures fold into its details.
    {
      ...pairColumn("dollars", "Request dollars", (r) => requestDollars(r, table), formatDollars),
      detail: false,
    },
    { key: "minimum", header: "Computed minimum requests", numeric: true, detail: true, cell: minimumCell },
    {
      key: "payback",
      header: "Payback, as measured",
      numeric: true,
      cell: (o) => orNotAvailable(o.payback_reads, fullReads),
    },
  ];
}

function PriceNote({ table }: { table: PriceTable }) {
  return (
    <div className="cost__price">
      <p>
        {table.label}: {formatDollars(table.class_a_per_million)} per million Class A requests,{" "}
        {formatDollars(table.class_b_per_million)} per million Class B requests,{" "}
        {formatDollars(table.storage_per_gb_month)} per GB-month stored (the provider's billing unit, decimal
        gigabytes). Source: <code>{table.source_url}</code>, checked on {table.verified_on}.
      </p>
      {table.verify_before_use ? (
        <Badge tone="warning" icon="alert">
          Prices not verified against the source page; check before relying on dollar figures
        </Badge>
      ) : null}
    </div>
  );
}

function PredictionError({ cost }: { cost: Cost }) {
  const e = cost.prediction_error;
  if (!e) return null;
  const pct = (v: number | undefined) => orNotAvailable(v, (x) => formatPercent(x / 100));
  return (
    <p className="tw-muted">
      Median absolute prediction error over the {plural(cost.operations.length, "operation")} below, as
      published in the report: Class A {pct(e.class_a_median_abs_pct)}, Class B{" "}
      {pct(e.class_b_median_abs_pct)}, bytes written {pct(e.bytes_written_median_abs_pct)}.
    </p>
  );
}

const TABLE_CAPTION_REST =
  "The computed minimum is the fewest requests the operation could send, a lower bound and not a prediction. Prediction error is 100 x (predicted - measured) / measured, the definition the report uses for its medians: positive when the model predicted more than was measured. An error of 10% or more is set in bold. Payback is the figure from the report: full reads of the affected files until the measured rewrite has paid for itself in request cost.";

/** The bars of one measure, chosen by its own tabs, with the legend of the two series. */
function MeasureBars({ cost, table }: { cost: Cost; table: PriceTable }) {
  const controller = useController();
  const measure = useStore((s) => s.cost.measure);
  return (
    <>
      <Tabs
        label="Measure"
        idPrefix="measure"
        size="sm"
        tabs={MEASURES}
        selected={measure}
        onSelect={(next) => {
          controller.patchCost({ measure: next });
        }}
      />
      <div role="tabpanel" id={panelId("measure", measure)} aria-labelledby={tabId("measure", measure)}>
        <ul className="bars__legend">
          <li>
            <span className="bars__key bars__key--predicted" aria-hidden="true" />
            predicted by the cost model
          </li>
          <li>
            <span className="bars__key bars__key--measured" aria-hidden="true" />
            measured by the metering store
          </li>
        </ul>
        <OperationBars cost={cost} table={table} measure={measure} />
      </div>
    </>
  );
}

function Comparison({ cost, table }: { cost: Cost; table: PriceTable }) {
  return (
    <section aria-labelledby="cost-compare-title">
      <h3 id="cost-compare-title">Predicted against measured, per operation</h3>
      <MeasureBars cost={cost} table={table} />
      {/* The short introduction of the phone layout leaves the request classes to this line. */}
      <p className="tw-muted cost__classes">
        Class A: PUT, COPY, multipart and LIST requests. Class B: GET and HEAD requests.
      </p>
      <PredictionError cost={cost} />
      <DataTable
        caption={`All measures per operation. Request dollars use the ${table.label} prices and exclude free allowances. ${TABLE_CAPTION_REST}`}
        columns={operationColumns(table)}
        rows={cost.operations}
        rowKey={(o) => o.id}
      />
    </section>
  );
}

function NoOperations() {
  return (
    <StatePanel kind="empty" title="The cost file has no measured operations">
      <p>It needs at least one operation and one price table before there is anything to compare.</p>
      <p>
        Run <code>make report</code> after the cost runs have finished, then rebuild the site.
      </p>
    </StatePanel>
  );
}

function CostReady({ cost, benchmarks }: { cost: Cost; benchmarks: Benchmarks | null }) {
  const controller = useController();
  const chosen = useStore((s) => s.cost.priceTable);
  const table = cost.price_tables.find((t) => t.id === chosen) ?? cost.price_tables[0];
  if (!table || cost.operations.length === 0) return <NoOperations />;
  return (
    <>
      <Tabs
        label="Price table"
        idPrefix="price"
        size="sm"
        tabs={cost.price_tables.map((t) => ({ id: t.id, label: t.label }))}
        selected={table.id}
        onSelect={(id) => {
          controller.patchCost({ priceTable: id });
        }}
      />
      <div
        role="tabpanel"
        id={panelId("price", table.id)}
        aria-labelledby={tabId("price", table.id)}
        className="cost__body"
      >
        <PriceNote table={table} />
        <Comparison cost={cost} table={table} />
        <section aria-labelledby="whatif-title">
          <h3 id="whatif-title">What if: when does a compaction pay for itself?</h3>
          <WhatIfPanel cost={cost} table={table} benchmarks={benchmarks} />
        </section>
      </div>
    </>
  );
}

export default function CostView() {
  const cost = useStore((s) => activeData(s).cost);
  const benchmarks = useStore((s) => activeData(s).benchmarks);
  const benchmarksOnly = useStore(isUserReport) && cost.status !== "ready" && benchmarks.status === "ready";
  return (
    <section className="cost" aria-labelledby="cost-title">
      <h2 id="cost-title">Cost</h2>
      <Lede short="Requests, bytes and dollars per operation, predicted and measured.">
        Object-store requests, bytes and dollars for each maintenance operation: what the cost model predicted
        and what the metering store counted. Stores bill requests in two classes. Class A is PUT, COPY,
        multipart and LIST requests; Class B is GET and HEAD requests.
      </Lede>
      {benchmarksOnly ? null : (
        <ResourceGate resource={cost} what="cost report">
          {(data) => <CostReady cost={data} benchmarks={readyData(benchmarks)} />}
        </ResourceGate>
      )}
      <SectionStatus
        resource={benchmarks}
        id="bench-title"
        title="Benchmarks"
        what="benchmark report"
        intro={BENCHMARKS_INTRO}
        className="bench"
      >
        {(data) => <BenchmarksBody benchmarks={data} />}
      </SectionStatus>
    </section>
  );
}
