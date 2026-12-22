// Sample files for tests: two partitions of fifteen small files, and one merged file each.
import type { FileGroup } from "../files";

const small = Array.from({ length: 15 }, (_, i) => (10 + (i % 5)) * 1024);
const group: FileGroup = { small, merged: [small.reduce((a, b) => a + b, 0)] };

export const sampleFiles: readonly FileGroup[] = [group, group];
