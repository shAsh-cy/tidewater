// Writes the head of every page: one Content Security Policy, the title, the description, the fonts
// and what a link to the page shows elsewhere.
import type { HtmlTagDescriptor, Plugin } from "vite";
import { PAGES, type Page } from "../src/shell/pages.ts";

const POLICY =
  "default-src 'none'; script-src 'self'; style-src 'self'; img-src 'self' data:; font-src 'self'; connect-src 'self'; base-uri 'none'; form-action 'none'";
const FONTS = ["Anybody-Display", "HankenGrotesk-Variable"].map((name) => `/src/design/fonts/${name}.woff2`);

/** Files of the pages, for the build. */
export const PAGE_FILES = PAGES.map(({ path }) => `${path}index.html`);

/** Pages that show a link want a full address. The build knows the one of the site only when it is told. */
const ORIGIN = (process.env.TIDEWATER_SITE_URL ?? "").replace(/\/$/, "");

const meta = (attrs: Record<string, string>): HtmlTagDescriptor => ({ tag: "meta", attrs });

export function head({ path, title, description }: Page, base: string): HtmlTagDescriptor[] {
  const address = `${ORIGIN}${base}`;
  const shared = {
    "og:type": "website",
    "og:site_name": "Tidewater",
    "og:title": title,
    "og:description": description,
    "og:image": `${address}share.png`,
    "og:image:alt": "The words Does table maintenance lose your data? above a sea with small orange files",
    ...(ORIGIN ? { "og:url": `${address}${path}` } : {}),
  };
  return [
    meta({ charset: "UTF-8" }),
    meta({ name: "viewport", content: "width=device-width, initial-scale=1.0" }),
    meta({ "http-equiv": "Content-Security-Policy", content: POLICY }),
    { tag: "title", children: title },
    meta({ name: "description", content: description }),
    ...Object.entries(shared).map(([property, content]) => meta({ property, content })),
    meta({ name: "twitter:card", content: "summary_large_image" }),
    ...FONTS.map((href) => ({
      tag: "link",
      attrs: { rel: "preload", href, as: "font", type: "font/woff2", crossorigin: true },
    })),
  ];
}

export function pageHeads(): Plugin {
  let base = "/";
  return {
    name: "tidewater:heads",
    configResolved: (config) => {
      base = config.base;
    },
    transformIndexHtml: {
      order: "pre",
      handler: (_, { path }) => {
        const page = PAGES.find((p) => `/${p.path}index.html` === path);
        if (!page) throw new Error(`${path} is not in src/shell/pages.ts`);
        return head(page, base);
      },
    },
  };
}
