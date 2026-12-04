import { useStore } from "./state/store";

export function App() {
  const view = useStore((s) => s.view);
  return (
    <main>
      <h1>Tidewater</h1>
      <p data-testid="view">View: {view}</p>
    </main>
  );
}
