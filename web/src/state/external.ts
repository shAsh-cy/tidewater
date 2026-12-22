// A small external store: subscribe and snapshot, and the one hook that reads it.
import { createContext, useContext, useSyncExternalStore, type Context } from "react";

type Listener = () => void;

export interface Store<S> {
  getSnapshot: () => S;
  /** The state the store was made with, which is what the build has written into a page. */
  getInitial: () => S;
  subscribe: (listener: Listener) => () => void;
  update: (fn: (state: S) => S) => void;
}

export function createStore<S>(initial: S): Store<S> {
  let state = initial;
  const listeners = new Set<Listener>();
  return {
    getSnapshot: () => state,
    getInitial: () => initial,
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

/** Selectors must return a primitive or a reference held in the state, never a new object. */
export type UseStore<S> = <T>(selector: (state: S) => T) => T;

/** A context for a store of one page, and the hook that reads it. The default store is for tests and the entry point. */
export function bindStore<S>(standard: Store<S>): { StoreContext: Context<Store<S>>; useStore: UseStore<S> } {
  const StoreContext = createContext(standard);
  const useStore: UseStore<S> = (selector) => {
    const { subscribe, getSnapshot, getInitial } = useContext(StoreContext);
    return useSyncExternalStore(
      subscribe,
      () => selector(getSnapshot()),
      () => selector(getInitial()),
    );
  };
  return { StoreContext, useStore };
}
