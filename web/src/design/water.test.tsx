import { render } from "@testing-library/react";
import { describe, expect, it } from "vitest";
import {
  Backdrop,
  faviconHref,
  Mark,
  MARK_LINES,
  StillWater,
  TideGauge,
  WaveDivider,
  wavePath,
  WaveShimmer,
  Wordmark,
} from "./water";

describe("wavePath", () => {
  it("draws half waves of the given length around the middle line, with wavelengths to spare", () => {
    const d = wavePath(96, 48, 2, 0, 4);
    expect(d.startsWith("M0 4q12 -4 24 0")).toBe(true);
    // 96 px and two spare wavelengths are eight half waves: the first is the q, the rest are t.
    expect(d.match(/t24 0/g)).toHaveLength(7);
  });

  it("shifts left by the phase, a share of one wavelength", () => {
    expect(wavePath(96, 48, 2, 0.25, 4).startsWith("M-12 4")).toBe(true);
    expect(wavePath(96, 48, 2, 1.25, 4).startsWith("M-12 4")).toBe(true);
    expect(wavePath(96, 48, 2, -0.75).startsWith("M-12 0")).toBe(true);
  });
});

describe("mark", () => {
  it("is three stacked wave lines, hidden from assistive technology", () => {
    const { container } = render(<Mark />);
    expect(container.querySelector("svg")?.getAttribute("aria-hidden")).toBe("true");
    expect([...container.querySelectorAll("path")].map((p) => p.getAttribute("d"))).toEqual(MARK_LINES);
    expect(MARK_LINES).toHaveLength(3);
  });

  it("sets the name beside the mark", () => {
    const { container } = render(<Wordmark />);
    expect(container.textContent).toBe("Tidewater");
    expect(container.querySelector(".tw-mark")).not.toBeNull();
  });

  it("draws the same lines into the page icon", () => {
    const href = faviconHref();
    expect(href.startsWith("data:image/svg+xml,")).toBe(true);
    const svg = decodeURIComponent(href.slice("data:image/svg+xml,".length));
    for (const line of MARK_LINES) expect(svg).toContain(`<path d="${line}"/>`);
  });
});

describe("WaveDivider", () => {
  it("is one decorative line with no drawing wider than its box, still unless asked to drift", () => {
    const { container } = render(<WaveDivider />);
    const box = container.querySelector(".tw-wave");
    expect(box?.getAttribute("aria-hidden")).toBe("true");
    expect(box?.hasAttribute("data-loop")).toBe(false);
    expect(container.querySelectorAll(".tw-wave__line")).toHaveLength(1);
    expect(container.querySelectorAll("svg, path")).toHaveLength(0);
  });

  it("is marked as a loop when it drifts", () => {
    const { container } = render(<WaveDivider drift className="strip__wave" />);
    const box = container.querySelector(".tw-wave");
    expect(box?.className).toBe("tw-wave tw-wave--drift strip__wave");
    expect(box?.hasAttribute("data-loop")).toBe(true);
  });
});

describe("TideGauge", () => {
  function gauge(fraction: number | null) {
    return render(
      <TideGauge fraction={fraction} label="Table health" value="25%" note="of bytes" className="x" />,
    ).container;
  }

  it("draws the fraction as a level from the bottom and states label, value and note as text", () => {
    const container = gauge(0.25);
    const water = container.querySelector(".tw-gauge__water");
    expect(water?.getAttribute("height")).toBe("10");
    expect(water?.getAttribute("y")).toBe("30");
    expect(container.querySelector(".tw-gauge__surface")?.getAttribute("y1")).toBe("30");
    expect(container.querySelector(".tw-gauge__glass")?.getAttribute("aria-hidden")).toBe("true");
    expect(container.querySelector(".tw-gauge__label")?.textContent).toBe("Table health");
    expect(container.querySelector(".tw-gauge__value")?.textContent).toBe("25%");
    expect(container.querySelector(".tw-gauge__note")?.textContent).toBe("of bytes");
    expect(container.querySelector(".tw-gauge")?.className).toBe("tw-gauge x");
  });

  it("keeps the level inside the glass", () => {
    expect(gauge(1.4).querySelector(".tw-gauge__water")?.getAttribute("height")).toBe("40");
    expect(gauge(-1).querySelector(".tw-gauge__water")?.getAttribute("height")).toBe("0");
  });

  it("draws no surface for a value that does not exist", () => {
    expect(gauge(null).querySelector(".tw-gauge__surface")).toBeNull();
    expect(gauge(0).querySelector(".tw-gauge__surface")).not.toBeNull();
  });

  it("needs no class of its own", () => {
    const { container } = render(<TideGauge fraction={1} label="a" value="b" note="c" />);
    expect(container.querySelector(".tw-gauge")?.className).toBe("tw-gauge");
  });
});

it("draws the pictures of the empty and loading states and the backdrop as decoration", () => {
  const { container } = render(
    <>
      <StillWater />
      <WaveShimmer />
      <Backdrop />
    </>,
  );
  expect(container.querySelector(".tw-still")?.getAttribute("aria-hidden")).toBe("true");
  expect(container.querySelector(".tw-shimmer")?.getAttribute("aria-hidden")).toBe("true");
  expect(container.querySelector(".tw-shimmer")?.hasAttribute("data-loop")).toBe(true);
  expect(container.querySelectorAll(".tw-shimmer .tw-wave")).toHaveLength(3);
  expect(container.querySelector(".tw-backdrop")?.getAttribute("aria-hidden")).toBe("true");
  expect(container.querySelectorAll(".tw-backdrop path")).toHaveLength(2);
});
