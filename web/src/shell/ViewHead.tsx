// The head of a view of the explorer: short, so that the picture below it is on the first screen.
import type { ReactNode } from "react";

interface ViewHeadProps {
  readonly title: string;
  readonly lead?: ReactNode;
  /** Controls for the whole view. */
  readonly children?: ReactNode;
}

export function ViewHead({ title, lead, children }: ViewHeadProps) {
  return (
    <header className="view__head">
      <h1 id="view-title">{title}</h1>
      {children}
      {lead ? <p>{lead}</p> : null}
    </header>
  );
}
