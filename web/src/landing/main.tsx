import { hydrateRoot } from "react-dom/client";
import evidence from "virtual:landing-evidence";
import "virtual:theme.css";
import { createStore } from "../state/external";
import { oldAddress } from "./address";
import { startLanding } from "./bootstrap";
import { heroFacts } from "./facts";
import "./index.css";
import { Landing } from "./Landing";
import { initialLanding } from "./store";

const moved = oldAddress(location);
const root = document.getElementById("root");

function start(container: HTMLElement): void {
  const store = createStore(initialLanding);
  const hero = heroFacts(evidence.scenario);
  const files = hero?.groups ?? [];
  const { water, controller } = startLanding({ store, window, scenario: evidence.scenario, files });
  hydrateRoot(
    container,
    <Landing store={store} water={water} controller={controller} evidence={evidence} hero={hero} />,
  );
  if (new URLSearchParams(location.search).has("fps")) {
    void import("./fps").then(({ showFrameTimes }) => {
      showFrameTimes(window);
    });
  }
}

// The Content Security Policy is a meta tag, which cannot carry frame-ancestors, so the page
// itself declines to run inside a frame of another page.
if (root && window.top !== window.self) {
  root.textContent = "Tidewater does not run inside a frame. Open it in its own tab.";
} else if (moved !== null) {
  location.replace(moved);
} else if (root) {
  start(root);
}
