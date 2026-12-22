// The time-lapse of the published scenario: small writes for two days, then one compaction.
import type { BasinSource } from "../basin/BasinView";
import { Lapse } from "../basin/Lapse";
import { partitionNames } from "../basin/plan";
import { plural } from "../format/format";
import type { Scenario } from "../generated/report";
import { evidenceFile, explorer } from "../shell/links";
import { Absent, Section } from "../shell/Section";
import type { LandingController } from "./controller";
import { useStore } from "./store";

export interface LapseData {
  readonly scenario: Scenario;
  readonly source: BasinSource;
}

function Player({ scenario, source, controller }: LapseData & { controller: LandingController }) {
  const { frame, playing } = useStore((s) => s.lapse);
  return (
    <>
      <Lapse
        scenario={scenario}
        source={source}
        frame={frame}
        playing={playing}
        onPlay={() => {
          controller.togglePlaying();
        }}
        onFrame={(next) => {
          controller.showFrame(next);
        }}
      />
      <p className="source">
        Recorded from the test scenario {scenario.title}, with small test files.{" "}
        <a href={explorer("timelapse")}>Open it in the explorer</a> or read{" "}
        <a href={evidenceFile(`scenarios/${scenario.engine}-${scenario.name}.json`)}>the data</a>.
      </p>
    </>
  );
}

export function LapseSection({
  data,
  controller,
}: {
  data: LapseData | null;
  controller: LandingController;
}) {
  const days = data ? partitionNames(data.scenario).length : 0;
  const span = days === 2 ? "Two days of small" : days > 0 ? `${plural(days, "day")} of small` : "Small";
  return (
    <Section
      id="lapse"
      depth={1}
      title={`${span} writes, then one compaction`}
      lead="Each basin holds one day of data. Each block is a file, drawn to its size in bytes. Merging small files into large ones is called compaction."
    >
      {data ? (
        <Player {...data} controller={controller} />
      ) : (
        <Absent what="The time-lapse" command="make demo" />
      )}
    </Section>
  );
}
