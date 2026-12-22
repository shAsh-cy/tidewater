// The header of the site: the name, the sections and pages, and the theme switch.
import type { MouseEvent } from "react";
import { Wordmark } from "../design/water";
import { otherTheme } from "../design/theme";
import type { Theme } from "../design/tokens";
import { document, explorer, HOME } from "./links";

/** The guide of the site is still to come; the README explains the project until then. */
export const GUIDE = document("README.md");

const LINKS: readonly (readonly [string, string])[] = [
  ["How it works", `${HOME}#story`],
  ["Results", `${HOME}#findings`],
  ["Explore", explorer("timelapse")],
  ["Guide", GUIDE],
];

function Links() {
  return LINKS.map(([label, href]) => (
    <a key={label} href={href}>
      {label}
    </a>
  ));
}

/** A link of the menu may lead to a place on this page, so the menu closes. */
function closeMenu({ currentTarget }: MouseEvent<HTMLElement>): void {
  currentTarget.hidePopover();
}

interface SiteHeaderProps {
  readonly theme: Theme;
  readonly onToggleTheme: () => void;
}

export function SiteHeader({ theme, onToggleTheme }: SiteHeaderProps) {
  const other = otherTheme(theme);
  return (
    <header className="site-header">
      <div className="site-wrap site-header__row">
        <a className="site-header__home" href={HOME}>
          <Wordmark />
        </a>
        <nav className="site-header__nav veil" aria-label="Site">
          <Links />
        </nav>
        <button
          type="button"
          className="site-button site-button--quiet site-button--small"
          aria-label={`${other === "dark" ? "Dark" : "Light"} theme`}
          onClick={onToggleTheme}
        >
          {other === "dark" ? "Dark" : "Light"}
        </button>
        <button
          type="button"
          className="site-button site-button--quiet site-button--small site-header__menu-button"
          popoverTarget="site-menu"
        >
          Menu
        </button>
        <nav id="site-menu" className="site-menu" popover="auto" aria-label="Menu" onClick={closeMenu}>
          <Links />
        </nav>
      </div>
    </header>
  );
}
