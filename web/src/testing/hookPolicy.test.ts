// The hook policy is held by two local lint rules. These tests run the rules on small sources.
import { Linter } from "eslint";
import tseslint from "typescript-eslint";
import { describe, expect, it } from "vitest";
import hookPolicy from "../../eslint/hook-policy.js";

const ALLOW = [
  { hook: "useId", file: "src/a.tsx", reason: "Ties a label to its control." },
  { hook: "useController", file: "*", reason: "Reads the controller from context." },
  { hook: "useMemo", file: "src/a.tsx", reason: " " },
];

function lint(code: string, file = "src/a.tsx"): string[] {
  const linter = new Linter({ cwd: process.cwd() });
  const messages = linter.verify(
    code,
    [
      {
        files: ["**/*.tsx", "**/*.ts"],
        languageOptions: { parser: tseslint.parser },
        plugins: { tidewater: hookPolicy },
        rules: {
          "tidewater/hooks-from-allow-list": ["error", { allow: ALLOW }],
          "tidewater/effect-needs-reason": "error",
        },
      },
    ],
    file,
  );
  return messages.map((m) => `${m.ruleId ?? "fatal"}: ${m.message}`);
}

describe("tidewater/hooks-from-allow-list", () => {
  it("lets useStore through everywhere, and a listed hook in its file", () => {
    expect(lint("const a = useStore((s) => s.view); const id = useId(); const c = useController();")).toEqual(
      [],
    );
    expect(lint("const c = useController();", "src/other/b.tsx")).toEqual([]);
  });

  it("flags a hook that is not listed, however it is called", () => {
    const found = lint(
      "const a = useState(0); const b = React.useCallback(() => 1, []); const r = useRef<number>(0);",
    );
    expect(found).toHaveLength(3);
    expect(found[0]).toMatch(
      /^tidewater\/hooks-from-allow-list: useState is not in the hook allow-list for src\/a\.tsx/,
    );
    expect(found[1]).toMatch(/useCallback is not in the hook allow-list/);
    expect(found[2]).toMatch(/useRef is not in the hook allow-list/);
  });

  it("flags a listed hook in another file, and an entry whose reason is blank", () => {
    expect(lint("const id = useId();", "src/b.tsx")).toHaveLength(1);
    expect(lint("const m = useMemo(() => 1, []);")).toHaveLength(1);
  });

  it("leaves alone a function whose name only starts like a hook", () => {
    expect(lint("const u = user(); const v = used(1); const w = use(promise);")).toEqual([]);
  });
});

describe("tidewater/effect-needs-reason", () => {
  const allowEffect = (body: string) =>
    lint(body, "src/a.tsx").filter((m) => m.startsWith("tidewater/effect-needs-reason"));

  it("accepts an effect under a comment that starts with Reason:", () => {
    expect(allowEffect("// Reason: the renderer lives outside React.\nuseEffect(() => {}, []);")).toEqual([]);
    expect(
      allowEffect("/* Reason: measures the box after layout. */\nuseLayoutEffect(() => {}, []);"),
    ).toEqual([]);
  });

  it("flags an effect with no comment, another comment, or a Reason with no text", () => {
    expect(allowEffect("useEffect(() => {}, []);")).toHaveLength(1);
    expect(allowEffect("// Subscribes to the store.\nuseEffect(() => {}, []);")).toHaveLength(1);
    expect(allowEffect("// Reason:\nuseEffect(() => {}, []);")).toHaveLength(1);
    expect(allowEffect("// Reason: x\nconst a = 1;\nReact.useInsertionEffect(() => {}, []);")).toHaveLength(
      1,
    );
  });
});

describe("the allow-list of the app", () => {
  it("gives every entry a hook, a file and a reason of some length", async () => {
    const { HOOK_ALLOW_LIST } = await import("../../eslint/hook-allow-list.js");
    expect(HOOK_ALLOW_LIST.length).toBeGreaterThan(0);
    for (const entry of HOOK_ALLOW_LIST) {
      expect(entry.hook).toMatch(/^use[A-Z]/);
      expect(entry.file === "*" || entry.file.startsWith("src/")).toBe(true);
      expect(entry.reason.length).toBeGreaterThan(20);
    }
  });
});
