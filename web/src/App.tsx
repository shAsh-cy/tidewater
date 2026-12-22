// The page shell: header, evidence strip, view tabs and the selected view.
import { lazy, Suspense } from "react";
import { useController } from "./app/controller";
import { Button, panelId, StatePanel, tabId, Tabs, Toggle, type TabItem } from "./design/components";
import { Icon } from "./design/icons";
import { Backdrop, WaveDivider, Wordmark } from "./design/water";
import { HeroView } from "./hero/HeroView";
import { MAX_REPORT_BYTES } from "./data/parse";
import { formatBytes } from "./format/format";
import { EvidenceStrip } from "./shell/EvidenceStrip";
import { HOME } from "./shell/links";
import { isUserReport } from "./state/selectors";
import { useStore, type ViewId } from "./state/store";

// The hero ships in the first script; the other views load when first opened.
const MatrixView = lazy(() => import("./matrix/MatrixView"));
const CostView = lazy(() => import("./cost/CostView"));
const TeethView = lazy(() => import("./teeth/TeethView"));

const VIEWS: readonly TabItem<ViewId>[] = [
  { id: "timelapse", label: "Time-lapse" },
  { id: "matrix", label: "Matrix" },
  { id: "cost", label: "Cost" },
  { id: "teeth", label: "Injected bugs" },
];

function FilePicker() {
  const controller = useController();
  return (
    <label className="tw-button tw-button--default app__file" data-ripple="">
      <Icon name="file" />
      <span>Open a report file</span>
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

function UserBanner() {
  const controller = useController();
  const fileName = useStore((s) => s.user?.fileName ?? null);
  if (fileName === null) return null;
  return (
    <div className="app__user" role="status">
      <p>
        <strong>Showing your report:</strong> <code>{fileName}</code>.{" "}
        <span className="app__user-long">
          Every view below reads this file instead of the published evidence. It stays in your browser and is
          not sent anywhere.
        </span>
        <span className="app__user-short">Not sent anywhere.</span>
      </p>
      <Button
        icon="back"
        onClick={() => {
          controller.backToEvidence();
        }}
      >
        Back to published evidence
      </Button>
    </div>
  );
}

function DropError() {
  const controller = useController();
  const error = useStore((s) => s.dropError);
  const user = useStore(isUserReport);
  if (!error) return null;
  return (
    <StatePanel kind="error" title="This report file cannot be shown">
      <p>
        <code>{error.fileName}</code>: {error.reason}
      </p>
      <p>
        The page accepts a Tidewater report document or bundle, as JSON, up to {formatBytes(MAX_REPORT_BYTES)}
        .
      </p>
      <p>
        Nothing was loaded from this file.{" "}
        {user
          ? "The report you opened before it is still shown."
          : "The summary above and the other tabs still show the published evidence."}
      </p>
      <Button
        {...(user ? { icon: "back" as const } : {})}
        onClick={() => {
          controller.backToEvidence();
        }}
      >
        {user ? "Back to published evidence" : "Close this message"}
      </Button>
    </StatePanel>
  );
}

function CurrentView({ view }: { view: ViewId }) {
  if (view === "timelapse") return <HeroView />;
  return (
    <Suspense fallback={<StatePanel kind="loading" title="Loading the view" />}>
      {view === "matrix" ? <MatrixView /> : view === "cost" ? <CostView /> : <TeethView />}
    </Suspense>
  );
}

function Header() {
  const controller = useController();
  const theme = useStore((s) => s.theme);
  return (
    <header className="app__header">
      <div className="app__brand">
        <h1>
          <a className="app__home" href={HOME}>
            <Wordmark />
          </a>
        </h1>
        <p>Conformance and cost evidence for Apache Iceberg table maintenance</p>
      </div>
      <div className="app__actions">
        <FilePicker />
        <Toggle
          label="Dark theme"
          icon={theme === "dark" ? "moon" : "sun"}
          checked={theme === "dark"}
          onChange={() => {
            controller.toggleTheme();
          }}
        />
      </div>
    </header>
  );
}

function Footer() {
  return (
    <footer className="app__footer">
      <WaveDivider />
      <p>
        Static page. It reads generated files under <code>evidence/</code> or a report you open here, and has
        no backend. You can also drop a report file anywhere on the page.
      </p>
      <p>
        An ADR number in a text names a decision record under <code>docs/adr</code> in the repository.
      </p>
    </footer>
  );
}

export function App({ evidenceUrl }: { evidenceUrl: string }) {
  const controller = useController();
  const view = useStore((s) => s.view);
  const failed = useStore((s) => s.dropError !== null);
  return (
    <div className="app">
      <Header />
      <UserBanner />
      <EvidenceStrip evidenceUrl={evidenceUrl} />
      <nav className="app__nav" aria-label="Views">
        <Tabs
          label="Views"
          idPrefix="view"
          tabs={VIEWS}
          selected={view}
          onSelect={(id) => {
            controller.navigate(id);
          }}
        />
      </nav>
      <main>
        <div
          role="tabpanel"
          id={panelId("view", view)}
          aria-labelledby={tabId("view", view)}
          className="app__main"
        >
          {failed ? <DropError /> : <CurrentView view={view} />}
        </div>
      </main>
      <Footer />
      <Backdrop />
    </div>
  );
}
