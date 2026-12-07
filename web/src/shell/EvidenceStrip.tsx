// View 5, the evidence strip shown above every view: a few numbers, each linked to its source file.
import { readyData, TOP_LEVEL_KINDS, type Dataset, type TopLevelKind } from "../data/dataset";
import { Tooltip } from "../design/components";
import { formatDecimal, NOT_AVAILABLE } from "../format/format";
import type { Metric, Summary } from "../generated/report";
import { activeData } from "../state/selectors";
import { useStore } from "../state/store";
import { undetectedByDecision } from "../teeth/outcome";

/**
 * The metrics the strip shows, in order: id, label and unit. The strip uses these words in every
 * state, whatever label the summary carries, so a tile never changes its name when data arrives.
 */
export const STRIP_METRICS: readonly (readonly [string, string, string])[] = [
  ["seeds_explored", "Seeds explored", "seeds"],
  ["scenarios_run", "Scenarios run", "scenarios"],
  ["engines_tested", "Engines tested", "engines"],
  ["mutants_caught", "Injected bugs caught", "bugs"],
  ["compaction_vs_floor", "Rewrite time over the floor", "x floor"],
];

/** Units that need a sentence, shown as a tooltip on the unit. */
const UNIT_NOTES: Readonly<Record<string, string>> = {
  "x floor":
    "Median rewrite time divided by the floor. The floor is the time a plain copy of the same files took in the same run on the same machine.",
};

function metricValue(metric: Metric): string {
  if (metric.value === null) return NOT_AVAILABLE;
  const value = formatDecimal(metric.value);
  return typeof metric.of === "number" ? `${value} of ${formatDecimal(metric.of)}` : value;
}

function holdsNoRows(data: Dataset, kind: TopLevelKind): boolean {
  switch (kind) {
    case "matrix":
      return readyData(data.matrix)?.cells.length === 0;
    case "mutants":
      return readyData(data.mutants)?.mutants.length === 0;
    case "cost":
      return readyData(data.cost)?.operations.length === 0;
    case "benchmarks":
      return readyData(data.benchmarks)?.results.length === 0;
    default:
      return false;
  }
}

/**
 * Why the file a metric cites cannot back the number, or null when it can. A tile must not show a
 * count "from" a file whose own view says it failed to load, is absent or is empty.
 */
export function sourceProblem(data: Dataset, source: string): string | null {
  const kind = TOP_LEVEL_KINDS.find((k) => `${k}.json` === source);
  if (!kind) return null;
  const resource = data[kind];
  if (resource.status === "error") return `${source} could not be read`;
  if (resource.status === "missing") return `${source} has not been generated`;
  if (holdsNoRows(data, kind)) return `${source} holds no rows`;
  return null;
}

/**
 * The unit after a value. When the label already names it ("Seeds explored", "3,000 seeds") it is
 * marked as an echo, and the one-line rows of the phone layout leave it out.
 */
function Unit({ unit, label }: { unit: string; label: string }) {
  const note = UNIT_NOTES[unit];
  const echo = label.toLowerCase().includes(unit.toLowerCase());
  return (
    <span className={echo ? "strip__unit strip__unit--echo" : "strip__unit"}>
      {note ? <Tooltip text={note}>{unit}</Tooltip> : unit}
    </span>
  );
}

/** The file name with its extension apart, so the one-line rows of the phone layout can leave ".json" out. */
function SourceName({ file }: { file: string }) {
  const dot = file.lastIndexOf(".");
  if (dot <= 0) return file;
  return (
    <>
      {file.slice(0, dot)}
      <span className="strip__source-ext">{file.slice(dot)}</span>
    </>
  );
}

interface TileProps {
  readonly label: string;
  readonly unit: string;
  readonly metric: Metric | undefined;
  /** Null when the numbers come from a report the user opened. */
  readonly evidenceUrl: string | null;
  readonly problem: string | null;
  /** A short clause after the unit, for example "6 undetected by decision". */
  readonly aside?: string | null;
}

function Tile({ label, unit, metric, evidenceUrl, problem, aside }: TileProps) {
  if (!metric) {
    return (
      <li className="strip__tile strip__tile--absent">
        <span className="strip__label">{label}</span>
        <span className="strip__value">{NOT_AVAILABLE}</span>
        <span className="strip__source">not in the summary</span>
      </li>
    );
  }
  if (problem !== null) {
    return (
      <li className="strip__tile strip__tile--absent">
        <span className="strip__label">{label}</span>
        <span className="strip__value strip__value--quiet">unavailable</span>
        <span className="strip__source">{problem}</span>
      </li>
    );
  }
  return (
    <li className="strip__tile">
      <span className="strip__label">{label}</span>
      <span className="strip__value">
        {metricValue(metric)} <Unit unit={unit} label={label} />
        {aside ? <span className="strip__aside">{aside}</span> : null}
      </span>
      {evidenceUrl === null ? (
        <span className="strip__source">
          <span className="strip__source-word">your report, </span>
          <SourceName file={metric.source} />
        </span>
      ) : (
        <a className="strip__source" href={`${evidenceUrl}${metric.source}`}>
          <span className="strip__source-word">source: </span>
          <SourceName file={metric.source} />
        </a>
      )}
    </li>
  );
}

function Tiles({ summary, evidenceUrl }: { summary: Summary; evidenceUrl: string | null }) {
  const data = useStore(activeData);
  // The gap between the two numbers of the injected-bug tile is not a list of misses: the rows
  // left undetected by a recorded decision are counted from the table itself.
  const byDecision = undetectedByDecision(readyData(data.mutants)?.mutants ?? []);
  const decided = byDecision > 0 ? `${formatDecimal(byDecision)} undetected by decision` : null;
  return (
    <ul className="strip__tiles">
      {STRIP_METRICS.map(([id, label, unit]) => {
        const metric = summary.metrics.find((m) => m.id === id);
        // A dropped summary stands on its own: the report need not carry the files it cites.
        const problem = metric && evidenceUrl !== null ? sourceProblem(data, metric.source) : null;
        return (
          <Tile
            key={id}
            label={label}
            unit={unit}
            metric={metric}
            evidenceUrl={evidenceUrl}
            problem={problem}
            aside={id === "mutants_caught" && problem === null ? decided : null}
          />
        );
      })}
    </ul>
  );
}

/** Holds the height of the strip while the summary loads, so the page does not jump when it arrives. */
function LoadingTiles() {
  return (
    <ul className="strip__tiles" aria-busy="true">
      {STRIP_METRICS.map(([id, label]) => (
        <li key={id} className="strip__tile strip__tile--absent">
          <span className="strip__label">{label}</span>
          <span className="strip__value strip__value--quiet">loading</span>
          <span className="strip__source">source not read yet</span>
        </li>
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
    <section
      className={user ? "strip strip--user" : "strip"}
      aria-label={user ? "Summary of your report" : "Evidence summary"}
    >
      <h2 className="strip__title">
        {user ? (
          <Tooltip text="These numbers are read from the report you opened, not from the published evidence.">
            Your report
          </Tooltip>
        ) : (
          <Tooltip text="Every number here is read from a generated file. Nothing is typed in by hand.">
            Evidence
          </Tooltip>
        )}
      </h2>
      {summary.status === "ready" ? (
        <Tiles summary={summary.data} evidenceUrl={user ? null : evidenceUrl} />
      ) : null}
      {summary.status === "loading" ? <LoadingTiles /> : null}
      {summary.status === "error" ? (
        <Message>{`The summary could not be read: ${summary.reason}`}</Message>
      ) : null}
      {summary.status === "missing" ? (
        <Message>
          {user
            ? "Your report has no summary document, so there are no totals to show for it."
            : "No evidence has been generated yet, so there are no numbers to show."}
        </Message>
      ) : null}
    </section>
  );
}
