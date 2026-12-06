// View 4, injected bugs (view id "teeth"): each injected bug and how often the harness caught it.
// The soak run is shown underneath.
import { Badge, DataTable, Lede, StatePanel, type Column } from "../design/components";
import {
  formatCount,
  formatDecimal,
  formatDuration,
  NOT_AVAILABLE,
  orNotAvailable,
  plural,
} from "../format/format";
import { INVARIANT_IDS, invariantIds, invariantLabel } from "../format/invariants";
import { plainText } from "../format/prose";
import type { Mutant, Mutants, Soak } from "../generated/report";
import { ResourceGate, SectionStatus } from "../shell/ResourceGate";
import { activeData } from "../state/selectors";
import { useStore } from "../state/store";

export type Outcome = "missed" | "by_decision" | "not_applicable" | "detected";

/** Rows are listed in this order, so the ones that need reading come first. */
const OUTCOME_ORDER: readonly Outcome[] = ["missed", "by_decision", "not_applicable", "detected"];

/**
 * How a row reads. The report states how many detecting searches each bug requires: a bug with a
 * requirement of zero is left undetected by a recorded decision, and a bug below its requirement
 * is a miss. A document without the requirement counts an undetected bug as decided when it
 * carries a decision.
 */
export function outcome(mutant: Mutant): Outcome {
  if (mutant.status === "not_applicable") return "not_applicable";
  if (mutant.detected > 0 && mutant.detected >= (mutant.required ?? 1)) return "detected";
  const decided = mutant.required === undefined ? Boolean(mutant.decision) : mutant.required === 0;
  return mutant.detected === 0 && decided ? "by_decision" : "missed";
}

const DETECTION_TONES = {
  missed: "critical",
  by_decision: "neutral",
  detected: "good",
} as const;

/** One mark per search when the report lists them, in seed order; a bar of the share otherwise. */
function SearchMarks({ mutant, tone }: { mutant: Mutant; tone: string }) {
  const results = mutant.results;
  if (results && results.length > 0) {
    const sorted = [...results].sort((a, b) => a.seed - b.seed);
    return (
      <svg
        className="teeth__marks"
        viewBox={`0 0 ${sorted.length * 5} 6`}
        preserveAspectRatio="none"
        aria-hidden="true"
      >
        {sorted.map((result, i) => (
          <rect
            key={result.seed}
            className={`teeth__mark teeth__mark--${result.counted}`}
            x={i * 5}
            width="4"
            height="6"
          />
        ))}
      </svg>
    );
  }
  const rate = mutant.searches > 0 ? mutant.detected / mutant.searches : 0;
  return (
    <svg className="teeth__bar" viewBox="0 0 100 6" preserveAspectRatio="none" aria-hidden="true">
      <rect className="teeth__track" width="100" height="6" />
      <rect className={`teeth__fill teeth__fill--${tone}`} width={rate * 100} height="6" />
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
      <SearchMarks mutant={mutant} tone={tone} />
    </span>
  );
}

/** Violations that are not detections. They are shown next to the detections and never added to them. */
function Other({ mutant }: { mutant: Mutant }) {
  if (mutant.status === "not_applicable" || mutant.other === undefined) return NOT_AVAILABLE;
  if (mutant.other === 0) return "0";
  return (
    <>
      {formatCount(mutant.other)} of {plural(mutant.searches, "search", "searches")}
      {mutant.other_fired && mutant.other_fired.length > 0 ? (
        <span className="teeth__other-fired">{invariantIds(mutant.other_fired)}</span>
      ) : null}
    </>
  );
}

function requiredText(mutant: Mutant): string {
  if (mutant.status === "not_applicable" || mutant.required === undefined) return NOT_AVAILABLE;
  return mutant.required === 0 ? "none, by decision" : `at least ${formatCount(mutant.required)}`;
}

/** The line under a row: its recorded decision, or that an undetected row has none. */
function decisionNote(mutant: Mutant) {
  const kind = outcome(mutant);
  if (!mutant.decision && (kind === "detected" || kind === "not_applicable")) return null;
  return (
    <p className="teeth__decision">
      <strong>Decision:</strong> {mutant.decision ? plainText(mutant.decision) : "no decision recorded"}
    </p>
  );
}

const COLUMNS: readonly Column<Mutant>[] = [
  { key: "id", header: "Bug", rowHeader: true, cell: (m) => m.id },
  {
    key: "mistake",
    header: "Injected mistake",
    cell: (m) => (
      <>
        <span className="teeth__mistake">{m.mistake}</span>
        <code className="teeth__name">{m.name}</code>
      </>
    ),
  },
  { key: "detected", header: "Detected", cell: (m) => <Detected mutant={m} /> },
  { key: "other", header: "Other violations", cell: (m) => <Other mutant={m} /> },
  { key: "required", header: "Detections required", detail: true, cell: requiredText },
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
    cell: (m) => orNotAvailable(m.median_seconds_to_detect, (v) => `${formatDecimal(v)} s`),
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

type ControlWork = NonNullable<Mutants["control"]>["work"][number];

/** Names for the maintenance operations of the control table. */
const CONTROL_OPS: Readonly<Record<string, string>> = {
  compact: "Compaction",
  dangling: "Dangling-delete removal",
  expire: "Snapshot expiry",
  orphans: "Orphan cleanup",
};

const WORK_COLUMNS: readonly Column<ControlWork>[] = [
  {
    key: "op",
    header: "Maintenance operation",
    rowHeader: true,
    cell: (w) => CONTROL_OPS[w.op] ?? w.op,
  },
  { key: "runs", header: "Finished runs", numeric: true, cell: (w) => plural(w.runs, "run") },
  {
    key: "work",
    header: "Runs that had work",
    numeric: true,
    cell: (w) => `${formatCount(w.with_work)} of ${formatCount(w.runs)}`,
  },
];

/** The same searches with no bug injected: they must stay clean and must do real maintenance. */
function Control({ control }: { control: NonNullable<Mutants["control"]> }) {
  return (
    <section className="teeth__control" aria-labelledby="control-title">
      <h3 id="control-title">Control searches</h3>
      <p className="tw-muted">
        The same searches with no bug injected: {plural(control.searches, "search", "searches")},{" "}
        {plural(control.violations, "violation")}. The table shows that maintenance had work to do in them, so
        a clean result is not an idle one.
      </p>
      {control.work.length > 0 ? (
        <DataTable
          caption="Maintenance in the control searches"
          columns={WORK_COLUMNS}
          rows={control.work}
          rowKey={(w) => w.op}
        />
      ) : null}
    </section>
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
  const count = (kind: Outcome) => mutants.mutants.filter((m) => outcome(m) === kind).length;
  const ran = mutants.mutants.length - count("not_applicable");
  const withOther = mutants.mutants.filter((m) => (m.other ?? 0) > 0).length;
  const sorted = [...mutants.mutants].sort(
    (a, b) => OUTCOME_ORDER.indexOf(outcome(a)) - OUTCOME_ORDER.indexOf(outcome(b)),
  );
  return (
    <>
      <p className="teeth__summary">
        <strong>
          {formatCount(count("detected"))} of {formatCount(ran)}
        </strong>{" "}
        injected bugs that ran were detected in at least one search. Each ran{" "}
        {formatCount(mutants.searches_per_mutant)} independent searches with a budget of{" "}
        {formatCount(mutants.budget_steps)} steps.
      </p>
      <ul className="teeth__counts" aria-label="Rows that need reading, listed first in the table">
        <li>{formatCount(count("missed"))} detected in fewer searches than required</li>
        <li>{formatCount(count("by_decision"))} left undetected by a recorded decision</li>
        <li>{formatCount(count("not_applicable"))} not applicable, left out of the count</li>
        <li>{formatCount(withOther)} with other violations</li>
      </ul>
      {mutants.mutants.some((m) => m.results && m.results.length > 0) ? <MarksKey /> : null}
      <DataTable
        note={decisionNote}
        caption={`Injected bugs, measured: ${plural(mutants.mutants.length, "row")}, misses and decided rows first.`}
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
      {mutants.control ? <Control control={mutants.control} /> : null}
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
  "A long random search with no bug injected. Any violation here would be a defect in the engine or in the harness.";

function SoakStats({ soak }: { soak: Soak }) {
  const stats: readonly (readonly [string, string])[] = [
    ["Steps", `${formatCount(soak.steps)} steps`],
    ["Seeds", `${formatCount(soak.seeds)} seeds`],
    ["Violations", `${formatCount(soak.violations)} violations`],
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
  const soakOnly = useStore((s) => s.user !== null) && mutants.status !== "ready" && soak.status === "ready";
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
