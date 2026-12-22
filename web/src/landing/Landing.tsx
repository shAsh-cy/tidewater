// The landing page with its store. The build writes it into the HTML, main.tsx takes it over in the
// browser, and the tests render it: all three from here.
import { StrictMode } from "react";
import type { Water } from "../water/water";
import type { LandingController } from "./controller";
import type { LandingEvidence } from "./evidence";
import { costFacts, type HeroFacts } from "./facts";
import { LandingPage } from "./LandingPage";
import { StoreContext, type LandingStore } from "./store";

export interface LandingInput {
  readonly store: LandingStore;
  readonly water: Water;
  readonly controller: LandingController;
  readonly evidence: LandingEvidence;
  readonly hero: HeroFacts | null;
}

export function Landing({ store, water, controller, evidence, hero }: LandingInput) {
  const { scenario, cost } = evidence;
  const lapse = scenario?.frames.length ? { scenario, source: controller.basinSource(scenario) } : null;
  return (
    <StrictMode>
      <StoreContext.Provider value={store}>
        <LandingPage
          water={water}
          controller={controller}
          evidence={evidence}
          hero={hero}
          lapse={lapse}
          cost={costFacts(cost)}
        />
      </StoreContext.Provider>
    </StrictMode>
  );
}
