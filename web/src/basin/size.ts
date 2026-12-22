// When a file counts as too small, in one place for the pictures and for the words.
import type { FileBox } from "../generated/report";

/** Whether a file is under half the target size. The pictures show such a file as one that needs attention. */
export function isSmall(file: FileBox, target: number): boolean {
  return file[1] < target / 2;
}
