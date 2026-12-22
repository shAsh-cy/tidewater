// The landing page rendered as main.tsx does it, around a fresh store. The test supplies the browser.
import { render } from "@testing-library/react";
import { resolve } from "node:path";
import { readLandingEvidence } from "../../../scripts/landing-evidence.ts";
import { createStore } from "../../state/external";
import { VALIDATORS } from "../../data/validators";
import { startLanding } from "../bootstrap";
import type { LandingEvidence } from "../evidence";
import { heroFacts } from "../facts";
import { Landing } from "../Landing";
import { initialLanding } from "../store";

/** Reads the published evidence as the build does. */
export function readPublished(): Promise<LandingEvidence> {
  return readLandingEvidence(resolve(process.cwd(), "../evidence"), VALIDATORS);
}

export function openLanding(evidence: LandingEvidence) {
  const store = createStore(initialLanding);
  const { scenario } = evidence;
  const hero = heroFacts(scenario);
  const { water, controller } = startLanding({ store, window, scenario, files: hero?.groups ?? [] });
  render(<Landing store={store} water={water} controller={controller} evidence={evidence} hero={hero} />);
  return { store, water, controller };
}
