// What the runs found: every engine in every scenario, every planted bug, and what was not tested.
import { bugCounts, outcomeWords, SQUARES } from "../bugs/outcome";
import { Icon } from "../design/icons";
import { matrixReading } from "../matrix/counts";
import { RunTable } from "../matrix/RunTable";
import { evidenceFile, explorer } from "../shell/links";
import type { LandingMatrix, PlantedBug } from "./evidence";
import { engineNotes, planted } from "./facts";
import { Absent, Section } from "../shell/Section";

function Runs({ matrix }: { matrix: LandingMatrix }) {
  const { engines, scenarios } = matrix;
  return (
    <div>
      <h3>
        {engines.length} engines, {scenarios.length} scenarios each
      </h3>
      <p>{matrixReading(matrix)}</p>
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
  const counts = bugCounts(bugs.map((bug) => bug.outcome));
  return (
    <div>
      <h3>{bugs.length} bugs planted on purpose</h3>
      <p>
        To test the tests, one mistake at a time was put into a copy of the reference engine.{" "}
        {counts ? `${counts}.` : "None has been run yet."}
      </p>
      <ul className="bugs">
        {bugs.map(({ id, name, outcome }) => {
          const [tone, icon] = SQUARES[outcome];
          return (
            <li key={id} className={`square square--${tone}`}>
              <Icon name={icon} />
              <span className="tw-visually-hidden">
                {name}: {outcomeWords(outcome)}
              </span>
            </li>
          );
        })}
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
