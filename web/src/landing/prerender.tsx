// The landing page as HTML, for the build (scripts/prerender.ts). It never runs in a browser.
import { renderToString } from "react-dom/server";
import evidence from "virtual:landing-evidence";
import { createStore } from "../state/external";
import type { Water } from "../water/water";
import { LandingController } from "./controller";
import { heroFacts } from "./facts";
import { Landing } from "./Landing";
import { initialLanding } from "./store";

export function landingHtml(): string {
  const store = createStore(initialLanding);
  // Without a browser no ref and no event handler runs, and only those use the water.
  const water = Object.create(null) as Water;
  const controller = new LandingController({
    store,
    water,
    scenario: evidence.scenario,
    writeClipboard: () => Promise.reject(new Error("There is no clipboard in the build.")),
  });
  const hero = heroFacts(evidence.scenario);
  return renderToString(
    <Landing store={store} water={water} controller={controller} evidence={evidence} hero={hero} />,
  );
}
