// A section of the landing page: its colour on the way down, its heading and a sentence beside it.
import type { ReactNode } from "react";

interface SectionProps {
  readonly id: string;
  /** 1 at the surface to 5 above the deep water. */
  readonly depth: 1 | 2 | 3 | 4 | 5;
  readonly title: string;
  readonly lead: ReactNode;
  readonly children: ReactNode;
}

export function Section({ id, depth, title, lead, children }: SectionProps) {
  return (
    <section id={id} className={`section section--${depth}`} aria-labelledby={`${id}-title`}>
      <div className="site-wrap">
        <div className="section__head">
          <h2 id={`${id}-title`}>{title}</h2>
          <p>{lead}</p>
        </div>
        {children}
      </div>
    </section>
  );
}

/** In place of a part whose evidence has not been generated. */
export function Absent({ what, command }: { what: string; command: string }) {
  return (
    <p className="absent">
      {what} has not been generated yet. <code>{command}</code> writes it.
    </p>
  );
}
