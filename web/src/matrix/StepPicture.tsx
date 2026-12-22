// What one step of a run did to the files: a box for each one that came or went. A playback holds
// counts and not sizes, so all boxes are the same.
import { plural } from "../format/format";
import { changesFiles } from "../format/narrate";
import type { Step } from "../generated/report";

type Count =
  | "added_data_files"
  | "added_delete_files"
  | "removed_data_files"
  | "removed_delete_files"
  | "deleted_objects";

const CHANGES: readonly { count: Count; kind: string; name: string; end: string }[] = [
  { count: "added_data_files", kind: "data", name: "data file", end: "added" },
  { count: "added_delete_files", kind: "delete", name: "delete file", end: "added" },
  { count: "removed_data_files", kind: "gone", name: "data file", end: "taken out of the table" },
  { count: "removed_delete_files", kind: "gone", name: "delete file", end: "taken out of the table" },
  { count: "deleted_objects", kind: "erased", name: "file", end: "deleted from storage" },
];

const WHO: Readonly<Record<Step["lane"], string>> = {
  writer: "A writer",
  maintainer: "Maintenance",
  storage: "The test harness",
};

/** More boxes than this are not counted by eye, and the number beside them says it. */
const MOST_BOXES = 40;

export function StepPicture({ step }: { step: Step }) {
  const changes = changesFiles(step) ? CHANGES.filter(({ count }) => (step[count] ?? 0) > 0) : [];
  return (
    <div className="step">
      <p className="step__who">{WHO[step.lane]}</p>
      {changes.map(({ count, kind, name, end }) => (
        <p key={count} className="step__change">
          <span className="step__boxes" aria-hidden="true">
            {Array.from({ length: Math.min(step[count] ?? 0, MOST_BOXES) }, (_, i) => (
              <i key={i} className={`step__box step__box--${kind}`} />
            ))}
          </span>
          {plural(step[count] ?? 0, name)} {end}
        </p>
      ))}
      {changes.length === 0 ? <p className="step__change">No file of the table changed.</p> : null}
    </div>
  );
}
