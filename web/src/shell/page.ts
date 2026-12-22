// What every page of the site does when it opens: its colours, its icon and its section edges.
import { rememberTheme } from "../design/theme";
import { applyTheme, type Theme } from "../design/tokens";
import type { Store } from "../state/external";
import { applyWaterColors, deepImage, edgeMask } from "../water/css";
import { installFavicon } from "./favicon";

/** Shows the theme of the store, now and when it changes, and keeps the choice for the next page. */
export function followTheme<S extends { readonly theme: Theme }>(
  store: Store<S>,
  win: Window,
  changed?: (theme: Theme) => void,
): void {
  const root = win.document.documentElement;
  let shown = store.getSnapshot().theme;
  const show = () => {
    applyTheme(root, shown);
    applyWaterColors(root, shown);
    root.style.setProperty("--water-deep", deepImage(shown));
  };
  show();
  store.subscribe(() => {
    const { theme } = store.getSnapshot();
    if (theme === shown) return;
    shown = theme;
    show();
    rememberTheme(win, theme);
    changed?.(theme);
  });
}

export function dressPage(win: Window): void {
  win.document.documentElement.style.setProperty("--water-edge", edgeMask());
  installFavicon(win.document);
}

/** Starts a page in its root element. An address with ?fps also shows the time of its frames. */
export function openPage(start: (root: HTMLElement) => void): void {
  const root = document.getElementById("root");
  if (!root) return;
  // The Content Security Policy is a meta tag, which cannot carry frame-ancestors, so the page
  // itself declines to run inside a frame of another page.
  if (window.top !== window.self) {
    root.textContent = "Tidewater does not run inside a frame. Open it in its own tab.";
    return;
  }
  start(root);
  if (new URLSearchParams(location.search).has("fps")) {
    void import("./fps").then(({ showFrameTimes }) => {
      showFrameTimes(window);
    });
  }
}
