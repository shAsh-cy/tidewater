// The injected bugs of the explorer: each mistake in plain words, whether it was caught, and by
// which check. The searches without a bug and the long random search are shown underneath.
import { DataTable, type Column } from "../design/DataTable";
import { Icon } from "../design/icons";
import { StatePanel } from "../design/StatePanel";
import { readyData } from "../data/dataset";
import { formatCount, formatDecimal, formatDuration, formatFixed, plural } from "../format/format";
import { invariantIds, invariantLabel } from "../format/invariants";
import { plainText } from "../format/prose";
import type { InvariantId, Mutant, Mutants, Soak } from "../generated/report";
import { PartGate, ResourceGate } from "../shell/ResourceGate";
import { Section } from "../shell/Section";
import { ViewHead } from "../shell/ViewHead";
import { activeData, isUserReport } from "../state/selectors";
import { useStore } from "../state/store";
import { controlReading, controlRows, workText, type Control, type ControlRow } from "./control";
import { bugCounts, outcome, type Outcome } from "./outcome";
import { CHECKS, mistakeWords } from "./words";

/** A miss comes first, so that nobody can read past it. */
const ORDER: readonly Outcome[] = ["missed", "detected", "by_decision", "not_applicable"];

const SQUARES = {
  missed: ["critical", "alert"],
  detected: ["good", "check"],
  by_decision: ["neutral", "skipped"],
  not_applicable: ["neutral", "skipped"],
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

const searches = (count: number) => plural(count, "search", "searches");

function resultWords(mutant: Mutant, kind: Outcome): string {
  if (kind === "not_applicable") return "Does not apply to this engine";
  if (kind === "by_decision") return `Not caught in any of ${searches(mutant.searches)}`;
  const count = `aught in ${formatCount(mutant.detected)} of ${searches(mutant.searches)}`;
  return kind === "detected" ? `C${count}` : `Missed: c${count}`;
}

function Result({ mutant, kind }: { mutant: Mutant; kind: Outcome }) {
  return (
    <div className="bug__result">
      <p>{resultWords(mutant, kind)}</p>
      {kind === "not_applicable" ? null : (
        <span className="marks" aria-hidden="true">
          {searchMarks(mutant).map((counted, i) => (
            <i key={i} className={`mark mark--${counted}`} />
          ))}
        </span>
      )}
    </div>
  );
}

/** The checks that caught the bug, or that would have to. */
function CaughtBy({ mutant, kind }: { mutant: Mutant; kind: Outcome }) {
  const caught = mutant.detected > 0;
  // Of the checks that spoke up, those that are about this mistake.
  const expected = caught ? mutant.expected.filter((id) => mutant.fired.includes(id)) : mutant.expected;
  if (kind === "not_applicable" || expected.length === 0) return <div />;
  return (
    <div className="bug__checks">
      <p>{caught ? "Caught by the check" : "The check that would show it"}</p>
      {expected.map((id) => (
        <p key={id}>
          <strong>{CHECKS[id]}</strong>
        </p>
      ))}
    </div>
  );
}

/** Violations that are not detections. They are never added to the detections. */
function otherWords({ other = 0, other_fired: fired = [], expected, searches: all }: Mutant): string {
  const count = `${formatCount(other)} of ${searches(all)}`;
  if (other === 0 || fired.length === 0) return count;
  // A detection is an expected check that speaks up at a maintenance step.
  const elsewhere = fired.filter((id) => expected.includes(id));
  const note = elsewhere.length > 0 ? `; ${invariantIds(elsewhere)} outside a maintenance step` : "";
  return `${count}: ${invariantIds(fired)}${note}`;
}

const labels = (ids: readonly InvariantId[]) => ids.map(invariantLabel).join(", ") || "none";

function recorded(mutant: Mutant): readonly (readonly [string, string | null])[] {
  const { median_steps_to_detect: steps, median_seconds_to_detect: seconds, required } = mutant;
  return [
    ["Mistake", `${mutant.mistake} (${mutant.id}, ${mutant.name})`],
    ["Checks expected", labels(mutant.expected)],
    ["Checks that spoke up", labels(mutant.fired)],
    ["Median until caught", typeof steps === "number" ? `${formatDecimal(steps)} steps` : null],
    ["Median time until caught", typeof seconds === "number" ? `${formatFixed(seconds)} s` : null],
    ["Detections required", required === undefined ? null : formatCount(required)],
    ["Other violations", mutant.other === undefined ? null : otherWords(mutant)],
  ];
}

function Bug({ mutant }: { mutant: Mutant }) {
  const kind = outcome(mutant);
  const [tone, icon] = SQUARES[kind];
  const undecided = !mutant.decision && kind === "missed";
  return (
    <li className="bug">
      <span className={`square square--${tone}`} aria-hidden="true">
        <Icon name={icon} />
      </span>
      <p className="bug__mistake">{mistakeWords(mutant)}</p>
      <Result mutant={mutant} kind={kind} />
      <CaughtBy mutant={mutant} kind={kind} />
      <details className="bug__more">
        <summary>
          {mutant.decision ? "Why, and the record" : "The record"}
          <span className="tw-visually-hidden"> of {mutant.id}</span>
        </summary>
        {mutant.decision ? <p>{plainText(mutant.decision)}</p> : null}
        <dl className="facts">
          {recorded(mutant).map(([label, value]) =>
            value === null ? null : (
              <div key={label}>
                <dt>{label}</dt>
                <dd>{value}</dd>
              </div>
            ),
          )}
        </dl>
      </details>
      {undecided ? <p className="bug__more">No reason is recorded for this miss.</p> : null}
    </li>
  );
}

function MarksKey({ mutants }: { mutants: readonly Mutant[] }) {
  return (
    <p className="marks__key">
      One mark for each search: <i className="mark mark--detected" /> caught{" "}
      <i className="mark mark--clean" /> not caught
      {mutants.some(({ other = 0 }) => other > 0) ? (
        <>
          {" "}
          <i className="mark mark--other" /> another check spoke up
        </>
      ) : null}
    </p>
  );
}

function BugList({ mutants }: { mutants: Mutants }) {
  const sorted = ORDER.flatMap((kind) => mutants.mutants.filter((m) => outcome(m) === kind));
  if (sorted.length === 0) {
    return (
      <StatePanel kind="empty" title="No injected bug has been run">
        <p>The file is valid but lists no injected bug.</p>
      </StatePanel>
    );
  }
  return (
    <>
      <MarksKey mutants={sorted} />
      <ul className="bug-list">
        {sorted.map((mutant) => (
          <Bug key={mutant.id} mutant={mutant} />
        ))}
      </ul>
      <p className="source">
        A bug is a change to a copy of the reference engine. An id with a plus sign stands for two changes at
        once. A search counts as caught when a check that is about the mistake speaks up at a maintenance
        step. Each search may take {formatCount(mutants.budget_steps)} steps.
      </p>
    </>
  );
}

const WORK_COLUMNS: readonly Column<ControlRow>[] = [
  { key: "op", header: "Maintenance", rowHeader: true, cell: (row) => row.name },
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
    // A row that shows nothing says so in words, and not by its colour alone.
    cell: (row) => (row.state === "worked" ? workText(row) : <strong>{workText(row)}</strong>),
  },
];

/** The same searches with no bug injected: they must stay clean and must do real maintenance. */
function ControlSection({ control }: { control: Control }) {
  return (
    <Section
      id="control"
      depth={3}
      title="The same searches without a bug"
      lead="A check that always speaks up would also catch every bug. So the searches run once more on the engine as it is."
    >
      <p className="reading__text">{controlReading(control).join(" ")}</p>
      <DataTable
        caption="Maintenance in these searches"
        columns={WORK_COLUMNS}
        rows={controlRows(control)}
        rowKey={(row) => row.op}
      />
    </Section>
  );
}

/** Why a soak run ended. The report carries one word. */
const STOP_REASONS: Readonly<Record<string, string>> = {
  steps: "it reached its step budget",
  time: "it reached its time budget",
  interrupted: "it was interrupted before its budget",
};

function SoakStats({ soak }: { soak: Soak }) {
  const stats: readonly (readonly [string, string])[] = [
    // The label is the unit of these three, so the value does not repeat it.
    ["Steps", formatCount(soak.steps)],
    ["Seeds", formatCount(soak.seeds)],
    ["Violations", formatCount(soak.violations)],
    ["Duration", formatDuration(soak.seconds * 1000)],
    ["Speed", `${formatDecimal(soak.steps_per_second)} steps per second`],
    [
      "Stopped because",
      soak.stopped_by ? (STOP_REASONS[soak.stopped_by] ?? soak.stopped_by) : "not recorded",
    ],
    ["Workloads", soak.workloads?.join(", ") ?? "not recorded"],
  ];
  return (
    <dl className="facts facts--row">
      {stats.map(([label, value]) => (
        <div key={label}>
          <dt>{label}</dt>
          <dd>{value}</dd>
        </div>
      ))}
    </dl>
  );
}

/** What the bugs show, in the words of the landing page. */
function reading({ mutants }: Mutants): string {
  const outcomes = mutants.map(outcome);
  const planted = outcomes.filter((one) => one !== "not_applicable").length;
  const counts = bugCounts(outcomes);
  return counts ? ` Of ${plural(planted, "bug")}: ${counts}.` : "";
}

export default function BugsView() {
  const resource = useStore((s) => activeData(s).mutants);
  const soak = useStore((s) => activeData(s).soak);
  const user = useStore(isUserReport);
  const mutants = readyData(resource);
  return (
    <>
      <section className="section section--1 view" aria-labelledby="view-title">
        <div className="site-wrap">
          <ViewHead
            title="Bugs planted on purpose"
            lead={`To test the tests, one mistake at a time was put into a copy of the reference engine, and the harness searched for it with random steps.${mutants ? reading(mutants) : ""}`}
          />
          {user && !mutants && soak.status === "ready" ? null : (
            <ResourceGate resource={resource} what="list of injected bugs">
              {(data) => <BugList mutants={data} />}
            </ResourceGate>
          )}
        </div>
      </section>
      {mutants?.control ? <ControlSection control={mutants.control} /> : null}
      {user && soak.status === "missing" ? null : (
        <Section
          id="soak"
          depth={4}
          title="The long search"
          lead="Random steps against the engine as it is, for as long as the budget lasts. A violation here would be a mistake in the engine or in the harness."
        >
          <PartGate resource={soak} what="soak run">
            {(data) => <SoakStats soak={data} />}
          </PartGate>
        </Section>
      )}
    </>
  );
}
