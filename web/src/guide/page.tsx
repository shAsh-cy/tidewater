// The guide with its store. The build writes it into the HTML and main.tsx takes it over in the browser.
import { StrictMode } from "react";
import blocks from "virtual:guide";
import { otherTheme } from "../design/theme";
import type { Theme } from "../design/tokens";
import { bindStore, createStore } from "../state/external";
import { Guide } from "./Guide";

interface GuideState {
  readonly theme: Theme;
}

export const guideStore = createStore<GuideState>({ theme: "light" });
const { useStore } = bindStore(guideStore);

export function GuidePage() {
  return (
    <StrictMode>
      <Guide
        blocks={blocks}
        useStore={useStore}
        onToggleTheme={() => {
          guideStore.update(({ theme }) => ({ theme: otherTheme(theme) }));
        }}
      />
    </StrictMode>
  );
}
