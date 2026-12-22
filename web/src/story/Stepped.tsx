// Something that happens step by step: the steps as a list, and beside it the picture of the one that
// is shown, what it means, and a way to the next. The story and the runs of the matrix share it.
import type { ReactNode } from "react";
import { Icon } from "../design/icons";

interface StepListProps {
  readonly steps: readonly { readonly key: string | number; readonly say: ReactNode }[];
  /** Place of the shown step in the list. */
  readonly current: number;
  readonly onStep: (place: number) => void;
}

/** Keeps the shown step in sight in a list that is longer than its place. */
function follow(list: HTMLOListElement | null): void {
  const shown = list?.querySelector<HTMLElement>("[aria-current]");
  if (list && shown) list.scrollTop = shown.offsetTop - (list.clientHeight - shown.offsetHeight) / 2;
}

function StepList({ steps, current, onStep }: StepListProps) {
  return (
    <ol
      className="story__steps"
      ref={(list) => {
        follow(list);
      }}
    >
      {steps.map(({ key, say }, place) => (
        <li key={key}>
          <button
            type="button"
            aria-current={place === current ? "step" : undefined}
            onClick={() => {
              onStep(place);
            }}
          >
            {say}
          </button>
        </li>
      ))}
    </ol>
  );
}

interface SteppedProps extends StepListProps {
  /** Above the list. */
  readonly choice?: ReactNode;
  readonly picture: ReactNode;
  /** What the shown step means for the table. */
  readonly verdict: string;
  readonly wrong: boolean;
  /** The controls, below the verdict. */
  readonly children: ReactNode;
}

export function Stepped({ choice, picture, verdict, wrong, children, ...list }: SteppedProps) {
  return (
    <div className="story">
      <div>
        {choice}
        <StepList {...list} />
      </div>
      <div className="story__tank">
        {picture}
        <p className={wrong ? "story__verdict story__verdict--wrong" : "story__verdict"} role="status">
          {wrong ? <Icon name="alert" /> : null}
          {verdict}
        </p>
        {children}
      </div>
    </div>
  );
}
