// View 4, injected bugs (view id "teeth"): each injected bug and how often the harness caught it.
// The soak run is shown underneath.
import { Badge, DataTable, Lede, StatePanel, type Column } from "../design/components";
import { Icon } from "../design/icons";
import {
  formatCount,
  formatDecimal,
  formatDuration,
  formatPercent,
  orNotAvailable,
  plural,
} from "../format/format";
import { invariantList } from "../format/invariants";
import type { Mutant, Mutants, Soak } from "../generated/report";
import { ResourceGate, SectionStatus } from "../shell/ResourceGate";
import { activeData } from "../state/selectors";
import { useStore } from "../state/store";

type Outcome = "missed" | "partial" | "not_applicable" | "caught";

/** Rows are listed in this order, so the ones that need reading come first. */
const OUTCOME_ORDER: readonly Outcome[] = ["missed", "partial", "not_applicable", "caught"];

export function outcome(mutant: Mutant): Outcome {
  if (mutant.status === "not_applicable") return "not_applicable";
  if (mutant.detected === 0) return "missed";
  return mutant.detected < mutant.searches ? "partial" : "caught";
}

/** True when a bug that was detected fired a different set of invariants than the one expected. */
export function firedUnexpected(mutant: Mutant): boolean {
  if (mutant.status !== "ran" || mutant.detected === 0) return false;
  const expected = new Set<string>(mutant.expected);
  return mutant.fired.length !== expected.size || mutant.fired.some((id) => !expected.has(id));
}

/** A row with nothing to explain: every search caught it and the expected invariants fired. */
function unremarkable(mutant: Mutant): boolean {
  return outcome(mutant) === "caught" && !firedUnexpected(mutant);
}

/** A partial detection has its own icon, so it is not read as "unsupported". */
const DETECTION_ICONS = { good: "check", warning: "partial", critical: "alert" } as const;

function Detection({ mutant }: { mutant: Mutant }) {
  if (mutant.status === "not_applicable") return <Badge tone="neutral">not applicable</Badge>;
  const rate = mutant.searches > 0 ? mutant.detected / mutant.searches : 0;
  const tone = rate === 1 ? "good" : rate === 0 ? "critical" : "warning";
  return (
    <span className="teeth__detection">
      <Badge tone={tone} icon={DETECTION_ICONS[tone]}>
        {formatCount(mutant.detected)} of {formatCount(mutant.searches)} ({formatPercent(rate)})
      </Badge>
      <svg className="teeth__bar" viewBox="0 0 100 6" preserveAspectRatio="none" aria-hidden="true">
        <rect className="teeth__track" width="100" height="6" />
        <rect className={`teeth__fill teeth__fill--${tone}`} width={rate * 100} height="6" />
      </svg>
    </span>
  );
}

function Fired({ mutant }: { mutant: Mutant }) {
  return (
    <>
      {invariantList(mutant.fired)}
      {firedUnexpected(mutant) ? (
        <span className="teeth__mismatch">
          <Icon name="alert" /> not the expected set
        </span>
      ) : null}
    </>
  );
}

/** Misses first, then partial detections, rows not applicable, and rows caught by an unexpected set. */
function readingRank(mutant: Mutant): number {
  const rank = OUTCOME_ORDER.indexOf(outcome(mutant));
  return unremarkable(mutant) ? rank + 1 : rank;
}

/** "none needed" only for a row caught in every search by the expected invariants. */
function decisionText(mutant: Mutant): string {
  if (mutant.decision) return mutant.decision;
  return unremarkable(mutant) ? "none needed" : "no decision recorded";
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
  {
    key: "rate",
    header: "Detection rate (searches that caught it)",
    cardLabel: "Detection rate",
    cell: (m) => <Detection mutant={m} />,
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
    cell: (m) => orNotAvailable(m.median_seconds_to_detect, (v) => `${formatDecimal(v)} s`),
  },
  { key: "fired", header: "Invariant that fired", detail: unremarkable, cell: (m) => <Fired mutant={m} /> },
  {
    key: "expected",
    header: "Expected to fire",
    detail: unremarkable,
    cell: (m) => invariantList(m.expected),
  },
  { key: "decision", header: "Decision", detail: unremarkable, cell: decisionText },
];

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
  const unexpected = mutants.mutants.filter(firedUnexpected).length;
  const sorted = [...mutants.mutants].sort((a, b) => readingRank(a) - readingRank(b));
  return (
    <>
      <p className="teeth__summary">
        <strong>
          {formatCount(ran - count("missed"))} of {formatCount(ran)}
        </strong>{" "}
        injected bugs that ran were caught at least once. Each ran {formatCount(mutants.searches_per_mutant)}{" "}
        independent searches with a budget of {formatCount(mutants.budget_steps)} steps.
      </p>
      <ul className="teeth__counts" aria-label="Rows that need reading, listed first in the table">
        <li>{formatCount(count("missed"))} missed in every search</li>
        <li>{formatCount(count("partial"))} caught in some searches only</li>
        <li>{formatCount(count("not_applicable"))} not applicable, left out of the count</li>
        <li>{formatCount(unexpected)} caught by an invariant other than the expected set</li>
        <li>{formatCount(mutants.mutants.filter(unremarkable).length)} caught in every search as expected</li>
      </ul>
      <DataTable
        caption={`Injected bugs, measured: ${plural(mutants.mutants.length, "row")}, misses and partial detections first. A bug is a source patch applied to a copy of the package. The decision column records what was decided about each row that was not caught in every search.`}
        columns={COLUMNS}
        rows={sorted}
        rowKey={(m) => m.id}
      />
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
