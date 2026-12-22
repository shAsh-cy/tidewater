// A table of numbers. On a narrow screen it scrolls sideways in its own frame.
import { useId, type ReactNode } from "react";

export interface Column<R> {
  readonly key: string;
  readonly header: string;
  /** Text columns start at the left. Numbers end at the right, so that their digits line up. */
  readonly numeric?: boolean;
  /** Marks the cell that names the row. */
  readonly rowHeader?: boolean;
  readonly cell: (row: R) => ReactNode;
}

const side = <R,>(column: Column<R>) => (column.numeric ? undefined : "sheet__text");

interface DataTableProps<R> {
  readonly caption: string;
  /** What a reader has to know to read the table. */
  readonly lead?: string;
  readonly columns: readonly Column<R>[];
  readonly rows: readonly R[];
  readonly rowKey: (row: R) => string;
}

function Head<R>({ columns }: Pick<DataTableProps<R>, "columns">) {
  return (
    <tr>
      {columns.map((column) => (
        <th key={column.key} scope="col" className={side(column)}>
          {column.header}
        </th>
      ))}
    </tr>
  );
}

function Row<R>({ columns, row }: Pick<DataTableProps<R>, "columns"> & { row: R }) {
  return (
    <tr>
      {columns.map((column) =>
        column.rowHeader ? (
          <th key={column.key} scope="row" className={side(column)}>
            {column.cell(row)}
          </th>
        ) : (
          <td key={column.key} className={side(column)}>
            {column.cell(row)}
          </td>
        ),
      )}
    </tr>
  );
}

export function DataTable<R>({ caption, lead, columns, rows, rowKey }: DataTableProps<R>) {
  const id = useId();
  return (
    <div className="table">
      <h3 id={id}>{caption}</h3>
      {lead ? <p>{lead}</p> : null}
      <div className="scroller" role="group" tabIndex={0} aria-labelledby={id}>
        <table className="sheet" aria-labelledby={id}>
          <thead>
            <Head columns={columns} />
          </thead>
          <tbody>
            {rows.map((row) => (
              <Row key={rowKey(row)} columns={columns} row={row} />
            ))}
          </tbody>
        </table>
      </div>
    </div>
  );
}
