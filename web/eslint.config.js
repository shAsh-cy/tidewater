import js from "@eslint/js";
import reactHooks from "eslint-plugin-react-hooks";
import globals from "globals";
import tseslint from "typescript-eslint";
import hookPolicy from "./eslint/hook-policy.js";

export default tseslint.config(
  { ignores: ["dist", "coverage", "public", "src/generated", "playwright-report", "test-results", "report"] },
  js.configs.recommended,
  ...tseslint.configs.strictTypeChecked,
  ...tseslint.configs.stylisticTypeChecked,
  {
    languageOptions: {
      globals: { ...globals.browser, ...globals.node },
      parserOptions: {
        projectService: { allowDefaultProject: ["eslint.config.js", "scripts/*.mjs", "eslint/*.js"] },
      },
    },
    plugins: { "react-hooks": reactHooks },
    rules: {
      ...reactHooks.configs.recommended.rules,
      "no-restricted-properties": [
        "error",
        { property: "innerHTML", message: "Render text only; see docs/THREAT_MODEL.md." },
        { property: "outerHTML", message: "Render text only; see docs/THREAT_MODEL.md." },
      ],
      "no-restricted-syntax": [
        "error",
        { selector: "JSXAttribute[name.name='dangerouslySetInnerHTML']", message: "Render text only." },
      ],
      "@typescript-eslint/restrict-template-expressions": ["error", { allowNumber: true }],
    },
  },
  {
    // Size limits for the code of the app. Tests are left out: a table of cases is long by nature.
    files: ["src/**/*.ts", "src/**/*.tsx"],
    ignores: ["src/**/*.test.ts", "src/**/*.test.tsx", "src/testing/**"],
    rules: {
      complexity: ["error", 10],
      "max-lines-per-function": ["error", { max: 40, skipBlankLines: true, skipComments: true }],
    },
  },
  {
    // The hook policy: state is read with useStore, and any other hook is listed with its reason
    // in eslint/hook-allow-list.js. An effect says in a comment what it synchronizes with.
    files: ["src/**/*.ts", "src/**/*.tsx"],
    ignores: ["src/**/*.test.ts", "src/**/*.test.tsx", "src/testing/**"],
    plugins: { tidewater: hookPolicy },
    rules: {
      "tidewater/hooks-from-allow-list": "error",
      "tidewater/effect-needs-reason": "error",
    },
  },
  { files: ["scripts/*.mjs", "eslint.config.js", "eslint/*.js"], ...tseslint.configs.disableTypeChecked },
);
