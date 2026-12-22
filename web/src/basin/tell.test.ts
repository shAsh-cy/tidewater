// The sentences of the time-lapse against counts this file makes itself from the documents.
import { describe, expect, it } from "vitest";
import { published } from "../testing/harness";
import { describeFiles, filesOf, partitionLabel, partitionNote, tellFile, tellFrame } from "./tell";

const heal = published("scenarios/tidewater-fragment-and-heal.json", "scenario");
const pressure = published("scenarios/tidewater-merge-pressure.json", "scenario");
const files = (frame: (typeof heal.frames)[number] | undefined) => (frame ? filesOf(frame) : []);

describe("the words of the time-lapse", () => {
  it("tells every frame of every published scenario with the count of its files", () => {
    heal.frames.forEach((frame, i) => {
      expect(tellFrame(heal, i)).toContain(`now opens ${files(frame).length} file`);
    });
    expect(tellFrame(heal, 1)).toBe(
      "A writer added 2 small files. A query over the whole table now opens 3 files.",
    );
    expect(tellFrame(heal, 16)).toMatch(/^Compaction replaced 30 small files with 2 well-sized files\./);
    expect(tellFrame(heal, 17)).toMatch(/^Snapshot expiry deleted 71 files that the table no longer uses\./);
    expect(tellFrame({ ...heal, frames: [] }, 0)).toContain("0 files");
  });

  it("names days, and any other partition by its name", () => {
    expect(partitionLabel("ts_day=2025-12-01")).toBe("1 December");
    expect(partitionLabel("region=eu")).toBe("region=eu");
    expect(partitionNote(heal.frames[0], "ts_day=2025-12-01")).toBe("1 file, 16 KiB");
    expect(partitionNote(heal.frames[0], "ts_day=2025-12-02")).toBe("no files yet");
    expect(
      describeFiles(
        [
          [1, 10, 1, 0, 0],
          [2, 100, 1, 0, 0],
        ],
        100,
      ),
    ).toBe("2 files");
  });

  it("says so when a frame changes no file", () => {
    const still = { ...heal, frames: heal.frames.slice(0, 1).flatMap((frame) => [frame, frame]) };
    expect(tellFrame(still, 1)).toMatch(/^The files of the table did not change\./);
  });

  it("says what a delete file does to the file under the pointer", () => {
    expect(tellFile([1, 100, 5, 0, 0], 1000)).toBe("100 B, 5 rows. Too small. ");
    expect(tellFile([1, 900, 5, 2, 1], 1000)).toContain("1 delete file applies to it, 2 rows hidden.");
    const at = pressure.frames.findIndex((frame) => (frame.step.added_delete_files ?? 0) > 0);
    expect(tellFrame(pressure, at)).toContain("and the delete files that apply to them");
  });
});
