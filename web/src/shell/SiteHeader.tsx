// The header of the site: the name, the sections and pages, and the theme switch.
import type { MouseEvent } from "react";
import { Wordmark } from "./Mark";
import { otherTheme } from "../design/theme";
import type { Theme } from "../design/tokens";
import { explorer, GUIDE, HOME } from "./links";

type Part = "explore" | "guide";

const LINKS: readonly (readonly [string, string, Part?])[] = [
  ["How it works", `${HOME}#story`],
  ["Results", `${HOME}#findings`],
  ["Explore", explorer("timelapse"), "explore"],
  ["Guide", GUIDE, "guide"],
];

function Links({ part }: { part: Part | undefined }) {
  return LINKS.map(([label, href, leadsTo]) => (
    <a key={label} href={href} aria-current={leadsTo !== undefined && leadsTo === part ? "true" : undefined}>
      {label}
    </a>
  ));
}

/** A link of the menu may lead to a place on this page, so the menu closes. */
function closeMenu({ currentTarget }: MouseEvent<HTMLElement>): void {
  currentTarget.hidePopover();
}

interface MenuProps {
  readonly part: Part | undefined;
  readonly onMenu: ((open: boolean) => void) | undefined;
}

/** The links on a phone. */
function Menu({ part, onMenu }: MenuProps) {
  return (
    <>
      <button
        type="button"
        className="site-button site-button--quiet site-button--small site-header__menu-button"
        popoverTarget="site-menu"
      >
        Menu
      </button>
      <nav
        id="site-menu"
        className="site-menu"
        popover="auto"
        aria-label="Menu"
        onClick={closeMenu}
        onToggle={(event) => {
          onMenu?.(event.newState === "open");
        }}
      >
        <Links part={part} />
      </nav>
    </>
  );
}

interface SiteHeaderProps {
  readonly theme: Theme;
  readonly onToggleTheme: () => void;
  /** The part of the site this page belongs to. */
  readonly part?: Part;
  /** Hears when the menu of a phone opens and closes. */
  readonly onMenu?: (open: boolean) => void;
}

export function SiteHeader({ theme, onToggleTheme, part, onMenu }: SiteHeaderProps) {
  const other = otherTheme(theme);
  return (
    <header className="site-header">
      <div className="site-wrap site-header__row">
        <a className="site-header__home" href={HOME}>
          <Wordmark />
        </a>
        <nav className="site-header__nav veil" aria-label="Site">
          <Links part={part} />
        </nav>
        <button
          type="button"
          className="site-button site-button--quiet site-button--small"
          aria-label={`${other === "dark" ? "Dark" : "Light"} theme`}
          onClick={onToggleTheme}
        >
          {other === "dark" ? "Dark" : "Light"}
        </button>
        <Menu part={part} onMenu={onMenu} />
      </div>
    </header>
  );
}
