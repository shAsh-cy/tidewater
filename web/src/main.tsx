import { StrictMode } from "react";
import { createRoot } from "react-dom/client";
import { App } from "./App";
import { bootstrap } from "./app/bootstrap";
import { ControllerContext } from "./app/controller";
import "./design/index.css";
import { appStore, StoreContext } from "./state/store";

const evidenceUrl = `${import.meta.env.BASE_URL}evidence/`;
const controller = bootstrap({
  store: appStore,
  window,
  evidenceUrl,
  loadValidators: () => import("./generated/validate.js"),
});

const root = document.getElementById("root");
// The Content Security Policy is a meta tag, which cannot carry frame-ancestors, so the page
// itself declines to run inside a frame of another page.
if (root && window.top !== window.self) {
  root.textContent = "Tidewater does not run inside a frame. Open it in its own tab.";
} else if (root) {
  createRoot(root).render(
    <StrictMode>
      <StoreContext.Provider value={appStore}>
        <ControllerContext.Provider value={controller}>
          <App evidenceUrl={evidenceUrl} />
        </ControllerContext.Provider>
      </StoreContext.Provider>
    </StrictMode>,
  );
}
