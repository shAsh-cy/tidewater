// What the runs found: every engine in every scenario, every planted bug, and what was not tested.
import { Icon, type IconName } from "../design/icons";
import type { Cell } from "../generated/report";
import { STATUS_ICONS, STATUS_INFO, statusLabel } from "../matrix/status";
import { evidenceFile, explorer } from "../shell/links";
import type { LandingCell, LandingMatrix, PlantedBug } from "./evidence";
import { bugCounts, engineNotes, matrixCounts, planted } from "./facts";
import { Absent, Section } from "../shell/Section";

/** The icon of a status, and whether its square is filled, open or marked. */
const TONE_ICONS: Readonly<Record<string, IconName>> = {
  good: "check",
  warning: "alert",
  critical: "alert",
  neutral: "skipped",
};

function statusIcon(status: Cell["status"]): IconName {
  return STATUS_ICONS[status] ?? TONE_ICONS[STATUS_INFO[status].tone] ?? "skipped";
}

function Square({ cell }: { cell: LandingCell | undefined }) {
  const status = cell?.status ?? "not_run";
  const label = cell ? statusLabel(cell) : STATUS_INFO.not_run.label;
  return (
    <td>
      <span className={`square square--${STATUS_INFO[status].tone}`}>
        <Icon name={statusIcon(status)} />
        <span className={status === "pass" ? "tw-visually-hidden" : "square__word"}>{label}</span>
      </span>
    </td>
  );
}

function RunTable({ matrix: { engines, scenarios, cells } }: { matrix: LandingMatrix }) {
  return (
    <table className="runs">
      <thead>
        <tr>
          <th scope="col">Scenario</th>
          {engines.map(({ name }) => (
            <th key={name} scope="col">
              {name}
            </th>
          ))}
        </tr>
      </thead>
      <tbody>
        {scenarios.map((scenario) => (
          <tr key={scenario.name}>
            <th scope="row">{scenario.title}</th>
            {engines.map(({ name }) => (
              <Square
                key={name}
                cell={cells.find((c) => c.engine === name && c.scenario === scenario.name)}
              />
            ))}
          </tr>
        ))}
      </tbody>
    </table>
  );
}

function Runs({ matrix }: { matrix: LandingMatrix }) {
  const { engines, scenarios } = matrix;
  const counts = matrixCounts(matrix);
  return (
    <div>
      <h3>
        {engines.length} engines, {scenarios.length} scenarios each
      </h3>
      <p>{counts ? `${counts}. Only a pass counts as a pass.` : "No run has a result yet."}</p>
      <RunTable matrix={matrix} />
      {engineNotes(matrix).map((note) => (
        <p key={note} className="source">
          {note}
        </p>
      ))}
      <p className="source">
        <a href={explorer("matrix")}>Open the matrix</a> to replay each run, or read{" "}
        <a href={evidenceFile("matrix.json")}>the data</a>.
      </p>
    </div>
  );
}

function Bugs({ bugs: all }: { bugs: readonly PlantedBug[] }) {
  const bugs = planted(all);
  const counts = bugCounts(bugs);
  return (
    <div>
      <h3>{bugs.length} bugs planted on purpose</h3>
      <p>
        To test the tests, one mistake at a time was put into a copy of the reference engine.{" "}
        {counts ? `${counts}.` : "None has been run yet."}
      </p>
      <ul className="bugs">
        {bugs.map(({ id, name, outcome }) => (
          <li key={id} className={`square ${outcome === "detected" ? "square--good" : "square--neutral"}`}>
            <Icon name={outcome === "detected" ? "check" : "skipped"} />
            <span className="tw-visually-hidden">
              {name}: {outcome === "detected" ? "caught" : "not caught"}
            </span>
          </li>
        ))}
      </ul>
      <p className="source">
        <a href={explorer("bugs")}>See each bug</a>, how often it was caught and why some were not, or read{" "}
        <a href={evidenceFile("mutants.json")}>the data</a>.
      </p>
    </div>
  );
}

/** True for the published evidence, and tested against it: no engine in the matrix is Spark. */
const NOT_TESTED =
  "Not tested: Spark, rewriting tables of format version 3, large tables, and a real cloud object store.";

export function Findings({
  matrix,
  bugs,
}: {
  matrix: LandingMatrix | null;
  bugs: readonly PlantedBug[] | null;
}) {
  return (
    <Section
      id="findings"
      depth={3}
      title="What the runs found"
      lead="An engine is a program that maintains tables. After every step of a scenario the harness compares the table with its own record of every row."
    >
      <div className="findings">
        {matrix ? <Runs matrix={matrix} /> : <Absent what="The table of runs" command="make engines" />}
        {bugs ? <Bugs bugs={bugs} /> : <Absent what="The list of planted bugs" command="make mutants-full" />}
      </div>
      <p className="findings__limits">{NOT_TESTED}</p>
    </Section>
  );
}
