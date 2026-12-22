import { expect, it, vi } from "vitest";
import { showFrameTimes } from "./fps";

it("shows the median and the 95th percentile of the last sixty frames", () => {
  let run: FrameRequestCallback = () => undefined;
  vi.stubGlobal("requestAnimationFrame", (callback: FrameRequestCallback) => {
    run = callback;
    return 1;
  });
  vi.spyOn(performance, "now").mockReturnValue(0);
  showFrameTimes(window);
  let now = 0;
  for (let i = 0; i < 60; i += 1) run((now += i < 50 ? 10 : 30));
  expect(document.querySelector(".fps")?.textContent).toBe("frame 10.0 ms, 95th percentile 30.0 ms");
  vi.unstubAllGlobals();
});
