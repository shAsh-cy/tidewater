// Every page of the site: its path under the root, its title and its description. The build writes
// them into the HTML (scripts/pages.ts), and the explorer changes its title when it changes its view.
import type { ViewId } from "../state/store";

export interface Page {
  readonly path: string;
  readonly title: string;
  readonly description: string;
}

export const VIEW_PAGES: Readonly<Record<ViewId, Page>> = {
  timelapse: {
    path: "explore/",
    title: "Time-lapse of a table - Tidewater",
    description:
      "Watch the files of an Apache Iceberg table pile up as writers commit, and see maintenance merge them.",
  },
  matrix: {
    path: "explore/matrix/",
    title: "Test runs of every engine - Tidewater",
    description:
      "Every maintenance engine in every test scenario, with the result of each run and a replay of its steps.",
  },
  cost: {
    path: "explore/cost/",
    title: "What maintenance costs - Tidewater",
    description:
      "Requests and dollars of each maintenance operation on an Apache Iceberg table: predicted, measured, and when a compaction pays for itself.",
  },
  bugs: {
    path: "explore/bugs/",
    title: "Bugs planted on purpose - Tidewater",
    description:
      "Mistakes put into a maintenance engine on purpose, and which check of Tidewater caught each.",
  },
};

const LANDING: Page = {
  path: "",
  title: "Tidewater: does table maintenance lose your data?",
  description:
    "Tidewater tests the programs that maintain Apache Iceberg tables: it runs them against live writers, crashes and lost replies, then checks every row.",
};

export const GUIDE_PAGE: Page = {
  path: "guide/",
  title: "Guide for beginners - Tidewater",
  description: "What an Apache Iceberg table is, why it needs maintenance, and how Tidewater tests it.",
};

export const PAGES: readonly Page[] = [LANDING, ...Object.values(VIEW_PAGES), GUIDE_PAGE];
