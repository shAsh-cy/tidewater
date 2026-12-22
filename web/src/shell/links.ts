// The addresses the pages of the site share.
import type { ViewId } from "../state/store";
import { GUIDE_PAGE, VIEW_PAGES } from "./pages";

export const HOME = import.meta.env.BASE_URL;

/** The explorer, open on one of its views. */
export function explorer(view: ViewId): string {
  return HOME + VIEW_PAGES[view].path;
}

export const GUIDE = HOME + GUIDE_PAGE.path;

/** A published evidence file. */
export function evidenceFile(path: string): string {
  return `${HOME}evidence/${path}`;
}

export const REPOSITORY = "https://github.com/shAsh-cy/tidewater";

/** A document of the repository. */
export function document(path: string): string {
  return `${REPOSITORY}/blob/main/${path}`;
}
