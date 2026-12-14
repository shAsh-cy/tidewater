"""Fail when a function body is longer than the limit.

CONTRIBUTING.md: a function body has at most 40 lines. A line counts when it holds code of
the body: the signature, the docstring, blank lines and comment-only lines do not count.
A nested function or class counts toward the function that contains it, and is measured on
its own as well.
"""

from __future__ import annotations

import ast
import io
import sys
import tokenize
from pathlib import Path

LIMIT = 40
ROOTS = (Path("src"), Path("bench"), Path("tools"))

type _Function = ast.FunctionDef | ast.AsyncFunctionDef


def _code_lines(source: str) -> set[int]:
    """Return the line numbers that carry at least one token of code."""
    skipped = {tokenize.COMMENT, tokenize.NL, tokenize.NEWLINE, tokenize.INDENT, tokenize.DEDENT, tokenize.ENDMARKER}
    lines: set[int] = set()
    for token in tokenize.generate_tokens(io.StringIO(source).readline):
        if token.type not in skipped:
            lines.update(range(token.start[0], token.end[0] + 1))
    return lines


def _body_span(function: _Function) -> tuple[int, int]:
    """Return the first and last line of the body, without the docstring."""
    body = function.body
    first = body[0]
    if isinstance(first, ast.Expr) and isinstance(first.value, ast.Constant) and isinstance(first.value.value, str):
        body = body[1:]
    if not body:
        return (1, 0)
    return (body[0].lineno, body[-1].end_lineno or body[-1].lineno)


def function_lengths(source: str) -> list[tuple[int, str, int]]:
    """Return (line, name, body length) for every function in ``source``, in file order."""
    code = _code_lines(source)
    found: list[tuple[int, str, int]] = []
    for node in ast.walk(ast.parse(source)):
        if isinstance(node, ast.FunctionDef | ast.AsyncFunctionDef):
            start, end = _body_span(node)
            found.append((node.lineno, node.name, sum(1 for line in range(start, end + 1) if line in code)))
    return sorted(found)


def too_long(source: str, limit: int = LIMIT) -> list[tuple[int, str, int]]:
    """Return the functions of ``source`` whose body is longer than ``limit``."""
    return [entry for entry in function_lengths(source) if entry[2] > limit]


def main() -> int:
    failures = 0
    for root in ROOTS:
        for path in sorted(root.rglob("*.py")):
            for line, name, length in too_long(path.read_text(encoding="utf-8")):
                print(f"{path}:{line}: {name} has a body of {length} lines; the limit is {LIMIT}")
                failures += 1
    return 1 if failures else 0


if __name__ == "__main__":
    sys.exit(main())
