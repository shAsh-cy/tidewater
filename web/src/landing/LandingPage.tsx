// The landing page, from the surface to the deep.
import { SiteFooter } from "../shell/SiteFooter";
import { SiteHeader } from "../shell/SiteHeader";
import { attachCanvas, attachDeep } from "../water/attach";
import { useRenderer } from "../water/useRenderer";
import type { Water } from "../water/water";
import type { LandingController } from "./controller";
import { CostSection } from "./CostSection";
import type { LandingEvidence } from "./evidence";
import type { CostFacts, HeroFacts } from "./facts";
import { Findings } from "./Findings";
import { Hero } from "./Hero";
import { LapseSection, type LapseData } from "./LapseSection";
import { RunIt } from "./RunIt";
import { StorySection } from "./StorySection";
import { useStore } from "./store";

export interface LandingProps {
  readonly water: Water;
  readonly controller: LandingController;
  readonly evidence: LandingEvidence;
  readonly hero: HeroFacts | null;
  readonly lapse: LapseData | null;
  readonly cost: CostFacts | null;
}

export function LandingPage({ water, controller, evidence, hero, lapse, cost }: LandingProps) {
  const theme = useStore((s) => s.theme);
  return (
    <>
      <div className="water" aria-hidden="true" ref={useRenderer(attachCanvas, water)} />
      <SiteHeader
        theme={theme}
        onToggleTheme={() => {
          controller.toggleTheme();
        }}
        onMenu={(open) => {
          controller.setMenuOpen(open);
        }}
      />
      <main>
        <Hero water={water} controller={controller} facts={hero} />
        <LapseSection data={lapse} controller={controller} />
        <StorySection matrix={evidence.matrix} controller={controller} />
        <Findings matrix={evidence.matrix} bugs={evidence.bugs} />
        <CostSection facts={cost} />
        <RunIt controller={controller} />
      </main>
      <SiteFooter ref={useRenderer(attachDeep, water)} />
    </>
  );
}
