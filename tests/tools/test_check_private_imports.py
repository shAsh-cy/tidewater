"""The guard that keeps PyIceberg private names inside ``iceberg/compat.py``."""

from __future__ import annotations

import importlib.util
from pathlib import Path
from types import ModuleType

import pytest


def _load() -> ModuleType:
    path = Path(__file__).resolve().parents[2] / "tools" / "check_private_imports.py"
    spec = importlib.util.spec_from_file_location("check_private_imports", path)
    assert spec is not None
    assert spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


GUARD = _load()


@pytest.mark.parametrize(
    ("source", "expected"),
    [
        (
            "from pyiceberg.table import _parquet_files_to_data_files\n",
            [(1, "pyiceberg.table._parquet_files_to_data_files")],
        ),
        ("import pyiceberg.table._internal\n", [(1, "pyiceberg.table._internal")]),
        ("x = 1\nfrom pyiceberg._private import thing\n", [(2, "pyiceberg._private.thing")]),
        ("from pyiceberg.table import Table\nimport pyiceberg.io\n", []),
        ("from pyiceberg import __version__\n", []),
        ("from other._private import thing\n", []),
    ],
)
def test_private_names_are_found_and_public_ones_are_not(source: str, expected: list[tuple[int, str]]) -> None:
    assert GUARD.private_imports(source) == expected


@pytest.mark.model
def test_the_repository_is_clean() -> None:
    assert GUARD.main() == 0
