// The one color scale for data files: size relative to the target file size, in four classes.
import type { Palette } from "../design/tokens";

export type SizeClass = "tiny" | "small" | "near" | "over";

export interface SizeClassInfo {
  readonly id: SizeClass;
  readonly label: string;
  /** Upper bound of the class as a ratio of the target size. */
  readonly below: number;
}

export const SIZE_CLASSES: readonly SizeClassInfo[] = [
  { id: "tiny", label: "under 1/8 of target", below: 0.125 },
  { id: "small", label: "1/8 to 1/2 of target", below: 0.5 },
  { id: "near", label: "1/2 to 1.5 times target", below: 1.5 },
  { id: "over", label: "over 1.5 times target", below: Number.POSITIVE_INFINITY },
];

export function sizeClass(bytes: number, targetBytes: number): SizeClass {
  const ratio = targetBytes > 0 ? bytes / targetBytes : 0;
  return SIZE_CLASSES.find((c) => ratio < c.below)?.id ?? "over";
}

export function sizeColor(palette: Palette, id: SizeClass): string {
  const colors: Record<SizeClass, string> = {
    tiny: palette.sizeTiny,
    small: palette.sizeSmall,
    near: palette.sizeNear,
    over: palette.sizeOver,
  };
  return colors[id];
}
