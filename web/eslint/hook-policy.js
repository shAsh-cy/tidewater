// Two lint rules that hold the hook policy of the app (CONTRIBUTING.md):
//   hooks-from-allow-list  a hook other than useStore needs an entry, with a reason, in the allow-list;
//   effect-needs-reason    an effect needs a comment above it that starts with "Reason:".
import { relative, resolve, sep } from "node:path";
import { HOOK_ALLOW_LIST } from "./hook-allow-list.js";

const HOOK_NAME = /^use[A-Z]/;
const EFFECTS = new Set(["useEffect", "useLayoutEffect", "useInsertionEffect"]);

/** The name of the function a call names: `useX(...)` or `React.useX(...)`. */
function calleeName(node) {
  const callee = node.callee;
  if (callee.type === "Identifier") return callee.name;
  if (callee.type === "MemberExpression" && callee.property.type === "Identifier")
    return callee.property.name;
  return null;
}

/** The path of a linted file under web/, where lint runs, with forward slashes. */
function pathUnderWeb(context) {
  return relative(context.cwd, resolve(context.cwd, context.filename)).split(sep).join("/");
}

function isAllowed(list, hook, file) {
  return list.some(
    (entry) =>
      entry.hook === hook && (entry.file === "*" || entry.file === file) && entry.reason.trim().length > 0,
  );
}

const hooksFromAllowList = {
  meta: {
    type: "problem",
    docs: { description: "Allow only useStore and the hooks listed, with a reason, in the allow-list." },
    schema: [
      {
        type: "object",
        properties: {
          allow: {
            type: "array",
            items: {
              type: "object",
              properties: { hook: { type: "string" }, file: { type: "string" }, reason: { type: "string" } },
              required: ["hook", "file", "reason"],
              additionalProperties: false,
            },
          },
        },
        additionalProperties: false,
      },
    ],
    messages: {
      notListed:
        "{{hook}} is not in the hook allow-list for {{file}}. Read state with useStore(selector) and derive data in a selector; if this hook is needed, add an entry with its reason to eslint/hook-allow-list.js.",
    },
  },
  create(context) {
    const list = context.options[0]?.allow ?? HOOK_ALLOW_LIST;
    const file = pathUnderWeb(context);
    return {
      CallExpression(node) {
        const hook = calleeName(node);
        if (hook === null || !HOOK_NAME.test(hook) || hook === "useStore") return;
        if (!isAllowed(list, hook, file))
          context.report({ node, messageId: "notListed", data: { hook, file } });
      },
    };
  },
};

const effectNeedsReason = {
  meta: {
    type: "problem",
    docs: { description: 'Require a comment that starts with "Reason:" directly above an effect.' },
    schema: [],
    messages: {
      noReason:
        'An effect needs a comment directly above it that starts with "Reason:" and says what outside React it synchronizes with.',
    },
  },
  create(context) {
    const source = context.sourceCode;
    return {
      CallExpression(node) {
        const hook = calleeName(node);
        if (hook === null || !EFFECTS.has(hook)) return;
        const statement = node.parent.type === "ExpressionStatement" ? node.parent : node;
        const explained = source
          .getCommentsBefore(statement)
          .some((comment) => /^[\s*]*Reason:\s*\S/.test(comment.value));
        if (!explained) context.report({ node, messageId: "noReason" });
      },
    };
  },
};

export default {
  meta: { name: "tidewater-hook-policy" },
  rules: { "hooks-from-allow-list": hooksFromAllowList, "effect-needs-reason": effectNeedsReason },
};
