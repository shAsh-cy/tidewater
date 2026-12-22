// The size budget of the water engine: all of it, minified and gzipped, without React.
import { gzipSync } from "node:zlib";
import { fileURLToPath } from "node:url";
import { expect, test } from "@playwright/test";
import { build } from "vite";

const LIMIT = 14_000;

test("the engine stays within 14 KB gzipped", async () => {
  const built = await build({
    configFile: false,
    publicDir: false,
    logLevel: "error",
    build: {
      write: false,
      target: "es2023",
      modulePreload: false,
      rolldownOptions: {
        input: fileURLToPath(new URL("../src/water/testing/engine.ts", import.meta.url)),
        external: ["react"],
        preserveEntrySignatures: "strict",
      },
    },
  });
  const files = [built].flat().flatMap((result) => ("output" in result ? result.output : []));
  const code = files.map((file) => (file.type === "chunk" ? file.code : "")).join("");
  expect(code).toContain("webgl2");
  const size = gzipSync(code, { level: 9 }).length;
  test.info().annotations.push({ type: "size", description: `${size} bytes` });
  expect(size).toBeLessThanOrEqual(LIMIT);
});
