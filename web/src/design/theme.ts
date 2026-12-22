// The theme a page opens in: what the reader chose on any page of the site, or else what the system asks for.
import type { Theme } from "./tokens";

const KEY = "tidewater:theme";

type ThemeWindow = Pick<Window, "localStorage" | "matchMedia">;

/** Storage can be switched off in the browser; the choice then holds for one page. */
function stored(win: ThemeWindow): string | null {
  try {
    return win.localStorage.getItem(KEY);
  } catch {
    return null;
  }
}

export function startingTheme(win: ThemeWindow): Theme {
  const choice = stored(win);
  if (choice === "light" || choice === "dark") return choice;
  return win.matchMedia("(prefers-color-scheme: dark)").matches ? "dark" : "light";
}

export function otherTheme(theme: Theme): Theme {
  return theme === "dark" ? "light" : "dark";
}

export function rememberTheme(win: ThemeWindow, theme: Theme): void {
  try {
    win.localStorage.setItem(KEY, theme);
  } catch {
    // Without storage there is nothing to keep.
  }
}
