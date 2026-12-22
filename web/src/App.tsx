// The explorer: the shell of the site around the view that the address names. Each view is a chunk
// of its own.
import { lazy, Suspense, type ComponentType, type MouseEvent } from "react";
import { useController } from "./app/controller";
import { MAX_REPORT_BYTES } from "./data/parse";
import { StatePanel } from "./design/StatePanel";
import { formatBytes } from "./format/format";
import { explorer } from "./shell/links";
import { SiteFooter } from "./shell/SiteFooter";
import { SiteHeader } from "./shell/SiteHeader";
import { isUserReport } from "./state/selectors";
import { useStore, VIEW_IDS, type UserReport, type ViewId } from "./state/store";

const LOADERS: Readonly<Record<ViewId, () => Promise<{ default: ComponentType }>>> = {
  timelapse: () => import("./basin/LapseView"),
  matrix: () => import("./matrix/MatrixView"),
  cost: () => import("./cost/CostView"),
  bugs: () => import("./bugs/BugsView"),
};
const VIEWS = {
  timelapse: lazy(LOADERS.timelapse),
  matrix: lazy(LOADERS.matrix),
  cost: lazy(LOADERS.cost),
  bugs: lazy(LOADERS.bugs),
};
const LABELS: Readonly<Record<ViewId, string>> = {
  timelapse: "Time-lapse",
  matrix: "Matrix",
  cost: "Cost",
  bugs: "Injected bugs",
};

export function loadView(view: ViewId): Promise<unknown> {
  return LOADERS[view]();
}

/** A press that should open the link in another tab or window is left to the browser. */
const opensElsewhere = (event: MouseEvent) =>
  event.button !== 0 || event.metaKey || event.ctrlKey || event.shiftKey || event.altKey;

function Views() {
  const controller = useController();
  const shown = useStore((s) => s.view);
  return (
    <nav className="views" aria-label="Views of the evidence">
      {VIEW_IDS.map((view) => (
        <a
          key={view}
          href={explorer(view)}
          aria-current={view === shown ? "page" : undefined}
          onClick={(event) => {
            if (opensElsewhere(event)) return;
            event.preventDefault();
            controller.navigate(view);
          }}
        >
          {LABELS[view]}
        </a>
      ))}
    </nav>
  );
}

/** A label around the native file input, which stays in place for the keyboard and for screen readers. */
function FilePicker() {
  const controller = useController();
  return (
    <label className="site-button site-button--quiet site-button--small picker">
      Open your report
      <input
        type="file"
        accept=".json,application/json"
        className="tw-visually-hidden"
        onChange={(event) => {
          const file = event.currentTarget.files?.[0];
          if (file) void controller.openFile(file);
          event.currentTarget.value = "";
        }}
      />
    </label>
  );
}

/** Moves the focus to the views, for a button that goes away when it is pressed. */
function focusViews(): void {
  document.querySelector<HTMLElement>(".views [aria-current]")?.focus();
}

/** Says whose report is shown. A live run must not be taken for the published evidence. */
function Whose({ fileName, source }: Pick<UserReport, "fileName" | "source">) {
  if (!source?.live) {
    return (
      <p>
        <strong>Showing your report:</strong> <code>{fileName}</code>. It stays in your browser and is not
        sent anywhere.
      </p>
    );
  }
  const made = [source.at, source.commit && `commit ${source.commit.slice(0, 7)}`].filter(Boolean).join(", ");
  return (
    <p>
      <strong>Live run on this machine</strong>
      {made ? `, ${made}` : ""}. This is not the published evidence.
    </p>
  );
}

function OwnReport() {
  const controller = useController();
  const user = useStore((s) => s.user);
  if (user === null) return null;
  return (
    <div className={user.source?.live ? "own own--live" : "own"} role="status">
      <Whose {...user} />
      <button
        type="button"
        className="site-button site-button--small"
        onClick={() => {
          controller.backToEvidence();
          focusViews();
        }}
      >
        Back to published evidence
      </button>
    </div>
  );
}

function Refused() {
  const controller = useController();
  const view = useStore((s) => s.view);
  const error = useStore((s) => s.dropError);
  const user = useStore(isUserReport);
  if (!error) return null;
  return (
    <div className="site-wrap">
      <h1 className="tw-visually-hidden">Your report</h1>
      <StatePanel kind="error" title="This report file cannot be shown">
        <p>
          <code>{error.fileName}</code>: {error.reason}
        </p>
        <p>
          The page accepts a Tidewater report document or bundle, as JSON, up to{" "}
          {formatBytes(MAX_REPORT_BYTES)}. Nothing was loaded from this file.
        </p>
        <button
          type="button"
          className="site-button site-button--small"
          onClick={() => {
            controller.navigate(view);
            focusViews();
          }}
        >
          {user ? "Back to your report" : "Close this message"}
        </button>
      </StatePanel>
    </div>
  );
}

export function App() {
  const controller = useController();
  const view = useStore((s) => s.view);
  const theme = useStore((s) => s.theme);
  const failed = useStore((s) => s.dropError !== null);
  const View = VIEWS[view];
  return (
    <div className="page">
      <SiteHeader
        part="explore"
        theme={theme}
        onToggleTheme={() => {
          controller.toggleTheme();
        }}
      />
      <section className="site-wrap explore-bar" aria-label="What is shown">
        <Views />
        <FilePicker />
        <OwnReport />
      </section>
      <main>
        {failed ? (
          <Refused />
        ) : (
          <Suspense fallback={<div className="view-loading" />}>
            <View />
          </Suspense>
        )}
      </main>
      <SiteFooter />
    </div>
  );
}
