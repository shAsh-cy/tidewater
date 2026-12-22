import { hydrateRoot } from "react-dom/client";
import "virtual:theme.css";
import { startingTheme } from "../design/theme";
import { dressPage, followTheme, openPage } from "../shell/page";
import "./index.css";
import { GuidePage, guideStore } from "./page";

openPage((root) => {
  guideStore.update(() => ({ theme: startingTheme(window) }));
  followTheme(guideStore, window);
  dressPage(window);
  hydrateRoot(root, <GuidePage />);
});
