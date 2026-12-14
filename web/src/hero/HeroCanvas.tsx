// Owns the lifecycle of the canvas renderer. All drawing is in TimelapseRenderer.
import { useContext, useEffect, useRef } from "react";
import { useController } from "../app/controller";
import { formatBytes, plural } from "../format/format";
import type { Scenario } from "../generated/report";
import { heroFrame } from "../state/selectors";
import { StoreContext, useStore } from "../state/store";
import { CanvasBinding } from "./CanvasBinding";
import { drawnFiles } from "./layout";

export function HeroCanvas({ scenario }: { scenario: Scenario }) {
  const ref = useRef<HTMLCanvasElement>(null);
  const ripples = useRef<HTMLSpanElement>(null);
  const store = useContext(StoreContext);
  const controller = useController();
  const frame = useStore(heroFrame);
  const index = useStore((s) => s.hero.frame);

  // Reason: the canvas renderer, its resize observer and pointer listeners live outside React.
  useEffect(() => {
    const canvas = ref.current;
    const ctx = canvas?.getContext("2d");
    if (!canvas || !ctx) return undefined;
    return new CanvasBinding({ canvas, ctx, ripples: ripples.current, scenario, store, controller }).attach();
  }, [scenario, store, controller]);

  const drawn = drawnFiles(frame?.partitions ?? []);
  const label = frame
    ? `Table state at frame ${index + 1} of ${scenario.frames.length}: ${plural(drawn.files, "data file")}, ${formatBytes(drawn.bytes)}, in ${plural(frame.partitions.length, "partition")}. The side panel, the file list in it and the narration below carry the same information as text.`
    : "Table state";
  return (
    <div className="hero__canvas-box">
      <canvas ref={ref} className="hero__canvas" role="img" aria-label={label} />
      <span ref={ripples} className="hero__ripples" aria-hidden="true" />
    </div>
  );
}
