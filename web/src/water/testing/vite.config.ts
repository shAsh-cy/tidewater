// Builds the test page of the water. The site has its own config and never sees this page.
import { fileURLToPath } from "node:url";
import react from "@vitejs/plugin-react";
import { defineConfig } from "vite";

export default defineConfig({
  root: fileURLToPath(new URL(".", import.meta.url)),
  plugins: [react()],
  build: {
    target: "es2023",
    // The minifier folds the font properties of the h1 into a shorthand with a stretch in percent,
    // which browsers reject.
    cssMinify: false,
    outDir: fileURLToPath(new URL("../../../node_modules/.cache/water-page", import.meta.url)),
    emptyOutDir: true,
  },
});
