// What one maintenance run costs in requests to the object store, and in dollars.
import { formatBytes, formatCount, formatDollars } from "../format/format";
import { evidenceFile, explorer } from "../shell/links";
import type { CostFacts, CostRow } from "./facts";
import { Absent, Section } from "../shell/Section";

function Row({ row }: { row: CostRow }) {
  const { class_a: writes, class_b: reads, free_ops: deletes } = row.requests;
  return (
    <tr>
      <th scope="row">{row.name}</th>
      {[writes, reads, deletes].map((count, i) => (
        <td key={i}>{formatCount(count)}</td>
      ))}
      <td>{formatDollars(row.dollars)}</td>
    </tr>
  );
}

function Table({ facts: { rows, total } }: { facts: CostFacts }) {
  return (
    <table className="bill">
      <thead>
        <tr>
          <th scope="col">Operation</th>
          <th scope="col">Writes and lists</th>
          <th scope="col">Reads</th>
          <th scope="col">Deletes, free</th>
          <th scope="col">Cost</th>
        </tr>
      </thead>
      <tbody>
        {rows.map((row) => (
          <Row key={row.name} row={row} />
        ))}
      </tbody>
      <tfoot>
        <Row row={total} />
      </tfoot>
    </table>
  );
}

function Bill({ facts }: { facts: CostFacts }) {
  const { prices, total, runsPerDollar, payback } = facts;
  return (
    <div className="cost">
      <div>
        <p className="cost__sum">
          <strong>{formatDollars(total.dollars)}</strong> in requests for one run. One dollar pays for{" "}
          {formatCount(runsPerDollar)} runs.
        </p>
        {payback === null ? null : (
          <p>
            The compaction has paid for itself after {payback} of the table, because each read opens fewer
            files.
          </p>
        )}
      </div>
      <Table facts={facts} />
      <p className="source">
        A small test table: the compaction read {formatBytes(facts.bytes)}. The requests were counted on local
        storage and priced with the <a href={prices.source_url}>{prices.label}</a> list of{" "}
        {prices.verified_on}, without its free allowance.{" "}
        <a href={explorer("cost")}>Try other sizes and prices</a> or read{" "}
        <a href={evidenceFile("cost.json")}>the data</a>.
      </p>
    </div>
  );
}

export function CostSection({ facts }: { facts: CostFacts | null }) {
  return (
    <Section
      id="cost"
      depth={4}
      title="What a run costs"
      lead="Object stores charge for each request, so a maintenance run has a price. Tidewater counts every request an engine makes."
    >
      {facts ? <Bill facts={facts} /> : <Absent what="The cost report" command="make bench" />}
    </Section>
  );
}
