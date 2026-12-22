// Picks the size of a dither cell from measured frame times, and gives up on motion when the
// largest cell is still too slow.

const SAMPLES = 45;
/** Median frame time in ms above which cells grow: just over one refresh at 60 Hz. */
const SLOW = 21;
/** Median frame time in ms above which the largest cells are too slow to animate. */
const TOO_SLOW = 40;
const LARGEST = 4;

export class QualityControl {
  /** Side of a dither cell in CSS pixels. */
  cell = 2;
  /** Set for good once motion is too slow at the largest cell. */
  still = false;
  #times: number[] = [];

  /** Takes one frame time in ms. Returns true when the cell or the still flag changed. */
  sample(ms: number): boolean {
    this.#times.push(ms);
    if (this.#times.length < SAMPLES) return false;
    const median = this.#times.sort((a, b) => a - b)[SAMPLES >> 1] ?? 0;
    this.#times = [];
    if (this.cell < LARGEST) {
      if (median <= SLOW) return false;
      this.cell += 1;
      return true;
    }
    this.still = median > TOO_SLOW;
    return this.still;
  }
}
