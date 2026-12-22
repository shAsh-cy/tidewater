// The page the browser tests of the water open. It is not part of the site.
import { createRoot } from "react-dom/client";
import type { Theme } from "../../design/tokens";
import { applyWaterColors, edgeMask } from "../css";
import { Water } from "../water";
import "../water.css";
import { sampleFiles } from "./files";
import "./page.css";
import { TestPage } from "./TestPage";

const root = document.documentElement;
const theme: Theme = new URLSearchParams(location.search).has("dark") ? "dark" : "light";
const water = new Water({
  theme,
  reducedMotion: matchMedia("(prefers-reduced-motion: reduce)").matches,
});
water.setFiles(sampleFiles);
root.dataset.theme = theme;
applyWaterColors(root, theme);
root.style.setProperty("--water-edge", edgeMask());

const showMode = () => {
  root.dataset.mode = water.mode.getSnapshot();
};
water.mode.subscribe(showMode);
showMode();

const container = document.getElementById("root");
if (container) {
  const app = createRoot(container);
  const render = (shown: boolean) => {
    app.render(<TestPage water={shown ? water : null} />);
  };
  Object.assign(window, { water, show: render });
  render(true);
}
