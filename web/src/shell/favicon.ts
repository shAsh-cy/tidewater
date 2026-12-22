import { faviconHref } from "../design/water";

/** The page icon is the mark of the header, drawn from the same lines. */
export function installFavicon(doc: Document): void {
  const link = doc.createElement("link");
  link.rel = "icon";
  link.type = "image/svg+xml";
  link.href = faviconHref();
  doc.head.append(link);
}
