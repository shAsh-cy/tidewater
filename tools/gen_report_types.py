"""Generate ``src/tidewater/report/types.py`` from ``src/tidewater/report/schema.json``.

The web app's types come from the same schema (``web/scripts/gen-types.mjs``). Each schema
definition becomes a ``TypedDict``, a ``Literal`` alias or a plain alias; an object written
inline becomes a ``TypedDict`` named after its parent and its key.

    uv run python tools/gen_report_types.py          # write the module
    uv run python tools/gen_report_types.py --check  # exit 1 when the module is stale
"""

from __future__ import annotations

import json
import subprocess
import sys
import textwrap
from collections.abc import Mapping
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[1]
SCHEMA = ROOT / "src" / "tidewater" / "report" / "schema.json"
TARGET = ROOT / "src" / "tidewater" / "report" / "types.py"
SCALARS: Mapping[str, str] = {
    "string": "str",
    "integer": "int",
    "number": "float",
    "boolean": "bool",
    "null": "None",
}
HEADER = '''"""Types of the evidence documents. Generated from schema.json; do not edit.

Regenerate with ``uv run python tools/gen_report_types.py``.
"""

from typing import Any, Literal, NotRequired, TypedDict
'''
WRAP = 96

Node = Mapping[str, Any]


def camel(key: str) -> str:
    return "".join(part.capitalize() for part in key.split("_"))


def comment(text: str, indent: str) -> list[str]:
    return [f"{indent}# {line}" for line in textwrap.wrap(text, WRAP - len(indent))]


class Module:
    """The generated module: one block of source per type, in the order they were finished."""

    def __init__(self, definitions: Mapping[str, Node]) -> None:
        self.blocks: list[str] = []
        self._definitions = definitions
        self._started: set[str] = set()
        self._finished: set[str] = set()

    def define(self, name: str) -> str:
        """Emit the definition ``name`` unless that has begun, and return how to refer to it.

        A class body is evaluated when the module is imported, so what a definition refers to
        is emitted first. A definition that refers back to one still being emitted would need
        a quoted name; the schema has no such cycle and the generator refuses one.
        """
        if name in self._finished:
            return name
        if name in self._started:
            raise ValueError(f"the schema definition {name} refers to itself, which needs a quoted name")
        self._started.add(name)
        node = self._definitions[name]
        if node.get("type") == "object" and "properties" in node:
            self.typed_dict(name, node)
        else:
            self.alias(name, node)
        self._finished.add(name)
        return name

    def type_of(self, node: Node, hint: str) -> str:
        """The Python type expression for ``node``. ``hint`` names an inline object if it is one."""
        if "$ref" in node:
            return self.define(str(node["$ref"]).rsplit("/", 1)[1])
        if "enum" in node:
            return f"Literal[{', '.join(json.dumps(value) for value in node['enum'])}]"
        if "anyOf" in node:
            return " | ".join(
                self.type_of(option, f"{hint}Option{index}") for index, option in enumerate(node["anyOf"])
            )
        kind = node.get("type")
        if isinstance(kind, list):
            return " | ".join(self.type_of({**node, "type": one}, hint) for one in kind)
        return self._typed(str(kind), node, hint)

    def _typed(self, kind: str, node: Node, hint: str) -> str:
        if kind == "object":
            return self._object(node, hint)
        if kind == "array":
            return f"list[{self._items(node.get('items'), f'{hint}Item')}]"
        return SCALARS.get(kind, "Any")

    def _items(self, items: object, hint: str) -> str:
        """The element type: of one schema, or of a fixed sequence of schemas (the distinct types)."""
        if isinstance(items, list):
            return " | ".join(dict.fromkeys(self.type_of(item, hint) for item in items))
        return self.type_of(items, hint) if isinstance(items, dict) else "Any"

    def _object(self, node: Node, hint: str) -> str:
        if "properties" in node:
            self.typed_dict(hint, node)
            return hint
        values = node.get("additionalProperties")
        return f"dict[str, {self.type_of(values, f'{hint}Value') if isinstance(values, dict) else 'Any'}]"

    def typed_dict(self, name: str, node: Node) -> None:
        required = set(node.get("required", ()))
        lines = [*(comment(node["description"], "") if "description" in node else []), f"class {name}(TypedDict):"]
        for key, value in node["properties"].items():
            lines.extend(comment(value["description"], "    ") if "description" in value else [])
            expression = self.type_of(value, name + camel(key))
            lines.append(f"    {key}: {expression if key in required else f'NotRequired[{expression}]'}")
        self.blocks.append("\n".join(lines))

    def alias(self, name: str, node: Node) -> None:
        lines = comment(node["description"], "") if "description" in node else []
        self.blocks.append("\n".join([*lines, f"type {name} = {self.type_of(node, name)}"]))


def render(schema: Node) -> str:
    """The module's source, with unused imports removed and formatted by ruff."""
    module = Module(schema["definitions"])
    for name in schema["definitions"]:
        module.define(name)
    documents = " | ".join(str(option["$ref"]).rsplit("/", 1)[1] for option in schema["oneOf"])
    module.blocks.append(f"# Any document the schema accepts.\ntype AnyDocument = {documents}")
    source = HEADER + "\n\n" + "\n\n\n".join(module.blocks) + "\n"
    return ruff(["format"], ruff(["check", "--fix-only", "--select", "I,F401"], source))


def ruff(arguments: list[str], source: str) -> str:
    """``source`` after one ruff command read it on stdin, under the repository's settings."""
    command = [sys.executable, "-m", "ruff", *arguments, "--stdin-filename", str(TARGET), "-"]
    return subprocess.run(command, input=source, capture_output=True, text=True, check=True, cwd=ROOT).stdout


def main(arguments: list[str]) -> int:
    source = render(json.loads(SCHEMA.read_text(encoding="utf-8")))
    if "--check" in arguments:
        current = TARGET.read_text(encoding="utf-8") if TARGET.is_file() else ""
        if current != source:
            print(f"{TARGET} is stale; run: uv run python tools/gen_report_types.py")
            return 1
        return 0
    TARGET.write_text(source, encoding="utf-8")
    print(f"wrote {TARGET}")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
