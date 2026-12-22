// The frame time of the page in the corner of the screen, for a look at a real machine: open /?fps.
const SAMPLE = 60;

/** Shows the median and the 95th percentile of the last frames, in milliseconds. */
export function showFrameTimes(win: Window): void {
  const box = win.document.createElement("output");
  box.className = "fps";
  win.document.body.append(box);
  let times: number[] = [];
  let last = win.performance.now();
  const tick = (now: number) => {
    times.push(now - last);
    last = now;
    if (times.length === SAMPLE) {
      times.sort((a, b) => a - b);
      const at = (share: number) => (times[Math.floor(SAMPLE * share)] ?? 0).toFixed(1);
      box.textContent = `frame ${at(0.5)} ms, 95th percentile ${at(0.95)} ms`;
      times = [];
    }
    win.requestAnimationFrame(tick);
  };
  win.requestAnimationFrame(tick);
}
