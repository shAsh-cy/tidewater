// Test environment: the browser pieces jsdom lacks, replaced by recorders.
import { cleanup, configure } from "@testing-library/react";
import { afterEach, vi } from "vitest";

/** Observers created by the code under test, so a test can fire a resize. */
export const resizeObservers: { fire: () => void }[] = [];

class ResizeObserverStub {
  readonly #callback: () => void;

  constructor(callback: () => void) {
    this.#callback = callback;
    resizeObservers.push({
      fire: () => {
        this.#callback();
      },
    });
  }

  observe(): void {
    // Nothing to observe in jsdom; tests call fire().
  }

  disconnect(): void {
    // Nothing held.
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
    rect: vi.fn(),
    clip: vi.fn(),
    stroke: vi.fn(),
    save: vi.fn(),
    restore: vi.fn(),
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

vi.stubGlobal("ResizeObserver", ResizeObserverStub);
HTMLCanvasElement.prototype.getContext = (() => canvasContext) as never;

afterEach(() => {
  cleanup();
  resizeObservers.length = 0;
  scrolledIntoView.mockClear();
  for (const value of Object.values(canvasContext)) {
    if (typeof value === "function") value.mockClear();
  }
});
