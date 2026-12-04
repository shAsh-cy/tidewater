// View 5, the evidence strip shown above every view: a few numbers, each linked to its source file.
import { Tooltip } from "../design/components";
import { formatDecimal, NOT_AVAILABLE } from "../format/format";
import type { Metric, Summary } from "../generated/report";
import { activeData } from "../state/selectors";
import { useStore } from "../state/store";

/** The metrics the strip shows, in order, with the label used while the value is not available. */
export const STRIP_METRICS: readonly (readonly [string, string])[] = [
  ["seeds_explored", "Seeds explored"],
  ["scenarios_run", "Scenarios run"],
  ["engines_tested", "Engines tested"],
  ["mutants_caught", "Mutants caught"],
  ["compaction_vs_floor", "Compaction time against floor"],
];

function metricValue(metric: Metric): string {
  if (metric.value === null) return NOT_AVAILABLE;
  const value = formatDecimal(metric.value);
  return typeof metric.of === "number" ? `${value} of ${formatDecimal(metric.of)}` : value;
}

function Tile({
  label,
  metric,
  evidenceUrl,
}: {
  label: string;
  metric: Metric | undefined;
  evidenceUrl: string | null;
}) {
  if (!metric) {
    return (
      <li className="strip__tile strip__tile--absent">
        <span className="strip__label">{label}</span>
        <span className="strip__value">{NOT_AVAILABLE}</span>
        <span className="strip__source">not in the summary</span>
      </li>
    );
  }
  return (
    <li className="strip__tile">
      <span className="strip__label">{metric.label}</span>
      <span className="strip__value">
        {metricValue(metric)} <span className="strip__unit">{metric.unit}</span>
      </span>
      {evidenceUrl === null ? (
        <span className="strip__source">from {metric.source}</span>
      ) : (
        <a className="strip__source" href={`${evidenceUrl}${metric.source}`}>
          source: {metric.source}
        </a>
      )}
    </li>
  );
}

function Tiles({ summary, evidenceUrl }: { summary: Summary; evidenceUrl: string | null }) {
  return (
    <ul className="strip__tiles">
      {STRIP_METRICS.map(([id, label]) => (
        <Tile
          key={id}
          label={label}
          metric={summary.metrics.find((m) => m.id === id)}
          evidenceUrl={evidenceUrl}
        />
      ))}
    </ul>
  );
}

function Message({ children }: { children: string }) {
  return <p className="strip__message">{children}</p>;
}

export function EvidenceStrip({ evidenceUrl }: { evidenceUrl: string }) {
  const summary = useStore((s) => activeData(s).summary);
  const user = useStore((s) => s.user !== null);
  return (
    <section className="strip" aria-label="Evidence summary">
      <h2 className="strip__title">
        <Tooltip text="Every number here is read from a generated file. Nothing is typed in by hand.">
          Evidence
        </Tooltip>
      </h2>
      {summary.status === "ready" ? (
        <Tiles summary={summary.data} evidenceUrl={user ? null : evidenceUrl} />
      ) : null}
      {summary.status === "loading" ? <Message>Loading the evidence summary</Message> : null}
      {summary.status === "error" ? (
        <Message>{`The summary could not be read: ${summary.reason}`}</Message>
      ) : null}
      {summary.status === "missing" ? (
        <Message>
          {user
            ? "Your report has no summary document."
            : "No evidence has been generated yet, so there are no numbers to show."}
        </Message>
      ) : null}
    </section>
  );
}
