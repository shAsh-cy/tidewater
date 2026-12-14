// View 4, injected bugs (view id "teeth"): each injected bug and how often the harness caught it.
// The soak run is shown underneath.
import { Badge, DataTable, Lede, StatePanel, type Column } from "../design/components";
import type { IconName } from "../design/icons";
import { WaveDivider } from "../design/water";
import {
  formatCount,
  formatDecimal,
  formatDuration,
  formatFixed,
  NOT_AVAILABLE,
  orNotAvailable,
  plural,
} from "../format/format";
import { INVARIANT_IDS, invariantIds, invariantLabel } from "../format/invariants";
import { noWidow, plainText } from "../format/prose";
import type { InvariantId, Mutant, Mutants, Soak } from "../generated/report";
import { ResourceGate, SectionStatus } from "../shell/ResourceGate";
import { activeData, isUserReport } from "../state/selectors";
import { useStore } from "../state/store";
import { controlReading, controlRows, workText, type Control, type ControlRow } from "./control";
import { outcome, type Outcome } from "./outcome";

/** Rows are listed in this order at every width; the caption of the table says so. */
const OUTCOME_ORDER: readonly Outcome[] = ["missed", "detected", "by_decision", "not_applicable"];

const DETECTION_TONES = {
  missed: "critical",
  by_decision: "neutral",
  detected: "good",
} as const;

/**
 * One segment per search. With the per-search results of the report the segments are in seed
 * order; without them the counts are laid out as detected, other, then nothing found.
 */
function searchMarks(mutant: Mutant): readonly string[] {
  const results = mutant.results;
  if (results && results.length > 0) {
    return [...results].sort((a, b) => a.seed - b.seed).map((result) => result.counted);
  }
  const other = mutant.other ?? 0;
  const clean = Math.max(0, mutant.searches - mutant.detected - other);
  return [
    ...Array.from({ length: mutant.detected }, () => "detected"),
    ...Array.from({ length: other }, () => "other"),
    ...Array.from({ length: clean }, () => "clean"),
  ];
}

function SearchMarks({ mutant }: { mutant: Mutant }) {
  const marks = searchMarks(mutant);
  if (marks.length === 0) return null;
  return (
    <svg
      className="teeth__marks"
      viewBox={`0 0 ${marks.length * 5} 6`}
      preserveAspectRatio="none"
      aria-hidden="true"
    >
      {marks.map((counted, i) => (
        <rect key={i} className={`teeth__mark teeth__mark--${counted}`} x={i * 5} width="4" height="6" />
      ))}
    </svg>
  );
}

function Detected({ mutant }: { mutant: Mutant }) {
  const kind = outcome(mutant);
  if (kind === "not_applicable") return <Badge tone="neutral">not applicable</Badge>;
  const tone = DETECTION_TONES[kind];
  return (
    <span className="teeth__detection">
      <Badge tone={tone}>
        {formatCount(mutant.detected)} of {plural(mutant.searches, "search", "searches")}
        {kind === "by_decision" ? ", by decision" : ""}
      </Badge>
      <SearchMarks mutant={mutant} />
    </span>
  );
}

/**
 * Why an expected invariant is listed under other violations. A detection is an expected invariant
 * at a maintenance step, so an expected one counted here fired at some other step. When only some
 * of the listed ids are expected ones, they are named.
 */
function expectedNote(fired: readonly InvariantId[], expected: readonly InvariantId[]): string {
  if (expected.length === 0) return "";
  if (expected.length === fired.length) return ", expected, but fired outside a maintenance step";
  const verb = expected.length === 1 ? "is" : "are";
  return `: ${invariantIds(expected)} ${verb} expected, but fired outside a maintenance step`;
}

/** Violations that are not detections. They are shown next to the detections and never added to them. */
function Other({ mutant }: { mutant: Mutant }) {
  if (mutant.status === "not_applicable" || mutant.other === undefined) return NOT_AVAILABLE;
  if (mutant.other === 0) {
    return <span className="teeth__nowrap">0 of {plural(mutant.searches, "search", "searches")}</span>;
  }
  const fired = mutant.other_fired ?? [];
  // A detection is an expected invariant at a maintenance step, so an expected invariant counted
  // here fired at some other step.
  const expectedElsewhere = fired.filter((id) => mutant.expected.includes(id));
  return (
    <>
      <span className="teeth__nowrap">
        {formatCount(mutant.other)} of {plural(mutant.searches, "search", "searches")}
      </span>
      {fired.length > 0 ? (
        <span className="teeth__other-fired">
          {invariantIds(fired)}
          {expectedNote(fired, expectedElsewhere)}
        </span>
      ) : null}
    </>
  );
}

function requiredText(mutant: Mutant): string {
  if (mutant.status === "not_applicable" || mutant.required === undefined) return NOT_AVAILABLE;
  return mutant.required === 0
    ? "none, by decision"
    : `at least ${plural(mutant.required, "search", "searches")}`;
}

/** The line under a row: its recorded decision, or that an undetected row has none. */
function decisionNote(mutant: Mutant) {
  const kind = outcome(mutant);
  if (!mutant.decision && (kind === "detected" || kind === "not_applicable")) return null;
  if (!mutant.decision) return <p className="teeth__decision">Decision: none recorded.</p>;
  const text = plainText(mutant.decision);
  // The first sentence is the reason, in the row. The whole text folds, so a screen of the table
  // shows rows and not paragraphs.
  const lead = /^.*?[.!?](?=\s|$)/.exec(text)?.[0] ?? text;
  return (
    <div className="teeth__decision">
      <p className="teeth__decision-lead">
        <strong>Why:</strong> {lead}
      </p>
      {lead.length < text.length ? (
        <details className="teeth__decision-fold">
          <summary>The rest of the decision</summary>
          <p>{text.slice(lead.length).trim()}</p>
        </details>
      ) : null}
    </div>
  );
}

const COLUMNS: readonly Column<Mutant>[] = [
  { key: "id", header: "Bug", rowHeader: true, cell: (m) => m.id },
  {
    key: "mistake",
    header: "Injected mistake",
    cell: (m) => (
      <>
        <span className="teeth__mistake">{noWidow(m.mistake)}</span>
        <code className="teeth__name">{m.name}</code>
      </>
    ),
  },
  { key: "detected", header: "Detected", cell: (m) => <Detected mutant={m} /> },
  { key: "other", header: "Other violations", cell: (m) => <Other mutant={m} /> },
  {
    key: "required",
    header: "Detections required",
    detail: true,
    cell: (m) => <span className="teeth__nowrap">{requiredText(m)}</span>,
  },
  {
    key: "steps",
    header: "Median steps to detection",
    numeric: true,
    detail: true,
    cell: (m) => orNotAvailable(m.median_steps_to_detect, (v) => `${formatDecimal(v)} steps`),
  },
  {
    key: "seconds",
    header: "Median time to detection",
    numeric: true,
    detail: true,
    cell: (m) => orNotAvailable(m.median_seconds_to_detect, (v) => `${formatFixed(v)} s`),
  },
  {
    key: "fired",
    header: "Fired in detecting searches",
    detail: true,
    cell: (m) => invariantIds(m.fired),
  },
  { key: "expected", header: "Expected to fire", detail: true, cell: (m) => invariantIds(m.expected) },
];

/** Every invariant id the table uses, with its name, so the cells can carry ids alone. */
function InvariantKey({ mutants }: { mutants: readonly Mutant[] }) {
  const used = new Set(mutants.flatMap((m) => [...m.fired, ...m.expected, ...(m.other_fired ?? [])]));
  const ids = INVARIANT_IDS.filter((id) => used.has(id));
  if (ids.length === 0) return null;
  return (
    <p className="teeth__reading">
      Invariants: {ids.map((id) => invariantLabel(id).replace(" (", ": ").replace(/\)$/, "")).join("; ")}.
    </p>
  );
}

/** What the strip under a count shows, when the report lists every search. */
function MarksKey() {
  return (
    <p className="teeth__marks-key">
      Strip under a count, one segment per search:
      <span className="teeth__swatch teeth__swatch--detected" /> detected
      <span className="teeth__swatch teeth__swatch--other" /> other violation
      <span className="teeth__swatch teeth__swatch--clean" /> nothing found
    </p>
  );
}

/** No finished run and no work are not findings: each has its own icon, and neither is the alert. */
const WORK_ICONS: Readonly<Record<ControlRow["state"], IconName>> = {
  worked: "check",
  idle: "empty",
  not_run: "skipped",
};

const WORK_COLUMNS: readonly Column<ControlRow>[] = [
  { key: "op", header: "Maintenance operation", rowHeader: true, cell: (row) => row.name },
  {
    key: "runs",
    header: "Finished runs",
    numeric: true,
    cell: (row) => (row.state === "not_run" ? "none" : plural(row.runs, "run")),
  },
  {
    key: "work",
    header: "Runs that had work",
    numeric: true,
    // A row that shows nothing is marked by an icon and words, not by colour alone.
    cell: (row) =>
      row.state === "worked" ? (
        workText(row)
      ) : (
        <Badge tone="warning" icon={WORK_ICONS[row.state]}>
          {workText(row)}
        </Badge>
      ),
  },
];

/** The same searches with no bug injected: they must stay clean and must do real maintenance. */
function ControlSection({ control }: { control: Control }) {
  return (
    <section className="teeth__control" aria-labelledby="control-title">
      <WaveDivider />
      <h3 id="control-title">Control searches</h3>
      <p className="tw-muted">{controlReading(control).join(" ")}</p>
      <DataTable
        caption="Maintenance in the control searches"
        columns={WORK_COLUMNS}
        rows={controlRows(control)}
        rowKey={(row) => row.op}
        rowClass={(row) => `teeth__work--${row.state}`}
      />
    </section>
  );
}

/** The counts the sentences above the table state, each counted from the rows. */
function tally(mutants: Mutants) {
  const rows = mutants.mutants;
  const count = (kind: Outcome) => rows.filter((m) => outcome(m) === kind).length;
  const ranRows = rows.filter((m) => m.status === "ran");
  return {
    missed: count("missed"),
    byDecision: count("by_decision"),
    notApplicable: count("not_applicable"),
    ran: rows.length - count("not_applicable"),
    // A row detected in fewer searches than required is a miss in the list and is still detected
    // in at least one search, which is what the first sentence counts.
    detectedOnce: ranRows.filter((m) => m.detected > 0).length,
    sameSearches: ranRows.every((m) => m.searches === mutants.searches_per_mutant),
    withOther: rows.filter((m) => (m.other ?? 0) > 0).length,
  };
}

type Tally = ReturnType<typeof tally>;

function MutantsSummary({ mutants, counts }: { mutants: Mutants; counts: Tally }) {
  const searches = formatCount(mutants.searches_per_mutant);
  return (
    <>
      <p className="teeth__summary">
        <strong>
          {formatCount(counts.detectedOnce)} of {formatCount(counts.ran)}
        </strong>{" "}
        injected bugs that ran were detected in at least one search.{" "}
        {counts.sameSearches
          ? `Each ran ${searches} independent searches`
          : `Each was set to run ${searches} independent searches, and the rows give the number each ran,`}{" "}
        with a budget of {formatCount(mutants.budget_steps)} steps.
      </p>
      <ul className="teeth__counts" aria-label="Rows by outcome">
        <li>{plural(counts.missed, "miss", "misses")} (detected in fewer searches than required)</li>
        <li>{formatCount(counts.byDecision)} left undetected by a recorded decision</li>
        <li>{formatCount(counts.notApplicable)} not applicable, left out of the count</li>
        <li>{formatCount(counts.withOther)} with other violations</li>
      </ul>
    </>
  );
}

function MutantsReady({ mutants }: { mutants: Mutants }) {
  if (mutants.mutants.length === 0) {
    return (
      <StatePanel kind="empty" title="No injected bug has been run">
        <p>The file is valid but lists no injected bug.</p>
        <p>
          Run <code>make report</code> after the injected-bug searches have finished, then rebuild the site.
        </p>
      </StatePanel>
    );
  }
  const counts = tally(mutants);
  const sorted = [...mutants.mutants].sort(
    (a, b) => OUTCOME_ORDER.indexOf(outcome(a)) - OUTCOME_ORDER.indexOf(outcome(b)),
  );
  return (
    <>
      <MutantsSummary mutants={mutants} counts={counts} />
      <MarksKey />
      <DataTable
        note={decisionNote}
        rowClass={(m) => `teeth__row--${outcome(m)}`}
        caption={`Injected bugs, measured: ${plural(mutants.mutants.length, "row")} (${formatCount(counts.ran)} ran, ${formatCount(counts.notApplicable)} not applicable). Order: misses, detected, undetected by decision, not applicable.`}
        columns={COLUMNS}
        rows={sorted}
        rowKey={(m) => m.id}
      />
      <InvariantKey mutants={mutants.mutants} />
      <p className="teeth__reading">
        A bug is a source patch applied to a copy of the package; an id joined with a plus sign is two patches
        applied together. A search counts as detected when an expected invariant fires at a maintenance step.
        Any other violation is counted under other violations and is never added to the detections.
      </p>
      {mutants.control ? <ControlSection control={mutants.control} /> : null}
    </>
  );
}

/** Why a soak run ended. The report carries one word. */
const STOP_REASONS: Readonly<Record<string, string>> = {
  steps: "it reached its step budget",
  time: "it reached its time budget",
  interrupted: "it was interrupted before its budget",
};

const SOAK_INTRO =
  "A random search with no bug injected. Any violation here would be a defect in the engine or in the harness.";

function SoakStats({ soak }: { soak: Soak }) {
  const stats: readonly (readonly [string, string])[] = [
    // The label is the unit of these three, so the value does not repeat it.
    ["Steps", formatCount(soak.steps)],
    ["Seeds", formatCount(soak.seeds)],
    ["Violations", formatCount(soak.violations)],
    ["Duration", formatDuration(soak.seconds * 1000)],
    ["Rate", `${formatDecimal(soak.steps_per_second)} steps per second`],
    [
      "Stopped because",
      soak.stopped_by ? (STOP_REASONS[soak.stopped_by] ?? soak.stopped_by) : "not recorded",
    ],
    ["Workloads", soak.workloads?.join(", ") ?? "not recorded"],
  ];
  return (
    <dl className="soak__stats">
      {stats.map(([label, value]) => (
        <div key={label}>
          <dt>{label}</dt>
          <dd>{value}</dd>
        </div>
      ))}
    </dl>
  );
}

export default function TeethView() {
  const mutants = useStore((s) => activeData(s).mutants);
  const soak = useStore((s) => activeData(s).soak);
  const soakOnly = useStore(isUserReport) && mutants.status !== "ready" && soak.status === "ready";
  return (
    <section className="teeth" aria-labelledby="teeth-title">
      <h2 id="teeth-title">Injected bugs</h2>
      <Lede short="Known bugs patched into a copy of the maintenance code, and how often the harness caught each.">
        Each row is a known bug patched into a copy of the maintenance code. The harness then searched for it
        with random scenarios. The table reports how often the invariant checks detected each bug and how long
        that took.
      </Lede>
      {soakOnly ? null : (
        <ResourceGate resource={mutants} what="injected-bug table">
          {(data) => <MutantsReady mutants={data} />}
        </ResourceGate>
      )}
      <SectionStatus
        resource={soak}
        id="soak-title"
        title="Soak run"
        what="soak run"
        intro={SOAK_INTRO}
        className="soak"
      >
        {(data) => <SoakStats soak={data} />}
      </SectionStatus>
    </section>
  );
}
