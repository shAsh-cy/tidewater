// A small external store: subscribe and snapshot, read through useStore(selector).
import { useSyncExternalStore } from "react";

export type ViewId = "timelapse" | "matrix" | "cost" | "teeth";

export interface AppState {
  readonly view: ViewId;
}

export const initialState: AppState = { view: "timelapse" };

type Listener = () => void;

export interface Store<S> {
  getSnapshot: () => S;
  subscribe: (listener: Listener) => () => void;
  update: (fn: (state: S) => S) => void;
}

export function createStore<S>(initial: S): Store<S> {
  let state = initial;
  const listeners = new Set<Listener>();
  return {
    getSnapshot: () => state,
    subscribe: (listener) => {
      listeners.add(listener);
      return () => {
        listeners.delete(listener);
      };
    },
    update: (fn) => {
      const next = fn(state);
      if (next !== state) {
        state = next;
        listeners.forEach((listener) => {
          listener();
        });
      }
    },
  };
}

export const appStore = createStore<AppState>(initialState);

export function useStore<T>(selector: (state: AppState) => T, store: Store<AppState> = appStore): T {
  return useSyncExternalStore(store.subscribe, () => selector(store.getSnapshot()));
}
