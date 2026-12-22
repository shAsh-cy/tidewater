// Nothing is wider than its box. Every view and state is opened at the two desktop sizes with the
// published evidence, and the test fails when any element clips or scrolls its content sideways,
// or when the page itself does. The one exception is a declared scroll region: an element marked
// data-scroll-region whose container shows a note (data-scroll-note) that says it scrolls.
import { expect, test } from "@playwright/test";
import { SHOTS } from "./states";
import { DESKTOP, PHONE, routePublished, TABLET, WIDE } from "./support";

// The phone layout of the explorer stacks tables into cards and has its own tests in smoke.spec.ts.
// The landing page is measured at the small sizes as well.
const SMALL: readonly { width: number }[] = [TABLET, PHONE];
const VIEWPORTS = [DESKTOP, WIDE, TABLET, PHONE] as const;

interface Overflow {
  readonly element: string;
  readonly text: string;
  readonly scrollWidth: number;
  readonly clientWidth: number;
}

for (const viewport of VIEWPORTS) {
  test.describe(`nothing is wider than its box at ${viewport.width}x${viewport.height}`, () => {
    test.use({ viewport, reducedMotion: "reduce" });
    for (const shot of SHOTS.filter((s) => s.address === "/" || !SMALL.includes(viewport))) {
      test(shot.name, async ({ page }) => {
        await routePublished(page, shot.overrides);
        await shot.prepare?.(page);
        await page.goto(shot.address);
        await shot.arrange(page);
        await page.evaluate(() => document.fonts.ready);
        const found = await page.evaluate(() => {
          const wide: Overflow[] = [];
          const describe = (el: Element) =>
            `${el.tagName.toLowerCase()}${el.id ? `#${el.id}` : ""}${[...el.classList].map((c) => `.${c}`).join("")}`;
          const page = document.documentElement;
          if (page.scrollWidth > window.innerWidth + 1) {
            wide.push({
              element: "the page",
              text: "",
              scrollWidth: page.scrollWidth,
              clientWidth: window.innerWidth,
            });
          }
          for (const el of document.body.querySelectorAll("*")) {
            // An element with no box of its own (inline, hidden, or a visually hidden label) holds nothing to clip.
            if (el.clientWidth <= 1 || el.scrollWidth <= el.clientWidth + 1) continue;
            const style = getComputedStyle(el);
            if (style.overflowX === "visible") continue;
            const declared = el.closest("[data-scroll-region]");
            if (declared) {
              const note = declared.parentElement?.querySelector("[data-scroll-note]");
              const shown = note instanceof HTMLElement && note.offsetWidth > 0 && note.offsetHeight > 0;
              if (shown) continue;
            }
            wide.push({
              element: describe(el),
              text: el.textContent.trim().slice(0, 80),
              scrollWidth: el.scrollWidth,
              clientWidth: el.clientWidth,
            });
          }
          return wide;
        });
        expect(found, JSON.stringify(found, null, 1)).toEqual([]);
      });
    }
  });
}
