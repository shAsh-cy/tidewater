import { GUIDE, REPOSITORY } from "../shell/links";
import type { LandingController } from "./controller";
import { Section } from "../shell/Section";
import session from "./session.json";
import { useStore } from "./store";

export const COMMANDS = [`git clone ${REPOSITORY}`, "cd tidewater", "make setup", "make demo"].join("\n");

const COPY_WORDS = {
  ready: "Copy",
  copied: "Copied",
  failed: "Select the text to copy it",
} as const;

/** A run as it was, from tools/record_session.py. The prompt is not part of a selection. */
function Session() {
  return (
    <figure className="session">
      <div className="terminal">
        <pre aria-label="A recorded terminal session">
          <code>
            <span className="session__prompt">$ </span>
            <b>{session.command}</b>
            {`\n${session.output.join("\n")}`}
          </code>
        </pre>
      </div>
      <figcaption className="source">
        A real run, recorded at commit <code>{session.commit}</code>. In the folder of the project, put{" "}
        <code>uv run</code> in front of the command.
      </figcaption>
    </figure>
  );
}

function Commands({ controller }: { controller: LandingController }) {
  const copy = useStore((s) => s.copy);
  return (
    <div>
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
    </div>
  );
}

export function RunIt({ controller }: { controller: LandingController }) {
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
      <div className="run-it">
        <Commands controller={controller} />
        <Session />
      </div>
    </Section>
  );
}
