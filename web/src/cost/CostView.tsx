// View 3, cost: predicted against measured requests, bytes and dollars per operation, and what-if.
import { useController } from "../app/controller";
import { readyData } from "../data/dataset";
import {
  Badge,
  DataTable,
  panelId,
  StatePanel,
  tabId,
  Tabs,
  type Column,
  type TabItem,
} from "../design/components";
import {
  formatBytes,
  formatCount,
  formatDelta,
  formatDollars,
  formatPercent,
  NOT_AVAILABLE,
  orNotAvailable,
} from "../format/format";
import type { Cost, CostOperation, PriceTable, Requests } from "../generated/report";
import { ResourceGate } from "../shell/ResourceGate";
import { activeData } from "../state/selectors";
import { useStore, type CostMeasure } from "../state/store";
import { BenchmarksSection } from "./Benchmarks";
import { measureValue, requestDollars } from "./model";
import { WhatIfPanel } from "./WhatIfPanel";

const MEASURES: readonly TabItem<CostMeasure>[] = [
  { id: "class_a", label: "Class A requests" },
  { id: "class_b", label: "Class B requests" },
  { id: "bytes_written", label: "Bytes written" },
  { id: "dollars", label: "Request dollars" },
];

const FORMATTERS: Readonly<Record<CostMeasure, (value: number) => string>> = {
  class_a: (v) => `${formatCount(v)} requests`,
  class_b: (v) => `${formatCount(v)} requests`,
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
        {format(measured)} measured ({formatDelta(predicted, measured)})
      </span>
    </span>
  );
}

function operationColumns(table: PriceTable): Column<CostOperation>[] {
  const pair = (pick: (r: Requests) => number, format: (v: number) => string) => (o: CostOperation) => (
    <Pair predicted={pick(o.predicted)} measured={pick(o.measured)} format={format} />
  );
  return [
    { key: "label", header: "Operation", rowHeader: true, cell: (o) => o.label },
    { key: "scenario", header: "Scenario", cell: (o) => `${o.scenario}${o.tier ? `, ${o.tier} tier` : ""}` },
    { key: "a", header: "Class A requests", numeric: true, cell: pair((r) => r.class_a, formatCount) },
    { key: "b", header: "Class B requests", numeric: true, cell: pair((r) => r.class_b, formatCount) },
    { key: "bytes", header: "Bytes written", numeric: true, cell: pair((r) => r.bytes_written, formatBytes) },
    {
      key: "dollars",
      header: `Request dollars (${table.id})`,
      numeric: true,
      cell: pair((r) => requestDollars(r, table), formatDollars),
    },
    {
      key: "minimum",
      header: "Computed minimum requests",
      numeric: true,
      cell: (o) =>
        o.minimum
          ? `${formatCount(o.minimum.class_a)} A, ${formatCount(o.minimum.class_b)} B`
          : NOT_AVAILABLE,
    },
    {
      key: "payback",
      header: "Payback",
      numeric: true,
      cell: (o) => orNotAvailable(o.payback_reads, (v) => `${formatCount(v)} reads`),
    },
  ];
}

function PriceNote({ table }: { table: PriceTable }) {
  return (
    <div className="cost__price">
      <p>
        {table.label}: ${table.class_a_per_million} per million Class A requests, ${table.class_b_per_million}{" "}
        per million Class B requests, ${table.storage_per_gb_month} per GB-month stored. Source:{" "}
        <code>{table.source_url}</code>, checked on {table.verified_on}.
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
      Median absolute prediction error: Class A {pct(e.class_a_median_abs_pct)}, Class B{" "}
      {pct(e.class_b_median_abs_pct)}, bytes written {pct(e.bytes_written_median_abs_pct)}.
    </p>
  );
}

function CostReady({ cost }: { cost: Cost }) {
  const controller = useController();
  const state = useStore((s) => s.cost);
  const table = cost.price_tables.find((t) => t.id === state.priceTable) ?? cost.price_tables[0];
  if (!table || cost.operations.length === 0) {
    return (
      <StatePanel kind="empty" title="The cost file has no measured operations">
        <p>It needs at least one operation and one price table before there is anything to compare.</p>
      </StatePanel>
    );
  }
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
        <section aria-labelledby="cost-compare-title">
          <h3 id="cost-compare-title">Predicted against measured, per operation</h3>
          <Tabs
            label="Measure"
            idPrefix="measure"
            size="sm"
            tabs={MEASURES}
            selected={state.measure}
            onSelect={(measure) => {
              controller.patchCost({ measure });
            }}
          />
          <div
            role="tabpanel"
            id={panelId("measure", state.measure)}
            aria-labelledby={tabId("measure", state.measure)}
          >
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
            <OperationBars cost={cost} table={table} measure={state.measure} />
          </div>
          <PredictionError cost={cost} />
          <DataTable
            caption="All measures per operation. Request dollars exclude free allowances."
            columns={operationColumns(table)}
            rows={cost.operations}
            rowKey={(o) => o.id}
          />
        </section>
        <section aria-labelledby="whatif-title">
          <h3 id="whatif-title">What if: when does a compaction pay for itself?</h3>
          <WhatIfPanel cost={cost} table={table} />
        </section>
      </div>
    </>
  );
}

export default function CostView() {
  const cost = useStore((s) => activeData(s).cost);
  const benchmarks = useStore((s) => readyData(activeData(s).benchmarks));
  const benchmarksOnly = useStore((s) => s.user !== null) && cost.status !== "ready" && benchmarks !== null;
  return (
    <section className="cost" aria-labelledby="cost-title">
      <h2 id="cost-title">Cost</h2>
      <p className="tw-lede">
        Object-store requests, bytes and dollars for each maintenance operation: what the cost model predicted
        and what the metering store counted.
      </p>
      {benchmarksOnly ? null : (
        <ResourceGate resource={cost} what="cost report">
          {(data) => <CostReady cost={data} />}
        </ResourceGate>
      )}
      {benchmarks ? <BenchmarksSection benchmarks={benchmarks} /> : null}
    </section>
  );
}
