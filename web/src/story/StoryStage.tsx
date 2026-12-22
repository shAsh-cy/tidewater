// The picture of one step of the story. All files stay in the document and only change their place
// and look, so that the eye can follow A, B and C into D. The words beside it say the same.
import type { Scene } from "./steps";

const SOURCES = ["A", "B", "C"] as const;

export function StoryStage({ scene }: { scene: Scene }) {
  return (
    <div
      className="stage"
      aria-hidden="true"
      data-sources={scene.sources}
      data-removal={scene.removal}
      data-merged={scene.merged}
      data-carries={scene.carries}
    >
      {SOURCES.map((name) => (
        <div key={name} className={`stage__file stage__file--${name.toLowerCase()}`}>
          <b>File {name}</b>
          <span>{name === "B" ? "row 1842" : "other rows"}</span>
        </div>
      ))}
      <div className="stage__removal">
        <b>Delete file</b>
        <span>skip row 1842 in B</span>
      </div>
      <div className="stage__merged">
        <b>File D</b>
        {SOURCES.map((name) => (
          <span key={name} className={`stage__part stage__part--${name.toLowerCase()}`}>
            {name === "B" ? <i className="stage__row">row 1842</i> : "other rows"}
          </span>
        ))}
      </div>
    </div>
  );
}
