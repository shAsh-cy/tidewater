// Puts the landing page and the guide into the HTML that is served, and the colours of both themes into a style
// sheet. A reader on a slow network, or without JavaScript, has the text at once, and React takes
// the same elements over. Both come from the code that runs in the browser, so nothing is written twice.
import react from "@vitejs/plugin-react";
import { createServer, type Plugin, type ViteDevServer } from "vite";
import { applyTheme, type Theme } from "../src/design/tokens.ts";
import { applyWaterColors } from "../src/water/css.ts";
import { guide } from "./guide.ts";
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

/** The pages that are written into their HTML, with the module that renders each. */
const RENDERED: Readonly<Record<string, string>> = {
  "/index.html": "/src/landing/prerender.tsx",
  "/guide/index.html": "/src/guide/prerender.tsx",
};

/** What the pages read while they are rendered. */
interface Sources {
  readonly evidence: string;
  readonly guide: string;
}

async function render(server: ViteDevServer, module: string): Promise<string> {
  const page = (await server.ssrLoadModule(module)) as { html: () => string };
  return page.html();
}

/** Renders with a server of its own, because a build has none that could load the page. */
async function renderInBuild(place: Place, sources: Sources, module: string): Promise<string> {
  const server = await createServer({
    ...place,
    configFile: false,
    logLevel: "error",
    appType: "custom",
    server: { middlewareMode: true, ws: false, watch: null },
    optimizeDeps: { noDiscovery: true },
    plugins: [react(), landingEvidence(sources.evidence), guide(sources.guide)],
  });
  try {
    return await render(server, module);
  } finally {
    await server.close();
  }
}

interface Place {
  readonly root: string;
  readonly base: string;
}

export function prerender(sources: Sources): Plugin {
  let place: Place = { root: "", base: "/" };
  return {
    name: "tidewater:prerender",
    configResolved: ({ root, base }) => {
      place = { root, base };
    },
    resolveId: (id) => (id === STYLE ? `\0${STYLE}` : null),
    load: (id) => (id === `\0${STYLE}` ? themeCss() : null),
    transformIndexHtml: async (html, { path, server }) => {
      const module = RENDERED[path];
      if (module === undefined) return html;
      if (!html.includes(EMPTY)) throw new Error(`${path} has no place for the page`);
      const page = await (server ? render(server, module) : renderInBuild(place, sources, module));
      return html.replace(EMPTY, () => `<div id="root">${page}</div>`);
    },
  };
}
