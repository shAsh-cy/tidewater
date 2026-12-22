import { hydrateRoot } from "react-dom/client";
import evidence from "virtual:landing-evidence";
import "virtual:theme.css";
import { createStore } from "../state/external";
import { oldAddress } from "../shell/address";
import { openPage } from "../shell/page";
import { startLanding } from "./bootstrap";
import { heroFacts } from "./facts";
import "./index.css";
import { Landing } from "./Landing";
import { initialLanding } from "./store";

const moved = oldAddress(location);

function start(container: HTMLElement): void {
  const store = createStore(initialLanding);
  const hero = heroFacts(evidence.scenario);
  const files = hero?.groups ?? [];
  const { water, controller } = startLanding({ store, window, scenario: evidence.scenario, files });
  hydrateRoot(
    container,
    <Landing store={store} water={water} controller={controller} evidence={evidence} hero={hero} />,
  );
}

if (moved === null) openPage(start);
else location.replace(moved);
