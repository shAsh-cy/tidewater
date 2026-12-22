// The footer of the site. On the landing page the deep water is behind it.
import type { Ref } from "react";
import { evidenceFile, REPOSITORY, document } from "./links";
import { GUIDE } from "./SiteHeader";

const LINKS: readonly (readonly [string, string])[] = [
  ["Source code", REPOSITORY],
  ["All evidence, one file", evidenceFile("bundle.json")],
  ["Guide", GUIDE],
  ["Limitations", document("README.md#limitations")],
];

export function SiteFooter({ ref }: { ref?: Ref<HTMLElement> }) {
  return (
    <footer className="site-footer" ref={ref}>
      <div className="site-wrap site-footer__row">
        <p className="site-footer__line veil veil--deep">
          Check the engine before you trust it with a table.
        </p>
        <nav className="site-footer__links veil veil--deep" aria-label="More about the project">
          {LINKS.map(([label, href]) => (
            <a key={label} href={href}>
              {label}
            </a>
          ))}
        </nav>
      </div>
    </footer>
  );
}
