// Owns the lifecycle of the canvas renderer. All drawing is in TimelapseRenderer.
import { useContext, useEffect, useRef } from "react";
import { useController } from "../app/controller";
import { palettes } from "../design/tokens";
import { formatBytes, plural } from "../format/format";
import type { Scenario } from "../generated/report";
import { heroFocus, heroFrame } from "../state/selectors";
import { StoreContext, useStore } from "../state/store";
import { changedPartitions, maxPartitionBytes } from "./layout";
import { FIRST_FRAME_MARK, TimelapseRenderer } from "./TimelapseRenderer";

export function HeroCanvas({ scenario }: { scenario: Scenario }) {
  const ref = useRef<HTMLCanvasElement>(null);
  const store = useContext(StoreContext);
  const controller = useController();
  const frame = useStore(heroFrame);
  const index = useStore((s) => s.hero.frame);

  // Reason: the canvas renderer, its resize observer and pointer listeners live outside React.
  useEffect(() => {
    const canvas = ref.current;
    const ctx = canvas?.getContext("2d");
    if (!canvas || !ctx) return undefined;
    const renderer = new TimelapseRenderer(ctx, () => {
      performance.mark(FIRST_FRAME_MARK);
    });
    const maxBytes = maxPartitionBytes(scenario);
    let drawnFor: unknown = null;
    const draw = (force: boolean) => {
      const state = store.getSnapshot();
      const current = scenario.frames[state.hero.frame];
      const key = [state.hero.frame, heroFocus(state), state.hero.hover?.file[0], state.theme].join("|");
      if (!current || (!force && key === drawnFor)) return;
      drawnFor = key;
      renderer.draw({
        partitions: current.partitions,
        focus: heroFocus(state),
        changed: changedPartitions(scenario, state.hero.frame),
        hoverFileId: state.hero.hover?.file[0] ?? null,
        targetBytes: scenario.target_file_size_bytes,
        maxBytes,
        palette: palettes[state.theme],
      });
    };
    const fit = () => {
      const box = canvas.getBoundingClientRect();
      const ratio = window.devicePixelRatio || 1;
      canvas.width = Math.round(box.width * ratio);
      canvas.height = Math.round(box.height * ratio);
      renderer.resize(box.width, box.height, ratio);
      draw(true);
    };
    const point = (event: PointerEvent | MouseEvent) => {
      const box = canvas.getBoundingClientRect();
      return { x: event.clientX - box.left, y: event.clientY - box.top };
    };
    const onMove = (event: PointerEvent) => {
      const { x, y } = point(event);
      controller.setHover(renderer.fileAt(x, y));
    };
    const onLeave = () => {
      controller.setHover(null);
    };
    const onClick = (event: MouseEvent) => {
      const partition = renderer.partitionAt(point(event).y);
      if (partition !== null) controller.setFocus(partition);
    };
    const observer = new ResizeObserver(fit);
    observer.observe(canvas);
    fit();
    const unsubscribe = store.subscribe(() => {
      draw(false);
    });
    canvas.addEventListener("pointermove", onMove);
    canvas.addEventListener("pointerleave", onLeave);
    canvas.addEventListener("click", onClick);
    return () => {
      observer.disconnect();
      unsubscribe();
      canvas.removeEventListener("pointermove", onMove);
      canvas.removeEventListener("pointerleave", onLeave);
      canvas.removeEventListener("click", onClick);
    };
  }, [scenario, store, controller]);

  const label = frame
    ? `Table state at frame ${index + 1} of ${scenario.frames.length}: ${plural(frame.totals.data_files, "data file")}, ${formatBytes(frame.totals.bytes)}, in ${plural(frame.partitions.length, "partition")}. The side panel, the file list in it and the narration below carry the same information as text.`
    : "Table state";
  return (
    <div className="hero__canvas-box">
      <canvas ref={ref} className="hero__canvas" role="img" aria-label={label} />
    </div>
  );
}
