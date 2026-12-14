"""Validate evidence documents against the report schema."""

from __future__ import annotations

import json
from collections.abc import Mapping
from functools import cache
from importlib import resources
from typing import Any

import jsonschema

from tidewater.core.errors import UsageError


@cache
def load_schema() -> dict[str, Any]:
    text = resources.files("tidewater.report").joinpath("schema.json").read_text(encoding="utf-8")
    schema: dict[str, Any] = json.loads(text)
    return schema


def validate_document(document: Mapping[str, object]) -> None:
    """Raise UsageError naming the first problem when ``document`` does not match the schema."""
    schema = load_schema()
    kind = document.get("kind")
    definition = _KIND_TO_DEFINITION.get(str(kind))
    if definition is None:
        raise UsageError(f"unknown document kind: {kind!r}")
    scoped = {"$ref": f"#/definitions/{definition}", "definitions": schema["definitions"]}
    validator = jsonschema.Draft7Validator(scoped)
    error = next(iter(sorted(validator.iter_errors(document), key=lambda e: list(e.absolute_path))), None)
    if error is not None:
        where = "/".join(str(p) for p in error.absolute_path) or "(root)"
        raise UsageError(f"invalid {kind} document at {where}: {error.message}")


_KIND_TO_DEFINITION: Mapping[str, str] = {
    "summary": "Summary",
    "scenario": "Scenario",
    "matrix": "Matrix",
    "playback": "Playback",
    "cost": "Cost",
    "mutants": "Mutants",
    "benchmarks": "Benchmarks",
    "soak": "Soak",
    "bundle": "Bundle",
}
