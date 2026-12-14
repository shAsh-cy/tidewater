// View 5, the evidence strip shown above every view: a few numbers, each linked to its source file.
import { readyData, TOP_LEVEL_KINDS, type Dataset, type TopLevelKind } from "../data/dataset";
import { Tooltip } from "../design/components";
import { TideGauge, WaveDivider } from "../design/water";
import { formatDecimal, NOT_AVAILABLE } from "../format/format";
import type { Metric, Summary } from "../generated/report";
import { healthBrief, healthNote, healthValue } from "../hero/scale";
import { activeData, finalHealth, heroResource, isUserReport } from "../state/selectors";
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

const HEALTH_LABEL = "Table health, last frame";

/** The tile while the scenario is loading, or when there is none to read. */
function AbsentHealth({ loading }: { loading: boolean }) {
  return (
    <li className="strip__tile strip__tile--absent">
      <span className="strip__label">{HEALTH_LABEL}</span>
      <span className="strip__value strip__value--quiet">{loading ? "loading" : "unavailable"}</span>
      <span className="strip__source">{loading ? "source not read yet" : "no scenario to read"}</span>
    </li>
  );
}

interface HealthSourceProps {
  readonly name: string;
  /** Address of the scenario file, or null for a report the user opened or a file without a path. */
  readonly href: string | null;
  readonly file: string | undefined;
}

function HealthSource({ name, href, file }: HealthSourceProps) {
  if (href === null || file === undefined) {
    return (
      <span className="strip__source">
        <span className="strip__source-word">your report, </span>
        {name}
      </span>
    );
  }
  return (
    <a className="strip__source" href={href}>
      <span className="strip__source-word">source: </span>
      <SourceName file={file} />
    </a>
  );
}

/**
 * The table-health gauge: the share of bytes in well-sized files in the last frame of the
 * time-lapse scenario on screen, computed from that scenario file and linked to it.
 */
function HealthTile({ evidenceUrl }: { evidenceUrl: string | null }) {
  const resource = useStore(heroResource);
  const share = useStore(finalHealth);
  if (resource === undefined) return <AbsentHealth loading={evidenceUrl !== null} />;
  if (resource.status !== "ready") return <AbsentHealth loading={resource.status === "loading"} />;
  const scenario = resource.data;
  const told = `In the last frame of the ${scenario.name} time-lapse, ${healthValue(share)} ${healthNote(share, scenario.target_file_size_bytes)}.`;
  const linked = evidenceUrl !== null && resource.path !== undefined;
  return (
    <li className="strip__tile strip__tile--gauge">
      <TideGauge
        className="strip__gauge"
        fraction={share}
        label={HEALTH_LABEL}
        value={healthValue(share)}
        note={<Tooltip text={told}>{healthBrief(share)}</Tooltip>}
      />
      <HealthSource
        name={scenario.name}
        href={linked ? `${evidenceUrl}${resource.path}` : null}
        file={resource.path?.split("/").at(-1)}
      />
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
      <HealthTile evidenceUrl={evidenceUrl} />
    </ul>
  );
}

/** Holds the height of the strip while the summary loads, so the page does not jump when it arrives. */
function LoadingTiles({ evidenceUrl }: { evidenceUrl: string | null }) {
  return (
    <ul className="strip__tiles" aria-busy="true">
      {STRIP_METRICS.map(([id, label]) => (
        <li key={id} className="strip__tile strip__tile--absent">
          <span className="strip__label">{label}</span>
          <span className="strip__value strip__value--quiet">loading</span>
          <span className="strip__source">source not read yet</span>
        </li>
      ))}
      <HealthTile evidenceUrl={evidenceUrl} />
    </ul>
  );
}

function Message({ children }: { children: string }) {
  return <p className="strip__message">{children}</p>;
}

function StripTitle({ user }: { user: boolean }) {
  return (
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
  );
}

/** The tiles, their loading placeholders, or one line saying why there are no totals. */
function StripBody({ user, evidenceUrl }: { user: boolean; evidenceUrl: string | null }) {
  const summary = useStore((s) => activeData(s).summary);
  if (summary.status === "ready") return <Tiles summary={summary.data} evidenceUrl={evidenceUrl} />;
  if (summary.status === "loading") return <LoadingTiles evidenceUrl={evidenceUrl} />;
  if (summary.status === "error") {
    return <Message>{`The summary could not be read: ${summary.reason}`}</Message>;
  }
  return (
    <Message>
      {user
        ? "Your report has no summary document, so there are no totals to show for it."
        : "No evidence has been generated yet, so there are no numbers to show."}
    </Message>
  );
}

export function EvidenceStrip({ evidenceUrl }: { evidenceUrl: string }) {
  const user = useStore(isUserReport);
  return (
    <section
      className={user ? "strip strip--user" : "strip"}
      aria-label={user ? "Summary of your report" : "Evidence summary"}
    >
      <WaveDivider drift className="strip__wave" />
      <StripTitle user={user} />
      <StripBody user={user} evidenceUrl={user ? null : evidenceUrl} />
    </section>
  );
}
