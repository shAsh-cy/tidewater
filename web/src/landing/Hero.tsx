// The first screen: what the project does, and the files of the published scenario on the water.
import { attachHeadline, attachHero } from "../water/attach";
import { useRenderer } from "../water/useRenderer";
import type { Water } from "../water/water";
import type { LandingController } from "./controller";
import type { HeroFacts } from "./facts";
import { useStore } from "./store";

interface HeroProps {
  readonly water: Water;
  readonly controller: LandingController;
  readonly facts: HeroFacts | null;
}

function Lede() {
  return (
    <div className="hero__lede veil" data-dry="">
      <p>
        Apache Iceberg stores tables as many files, which maintenance programs rewrite. Tidewater tests these
        programs against live writers, crashes and lost replies, and checks every row.
      </p>
      <p className="hero__actions">
        <a className="site-button" href="#findings">
          See the results
        </a>
        <a className="site-button site-button--quiet" href="#run">
          Run it yourself
        </a>
      </p>
    </div>
  );
}

/** The files in words, with the control that compacts them. Without the water it only tells. */
function Files({ controller, facts }: { controller: LandingController; facts: HeroFacts }) {
  const drawn = useStore((s) => s.water !== "unavailable");
  const compacted = useStore((s) => s.compacted);
  const now = compacted ? facts.after : facts.before;
  return (
    <div className="hero__files" data-dry="">
      <div role="status">
        <strong>{drawn ? now : `${facts.before}, compacted into ${facts.after}`}</strong>
        <span>{drawn && !compacted ? "Every query on the table has to open all of them." : facts.saved}</span>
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
      <Lede />
      {facts ? <Files controller={controller} facts={facts} /> : null}
    </div>
  );
}
