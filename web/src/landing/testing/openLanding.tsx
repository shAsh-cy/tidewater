// The landing page rendered as main.tsx does it, around a fresh store. The test supplies the browser.
import { render } from "@testing-library/react";
import { resolve } from "node:path";
import { readLandingEvidence } from "../../../scripts/landing-evidence.ts";
import { createStore } from "../../state/external";
import { validators } from "../../testing/harness";
import { startLanding } from "../bootstrap";
import type { LandingEvidence } from "../evidence";
import { costFacts, heroFacts } from "../facts";
import { LandingPage } from "../LandingPage";
import { initialLanding, StoreContext } from "../store";

/** Reads the published evidence as the build does. */
export function readPublished(): LandingEvidence {
  return readLandingEvidence(resolve(process.cwd(), "../evidence"), validators);
}

export function openLanding(evidence: LandingEvidence) {
  const store = createStore(initialLanding);
  const { scenario } = evidence;
  const hero = heroFacts(scenario);
  const { water, controller } = startLanding({ store, window, scenario, files: hero?.groups ?? [] });
  const lapse = scenario && { scenario, source: controller.basinSource(scenario) };
  render(
    <StoreContext.Provider value={store}>
      <LandingPage
        water={water}
        controller={controller}
        evidence={evidence}
        hero={hero}
        lapse={lapse}
        cost={costFacts(evidence.cost)}
      />
    </StoreContext.Provider>,
  );
  return { store, water, controller };
}
