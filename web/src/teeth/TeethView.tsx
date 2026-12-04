// View 4, teeth: the injected bugs and whether the harness caught each one. Soak run underneath.
import { readyData } from "../data/dataset";
import { Badge, DataTable, StatePanel, type Column } from "../design/components";
import { formatCount, formatDecimal, formatDuration, formatPercent, orNotAvailable } from "../format/format";
import { invariantList } from "../format/invariants";
import type { Mutant, Mutants, Soak } from "../generated/report";
import { ResourceGate } from "../shell/ResourceGate";
import { activeData } from "../state/selectors";
import { useStore } from "../state/store";

function Detection({ mutant }: { mutant: Mutant }) {
  if (mutant.status === "not_applicable") return <Badge tone="neutral">not applicable</Badge>;
  const rate = mutant.searches > 0 ? mutant.detected / mutant.searches : 0;
  const tone = rate === 1 ? "good" : rate === 0 ? "critical" : "warning";
  return (
    <span className="teeth__detection">
      <Badge tone={tone}>
        {formatCount(mutant.detected)} of {formatCount(mutant.searches)} ({formatPercent(rate)})
      </Badge>
      <svg className="teeth__bar" viewBox="0 0 100 6" preserveAspectRatio="none" aria-hidden="true">
        <rect className="teeth__track" width="100" height="6" />
        <rect className={`teeth__fill teeth__fill--${tone}`} width={rate * 100} height="6" />
      </svg>
    </span>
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
  { key: "rate", header: "Detection rate (searches that caught it)", cell: (m) => <Detection mutant={m} /> },
  {
    key: "steps",
    header: "Median steps to detection",
    numeric: true,
    cell: (m) => orNotAvailable(m.median_steps_to_detect, (v) => `${formatDecimal(v)} steps`),
  },
  {
    key: "seconds",
    header: "Median time to detection",
    numeric: true,
    cell: (m) => orNotAvailable(m.median_seconds_to_detect, (v) => `${formatDecimal(v)} s`),
  },
  { key: "fired", header: "Invariant that fired", cell: (m) => invariantList(m.fired) },
  { key: "expected", header: "Expected to fire", cell: (m) => invariantList(m.expected) },
  { key: "decision", header: "Decision for misses", cell: (m) => m.decision ?? "none needed" },
];

function MutantsReady({ mutants }: { mutants: Mutants }) {
  if (mutants.mutants.length === 0) {
    return (
      <StatePanel kind="empty" title="No injected bug has been run">
        <p>The file is valid but lists no mutant.</p>
      </StatePanel>
    );
  }
  const ran = mutants.mutants.filter((m) => m.status === "ran");
  const caught = ran.filter((m) => m.detected > 0).length;
  return (
    <>
      <p className="teeth__summary">
        <strong>
          {formatCount(caught)} of {formatCount(ran.length)}
        </strong>{" "}
        injected bugs were caught at least once. Each ran {formatCount(mutants.searches_per_mutant)}{" "}
        independent searches with a budget of {formatCount(mutants.budget_steps)} steps.
      </p>
      <DataTable
        caption="Injected bugs, measured. A bug is a source patch applied to a copy of the package."
        columns={COLUMNS}
        rows={mutants.mutants}
        rowKey={(m) => m.id}
      />
    </>
  );
}

function SoakSection({ soak }: { soak: Soak }) {
  const stats: readonly (readonly [string, string])[] = [
    ["Steps", `${formatCount(soak.steps)} steps`],
    ["Seeds", `${formatCount(soak.seeds)} seeds`],
    ["Violations", `${formatCount(soak.violations)} violations`],
    ["Duration", formatDuration(soak.seconds * 1000)],
    ["Rate", `${formatDecimal(soak.steps_per_second)} steps per second`],
    ["Stopped by", soak.stopped_by ?? "not recorded"],
    ["Workloads", soak.workloads?.join(", ") ?? "not recorded"],
  ];
  return (
    <section className="soak" aria-labelledby="soak-title">
      <h3 id="soak-title">Soak run</h3>
      <dl className="soak__stats">
        {stats.map(([label, value]) => (
          <div key={label}>
            <dt>{label}</dt>
            <dd>{value}</dd>
          </div>
        ))}
      </dl>
    </section>
  );
}

export default function TeethView() {
  const mutants = useStore((s) => activeData(s).mutants);
  const soak = useStore((s) => readyData(activeData(s).soak));
  const soakOnly = useStore((s) => s.user !== null) && mutants.status !== "ready" && soak !== null;
  return (
    <section className="teeth" aria-labelledby="teeth-title">
      <h2 id="teeth-title">Teeth</h2>
      <p className="tw-lede">
        A harness that never fails proves nothing. These bugs were injected on purpose to measure whether it
        bites.
      </p>
      {soakOnly ? null : (
        <ResourceGate resource={mutants} what="injected-bug table">
          {(data) => <MutantsReady mutants={data} />}
        </ResourceGate>
      )}
      {soak ? <SoakSection soak={soak} /> : null}
    </section>
  );
}
