import { attachCanvas, attachDeep, attachHeadline, attachHero } from "../attach";
import { useRenderer } from "../useRenderer";
import type { Water } from "../water";

function Hero({ water }: { water: Water }) {
  return (
    <div className="hero" ref={useRenderer(attachHero, water)}>
      <h1 className="water-headline" ref={useRenderer(attachHeadline, water)}>
        <span>Does table</span>
        <span>maintenance</span>
        <span>lose your data?</span>
      </h1>
    </div>
  );
}

function Watered({ water }: { water: Water }) {
  return (
    <>
      <div className="water" aria-hidden="true" ref={useRenderer(attachCanvas, water)} />
      <Hero water={water} />
      <section>Covers the water</section>
      <footer ref={useRenderer(attachDeep, water)}>Under the water</footer>
    </>
  );
}

/** A hero, a section that covers the water, and a footer, or nothing at all. */
export function TestPage({ water }: { water: Water | null }) {
  return water && <Watered water={water} />;
}
