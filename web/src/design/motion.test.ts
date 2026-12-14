import { afterEach, expect, it, vi } from "vitest";
import { installLoopGuard, installRipple, spawnRipple } from "./motion";

afterEach(() => {
  vi.unstubAllGlobals();
  vi.restoreAllMocks();
  document.body.replaceChildren();
  document.documentElement.removeAttribute("data-page-hidden");
});

it("adds a ring at a point of the host and removes it when it has faded", () => {
  const host = document.createElement("button");
  spawnRipple(host, 12.4, 7.6, 80.2);
  const ring = host.querySelector<HTMLElement>(".tw-ripple");
  expect(ring?.getAttribute("aria-hidden")).toBe("true");
  expect(ring?.style.getPropertyValue("--tw-ripple-x")).toBe("12px");
  expect(ring?.style.getPropertyValue("--tw-ripple-y")).toBe("8px");
  expect(ring?.style.getPropertyValue("--tw-ripple-size")).toBe("81px");
  ring?.dispatchEvent(new Event("animationend"));
  expect(host.querySelector(".tw-ripple")).toBeNull();
});

function press(target: EventTarget, x: number, y: number): void {
  target.dispatchEvent(new MouseEvent("pointerdown", { bubbles: true, clientX: x, clientY: y }));
}

it("answers a press on a marked control with one ring from the pointer position", () => {
  let allowed = true;
  installRipple(document, () => allowed);
  const button = document.createElement("button");
  button.setAttribute("data-ripple", "");
  const label = document.createElement("span");
  button.append(label);
  const plain = document.createElement("button");
  const off = document.createElement("button");
  off.setAttribute("data-ripple", "");
  off.disabled = true;
  document.body.append(button, plain, off);
  button.getBoundingClientRect = () => ({ left: 10, top: 20, width: 100, height: 40 }) as DOMRect;

  press(label, 30, 30);
  const ring = button.querySelector<HTMLElement>(".tw-ripple");
  expect(ring?.style.getPropertyValue("--tw-ripple-x")).toBe("20px");
  expect(ring?.style.getPropertyValue("--tw-ripple-y")).toBe("10px");
  // The farthest corner is 80 px right and 30 px down, so the ring grows to twice that distance.
  expect(ring?.style.getPropertyValue("--tw-ripple-size")).toBe(
    `${String(Math.ceil(2 * Math.hypot(80, 30)))}px`,
  );

  // A control that is not marked, a disabled one and a press on the document itself draw nothing.
  press(plain, 5, 5);
  press(off, 5, 5);
  press(document, 5, 5);
  expect(document.querySelectorAll(".tw-ripple")).toHaveLength(1);

  // Nothing is drawn while motion is not allowed.
  allowed = false;
  press(button, 30, 30);
  expect(document.querySelectorAll(".tw-ripple")).toHaveLength(1);
});

it("marks the page while the tab is hidden", () => {
  const state = vi.spyOn(document, "visibilityState", "get");
  installLoopGuard(window);
  expect(document.documentElement.hasAttribute("data-page-hidden")).toBe(false);
  state.mockReturnValue("hidden");
  document.dispatchEvent(new Event("visibilitychange"));
  expect(document.documentElement.hasAttribute("data-page-hidden")).toBe(true);
  state.mockReturnValue("visible");
  document.dispatchEvent(new Event("visibilitychange"));
  expect(document.documentElement.hasAttribute("data-page-hidden")).toBe(false);
});

it("marks each looping element while it is out of view, as elements come and go", async () => {
  interface Entry {
    target: Element;
    isIntersecting: boolean;
  }
  const observed = new Set<Element>();
  let report: (entries: Entry[]) => void = () => undefined;
  class Observer {
    constructor(callback: (entries: Entry[]) => void) {
      report = callback;
    }
    observe(el: Element): void {
      observed.add(el);
    }
    unobserve(el: Element): void {
      observed.delete(el);
    }
  }
  vi.stubGlobal("IntersectionObserver", Observer);
  const first = document.createElement("span");
  first.setAttribute("data-loop", "");
  document.body.append(first);
  installLoopGuard(window);
  expect([...observed]).toEqual([first]);

  const box = document.createElement("div");
  const inner = document.createElement("span");
  inner.setAttribute("data-loop", "");
  box.append(inner);
  document.body.append(box, document.createTextNode("text"));
  await vi.waitFor(() => {
    expect(observed.has(inner)).toBe(true);
  });

  report([{ target: inner, isIntersecting: false }]);
  expect(inner.hasAttribute("data-offscreen")).toBe(true);
  report([{ target: inner, isIntersecting: true }]);
  expect(inner.hasAttribute("data-offscreen")).toBe(false);

  box.remove();
  await vi.waitFor(() => {
    expect(observed.has(inner)).toBe(false);
  });
  expect(observed.has(first)).toBe(true);
});
