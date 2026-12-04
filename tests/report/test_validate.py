import pytest

from tidewater.core.errors import UsageError
from tidewater.report.validate import load_schema, validate_document


def _summary() -> dict[str, object]:
    return {
        "schema_version": "1.0",
        "kind": "summary",
        "generated_at": "2026-12-04T00:00:00Z",
        "metrics": [{"id": "seeds", "label": "Seeds explored", "value": 3, "unit": "seeds", "source": "soak.json"}],
    }


def test_schema_loads_and_lists_every_kind() -> None:
    schema = load_schema()
    assert len(schema["oneOf"]) == 9


def test_valid_summary_and_bundle_pass() -> None:
    validate_document(_summary())
    validate_document({"schema_version": "1.0", "kind": "bundle", "summary": _summary()})


def test_invalid_documents_name_the_problem() -> None:
    bad = _summary()
    bad["metrics"] = [{"id": "x"}]
    with pytest.raises(UsageError, match="metrics/0"):
        validate_document(bad)
    with pytest.raises(UsageError, match="unknown document kind"):
        validate_document({"kind": "nope"})
