import type { ReactNode } from "react";
import { Icon } from "./icons";

interface StatePanelProps {
  readonly kind: "loading" | "empty" | "error";
  readonly title: string;
  readonly children?: ReactNode;
}

/** What stands in place of data that is loading, absent or broken. Errors carry a mark and are announced. */
export function StatePanel({ kind, title, children }: StatePanelProps) {
  return (
    <div
      className={`state state--${kind}`}
      role={kind === "error" ? "alert" : "status"}
      aria-busy={kind === "loading"}
    >
      <p className="state__title">
        {kind === "error" ? <Icon name="alert" /> : null}
        {title}
      </p>
      {children}
    </div>
  );
}
