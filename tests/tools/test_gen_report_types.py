from __future__ import annotations

import importlib.util
import json
from pathlib import Path
from types import ModuleType
from typing import get_type_hints

import pytest

from tidewater.report import types
from tidewater.report.validate import load_schema

TOOL = Path(__file__).resolve().parents[2] / "tools" / "gen_report_types.py"


@pytest.fixture(scope="module")
def generator() -> ModuleType:
    """The tool as a module; ``tools/`` is a directory of scripts, not a package."""
    spec = importlib.util.spec_from_file_location("gen_report_types", TOOL)
    assert spec is not None
    assert spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def test_the_committed_types_are_what_the_schema_generates(generator: ModuleType) -> None:
    generated = generator.render(json.loads(generator.SCHEMA.read_text(encoding="utf-8")))
    assert generator.TARGET.read_text(encoding="utf-8") == generated, (
        "src/tidewater/report/types.py is stale; run: uv run python tools/gen_report_types.py"
    )
    assert generator.main(["--check"]) == 0


def test_every_definition_of_the_schema_has_a_type_with_its_keys() -> None:
    for name, definition in load_schema()["definitions"].items():
        assert hasattr(types, name), name
        if "properties" in definition:
            generated = getattr(types, name)
            assert set(get_type_hints(generated)) == set(definition["properties"]), name
            assert generated.__required_keys__ == frozenset(definition.get("required", ())), name


def test_a_stale_module_is_reported_and_rewritten(
    generator: ModuleType, tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    stale = tmp_path / "types.py"
    stale.write_text("# old\n")
    monkeypatch.setattr(generator, "TARGET", stale)
    assert generator.main(["--check"]) == 1
    assert "types.py is stale" in capsys.readouterr().out
    assert generator.main([]) == 0
    assert generator.main(["--check"]) == 0
    assert "class Soak(TypedDict):" in stale.read_text()
