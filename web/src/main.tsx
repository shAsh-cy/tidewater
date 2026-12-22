import { StrictMode } from "react";
import { createRoot } from "react-dom/client";
import "virtual:theme.css";
import { App, loadView } from "./App";
import { bootstrap } from "./app/bootstrap";
import { ControllerContext } from "./app/controller";
import { VALIDATORS } from "./data/validators";
import "./explore/index.css";
import { openPage } from "./shell/page";
import { appStore, StoreContext } from "./state/store";

openPage((root) => {
  const controller = bootstrap({
    store: appStore,
    window,
    evidenceUrl: `${import.meta.env.BASE_URL}evidence/`,
    validators: VALIDATORS,
  });
  // Asked for beside the evidence, not after the page has been put together.
  void loadView(appStore.getSnapshot().view);
  createRoot(root).render(
    <StrictMode>
      <StoreContext.Provider value={appStore}>
        <ControllerContext.Provider value={controller}>
          <App />
        </ControllerContext.Provider>
      </StoreContext.Provider>
    </StrictMode>,
  );
});
