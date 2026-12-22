// The guide as HTML, for the build (scripts/prerender.ts). It never runs in a browser.
import { renderToString } from "react-dom/server";
import { GuidePage } from "./page";

export const html = (): string => renderToString(<GuidePage />);
