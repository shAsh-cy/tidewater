import { StrictMode } from "react";
import { createRoot } from "react-dom/client";
import evidence from "virtual:landing-evidence";
import { startLanding } from "./bootstrap";
import { costFacts, heroFacts } from "./facts";
import "./index.css";
import { LandingPage } from "./LandingPage";
import { createStore } from "../state/external";
import { initialLanding, StoreContext } from "./store";

const store = createStore(initialLanding);
const { scenario } = evidence;
const hero = heroFacts(scenario);
const { water, controller } = startLanding({ store, window, scenario, files: hero?.groups ?? [] });
const lapse = scenario?.frames.length ? { scenario, source: controller.basinSource(scenario) } : null;

const root = document.getElementById("root");
// The Content Security Policy is a meta tag, which cannot carry frame-ancestors, so the page
// itself declines to run inside a frame of another page.
if (root && window.top !== window.self) {
  root.textContent = "Tidewater does not run inside a frame. Open it in its own tab.";
} else if (root) {
  createRoot(root).render(
    <StrictMode>
      <StoreContext.Provider value={store}>
        <LandingPage
          water={water}
          controller={controller}
          evidence={evidence}
          hero={hero}
          lapse={lapse}
          cost={costFacts(evidence.cost)}
        />
      </StoreContext.Provider>
    </StrictMode>,
  );
  if (new URLSearchParams(location.search).has("fps")) {
    void import("./fps").then(({ showFrameTimes }) => {
      showFrameTimes(window);
    });
  }
}
