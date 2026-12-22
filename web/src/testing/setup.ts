// Test environment: the browser pieces jsdom lacks, replaced by recorders.
import { cleanup, configure } from "@testing-library/react";
import { afterEach, vi } from "vitest";

/** Observers created by the code under test, so a test can fire a resize. */
export const resizeObservers: { fire: () => void; disconnected: boolean }[] = [];

class ResizeObserverStub {
  readonly #callback: () => void;
  readonly #record: { fire: () => void; disconnected: boolean };

  constructor(callback: () => void) {
    this.#callback = callback;
    this.#record = {
      fire: () => {
        this.#callback();
      },
      disconnected: false,
    };
    resizeObservers.push(this.#record);
  }

  observe(): void {
    // Nothing to observe in jsdom; tests call fire().
  }

  disconnect(): void {
    this.#record.disconnected = true;
  }
}

/** A 2D context that records calls. Property writes are plain assignments. */
export function recordingContext() {
  return {
    setTransform: vi.fn(),
    clearRect: vi.fn(),
    fillRect: vi.fn(),
    strokeRect: vi.fn(),
    beginPath: vi.fn(),
    moveTo: vi.fn(),
    lineTo: vi.fn(),
    stroke: vi.fn(),
    setLineDash: vi.fn(),
    lineDashOffset: 0,
    fillStyle: "",
    strokeStyle: "",
    lineWidth: 1,
  };
}

export const canvasContext = recordingContext();

// The machine is shared; give asynchronous queries room before they count as failures.
configure({ asyncUtilTimeout: 10_000 });

/** Records elements asked to scroll into view; jsdom has no layout and no scrollIntoView. */
export const scrolledIntoView = vi.fn();
Element.prototype.scrollIntoView = scrolledIntoView;

/** jsdom has no layout, so nothing comes into sight. Tests that need it have fakeBrowser. */
class IntersectionObserverStub {
  observe = vi.fn();
  disconnect = vi.fn();
}

vi.stubGlobal("ResizeObserver", ResizeObserverStub);
vi.stubGlobal("IntersectionObserver", IntersectionObserverStub);
HTMLCanvasElement.prototype.toDataURL = () => "data:,";
HTMLCanvasElement.prototype.getContext = (() => canvasContext) as never;

afterEach(() => {
  cleanup();
  resizeObservers.length = 0;
  scrolledIntoView.mockClear();
  for (const value of Object.values(canvasContext)) {
    if (typeof value === "function") value.mockClear();
  }
});
