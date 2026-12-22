// The first screen: what the project does, and the files of the published scenario on the water.
import { Icon } from "../design/icons";
import { attachHeadline, attachHero } from "../water/attach";
import { useRenderer } from "../water/useRenderer";
import type { Water } from "../water/water";
import type { LandingController } from "./controller";
import type { HeroFacts } from "./facts";
import { canPause, useStore } from "./store";

interface HeroProps {
  readonly water: Water;
  readonly controller: LandingController;
  readonly facts: HeroFacts | null;
}

/** Stops the water, and lets it go on. */
function PauseWater({ controller }: { controller: LandingController }) {
  const paused = useStore((s) => s.waterPaused);
  if (!useStore(canPause)) return null;
  return (
    <button
      type="button"
      className="hero__pause veil"
      onClick={() => {
        controller.toggleWater();
      }}
    >
      <Icon name={paused ? "play" : "pause"} />
      {paused ? "Resume the water" : "Pause the water"}
    </button>
  );
}

function Lede({ controller }: { controller: LandingController }) {
  return (
    <div className="hero__lede" data-dry="">
      <p className="veil">
        Tidewater is a command-line tool that runs on your computer, and this site shows its recorded results.
        It tests programs that rewrite Apache Iceberg tables, and checks every row.
      </p>
      <p className="hero__actions">
        <a className="site-button" href="#findings">
          See the results
        </a>
        <a className="site-button site-button--quiet" href="#run">
          Run it yourself
        </a>
      </p>
      <PauseWater controller={controller} />
    </div>
  );
}

/** What the panel says under the number of files. */
function note(facts: HeroFacts, drawn: boolean, compacted: boolean): string {
  if (!drawn) return facts.rows;
  return compacted ? `${facts.became} ${facts.rows}` : "A query over the whole table opens them all.";
}

/** The files in words, with the control that compacts them. Without the water it only tells. */
function Files({ controller, facts }: { controller: LandingController; facts: HeroFacts }) {
  const drawn = useStore((s) => s.water !== "unavailable");
  const compacted = useStore((s) => s.compacted);
  const now = compacted ? facts.after : facts.before;
  return (
    <div className="hero__files" data-dry="">
      <div role="status">
        <strong>{drawn ? now : `${facts.before}, compacted into ${facts.after}`}</strong>{" "}
        <span>{note(facts, drawn, compacted)}</span>
      </div>
      {drawn ? (
        <button
          type="button"
          className="site-button"
          onClick={() => {
            controller.toggleFiles();
          }}
        >
          {compacted ? "Break them up" : "Compact them"}
        </button>
      ) : null}
    </div>
  );
}

export function Hero({ water, controller, facts }: HeroProps) {
  return (
    <div className="hero" ref={useRenderer(attachHero, water)}>
      <h1 className="hero__title water-headline" ref={useRenderer(attachHeadline, water)}>
        <span>Does table </span>
        <span>maintenance </span>
        <span>lose your data?</span>
      </h1>
      <Lede controller={controller} />
      {facts ? <Files controller={controller} facts={facts} /> : null}
    </div>
  );
}
