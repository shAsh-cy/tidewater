import { GUIDE } from "../shell/SiteHeader";
import { REPOSITORY } from "../shell/links";
import type { LandingController } from "./controller";
import { Section } from "./Section";
import { useStore } from "./store";

export const COMMANDS = [`git clone ${REPOSITORY}`, "cd tidewater", "make setup", "make demo"].join("\n");

const COPY_WORDS = {
  ready: "Copy",
  copied: "Copied",
  failed: "Select the text to copy it",
} as const;

export function RunIt({ controller }: { controller: LandingController }) {
  const copy = useStore((s) => s.copy);
  return (
    <Section
      id="run"
      depth={5}
      title="Run it on your machine"
      lead={
        <>
          New to Iceberg? The <a href={GUIDE}>guide</a> explains the project and its limits.
        </>
      }
    >
      <div className="terminal">
        <pre>
          <code>{COMMANDS}</code>
        </pre>
        <button
          type="button"
          className="site-button site-button--small"
          onClick={() => {
            void controller.copy(COMMANDS);
          }}
        >
          {COPY_WORDS[copy]}
        </button>
        <span className="tw-visually-hidden" role="status">
          {copy === "ready" ? "" : COPY_WORDS[copy]}
        </span>
      </div>
      <p className="source">
        For Linux, with uv, Node 26 and npm. The last command runs one scenario against the reference engine
        and serves this site with its result.
      </p>
    </Section>
  );
}
