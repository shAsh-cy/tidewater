"""The guard that keeps function bodies at 40 lines or fewer."""

from __future__ import annotations

import importlib.util
from pathlib import Path
from types import ModuleType

import pytest


def _load() -> ModuleType:
    path = Path(__file__).resolve().parents[2] / "tools" / "check_function_length.py"
    spec = importlib.util.spec_from_file_location("check_function_length", path)
    assert spec is not None
    assert spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


GUARD = _load()

_SOURCE = '''\
def measured(
    first: int,
    second: int,
) -> int:
    """A docstring
    of three lines
    that does not count."""

    # a comment that does not count
    total = first + second  # a trailing comment does not stop the line counting

    return (
        total
    )


class Holder:
    async def method(self) -> None:
        """Only a docstring."""

    def outer(self) -> int:
        def inner() -> int:
            return 1

        return inner()
'''


def test_only_code_lines_of_the_body_are_counted() -> None:
    assert GUARD.function_lengths(_SOURCE) == [
        (1, "measured", 4),
        (18, "method", 0),
        (21, "outer", 3),
        (22, "inner", 1),
    ]


def test_a_multi_line_string_in_the_body_counts_every_line() -> None:
    source = 'def text() -> str:\n    return """a\nb\nc"""\n'
    assert GUARD.function_lengths(source) == [(1, "text", 3)]


def _function_of(lines: int) -> str:
    return "def long() -> None:\n" + "".join(f"    x{n} = {n}\n" for n in range(lines))


def test_a_body_at_the_limit_passes_and_one_line_more_fails() -> None:
    assert GUARD.too_long(_function_of(GUARD.LIMIT)) == []
    assert GUARD.too_long(_function_of(GUARD.LIMIT + 1)) == [(1, "long", GUARD.LIMIT + 1)]


def test_the_limit_is_forty() -> None:
    assert GUARD.LIMIT == 40


@pytest.mark.model
def test_the_repository_is_clean() -> None:
    assert GUARD.main() == 0
