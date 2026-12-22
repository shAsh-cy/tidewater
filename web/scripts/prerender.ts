// Puts the landing page into the HTML that is served, and the colours of both themes into a style
// sheet. A reader on a slow network, or without JavaScript, has the text at once, and React takes
// the same elements over. Both come from the code that runs in the browser, so nothing is written twice.
import react from "@vitejs/plugin-react";
import { createServer, type Plugin, type ViteDevServer } from "vite";
import { applyTheme, type Theme } from "../src/design/tokens.ts";
import { applyWaterColors } from "../src/water/css.ts";
import { landingEvidence } from "./landing-evidence.ts";

const STYLE = "virtual:theme.css";
const EMPTY = '<div id="root"></div>';

/** The custom properties of a theme, written by the functions that write them in the browser. */
function declarations(theme: Theme): string {
  const lines: string[] = [];
  const setProperty = (name: string, value: string) => lines.push(`${name}: ${value};`);
  const root = { dataset: {}, style: { setProperty } } as unknown as HTMLElement;
  applyTheme(root, theme);
  applyWaterColors(root, theme);
  return `:root { ${lines.join(" ")} }`;
}

export function themeCss(): string {
  return `${declarations("light")} @media (prefers-color-scheme: dark) { ${declarations("dark")} }`;
}

async function render(server: ViteDevServer): Promise<string> {
  const page = (await server.ssrLoadModule("/src/landing/prerender.tsx")) as { landingHtml: () => string };
  return page.landingHtml();
}

/** Renders with a server of its own, because a build has none that could load the page. */
async function renderInBuild(root: string, base: string, evidence: string): Promise<string> {
  const server = await createServer({
    root,
    base,
    configFile: false,
    logLevel: "error",
    appType: "custom",
    server: { middlewareMode: true, ws: false, watch: null },
    optimizeDeps: { noDiscovery: true },
    plugins: [react(), landingEvidence(evidence)],
  });
  try {
    return await render(server);
  } finally {
    await server.close();
  }
}

export function prerender(evidence: string): Plugin {
  let place = { root: "", base: "/" };
  return {
    name: "tidewater:prerender",
    configResolved: ({ root, base }) => {
      place = { root, base };
    },
    resolveId: (id) => (id === STYLE ? `\0${STYLE}` : null),
    load: (id) => (id === `\0${STYLE}` ? themeCss() : null),
    transformIndexHtml: async (html, { path, server }) => {
      if (path !== "/index.html") return html;
      if (!html.includes(EMPTY)) throw new Error("index.html has no place for the landing page");
      const page = server ? await render(server) : await renderInBuild(place.root, place.base, evidence);
      return html.replace(EMPTY, () => `<div id="root">${page}</div>`);
    },
  };
}
