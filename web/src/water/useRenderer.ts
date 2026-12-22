// The one hook between React and code that draws. React hands over the element when it is mounted
// and takes the renderer down when it goes; nothing that changes per frame passes through React.
import { useCallback, type RefCallback } from "react";

/** Connects an element to a renderer. Returns the way to take it down. */
export type Attach<E extends Element, I> = (element: E, input: I) => () => void;

/**
 * A ref that attaches a renderer to its element. It attaches again when the function or the input
 * changes, so pass a function from module level and an input that keeps its identity.
 */
export function useRenderer<E extends Element, I>(attach: Attach<E, I>, input: I): RefCallback<E> {
  return useCallback((element: E) => attach(element, input), [attach, input]);
}
