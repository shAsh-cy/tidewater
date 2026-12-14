// Motion that lives outside React: the one ripple of the theme and the guard that pauses looping
// animation. Both are installed once from app/bootstrap.ts with the window passed in.
// The ripple sets its position through the CSSOM, which the Content Security Policy allows.

/** A ring that expands and fades. Length of the animation in components.css, in milliseconds. */
export const RIPPLE_MS = 450;

const RIPPLE_HOSTS = "[data-ripple]";

/**
 * Adds one ripple to a host element: a ring centered on a point of the host, in CSS pixels from
 * its top left corner, that grows to the given diameter and removes itself when it has faded.
 * The host clips it. Only transform and opacity are animated.
 */
export function spawnRipple(host: HTMLElement, x: number, y: number, size: number): void {
  const ring = host.ownerDocument.createElement("span");
  ring.className = "tw-ripple";
  ring.setAttribute("aria-hidden", "true");
  ring.style.setProperty("--tw-ripple-x", `${String(Math.round(x))}px`);
  ring.style.setProperty("--tw-ripple-y", `${String(Math.round(y))}px`);
  ring.style.setProperty("--tw-ripple-size", `${String(Math.ceil(size))}px`);
  ring.addEventListener("animationend", () => {
    ring.remove();
  });
  host.append(ring);
}

/**
 * Ripple feedback for every control marked data-ripple: one listener on the document answers a
 * press with a ring from the pointer position. Nothing is drawn while motion is not allowed.
 */
export function installRipple(doc: Document, motionAllowed: () => boolean): void {
  doc.addEventListener("pointerdown", (event) => {
    const target = event.target;
    if (!motionAllowed() || !(target instanceof Element)) return;
    const host = target.closest<HTMLElement>(RIPPLE_HOSTS);
    if (!host || host.matches(":disabled")) return;
    const box = host.getBoundingClientRect();
    const x = event.clientX - box.left;
    const y = event.clientY - box.top;
    // Twice the distance to the farthest corner, so the ring reaches every edge of the control.
    const size = 2 * Math.hypot(Math.max(x, box.width - x), Math.max(y, box.height - y));
    spawnRipple(host, x, y, size);
  });
}

const LOOPS = "[data-loop]";

/**
 * Pauses looping animation that nobody can see. The root element carries data-page-hidden while
 * the tab is hidden, and every element marked data-loop carries data-offscreen while it is out of
 * the viewport; components.css pauses the animation under either attribute.
 */
export function installLoopGuard(win: Window & typeof globalThis): void {
  const doc = win.document;
  const reflect = () => {
    doc.documentElement.toggleAttribute("data-page-hidden", doc.visibilityState === "hidden");
  };
  doc.addEventListener("visibilitychange", reflect);
  reflect();
  if (typeof win.IntersectionObserver !== "function") return;
  const seen = new win.IntersectionObserver((entries) => {
    for (const entry of entries) entry.target.toggleAttribute("data-offscreen", !entry.isIntersecting);
  });
  const each = (node: Node, act: (loop: Element) => void) => {
    if (!(node instanceof win.Element)) return;
    if (node.matches(LOOPS)) act(node);
    node.querySelectorAll(LOOPS).forEach(act);
  };
  new win.MutationObserver((records) => {
    for (const record of records) {
      record.addedNodes.forEach((node) => {
        each(node, (loop) => {
          seen.observe(loop);
        });
      });
      record.removedNodes.forEach((node) => {
        each(node, (loop) => {
          seen.unobserve(loop);
        });
      });
    }
  }).observe(doc.body, { childList: true, subtree: true });
  each(doc.body, (loop) => {
    seen.observe(loop);
  });
}
