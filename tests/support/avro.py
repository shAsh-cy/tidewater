"""What the Avro schema in the header of a manifest or a manifest list declares."""

from __future__ import annotations

import json
from typing import Any

from pyiceberg.avro.file import AvroFile
from pyiceberg.typedef import Record

from tidewater.core.protocols import ObjectStore
from tidewater.store.fileio import BytesInputFile

DeclaredField = tuple[str, str, bool]
"""Name, type in the notation of the spec, required."""


def declared_fields(store: ObjectStore, path: str) -> dict[int, DeclaredField]:
    """Every declared field by id, with those of nested structs, but not those of a partition tuple."""
    with AvroFile[Record](BytesInputFile(path, store.get(path))) as file:
        return _fields_of(json.loads(file.header.meta["avro.schema"]))


def _type_name(declared: Any) -> str:
    """An Avro type in the notation of the spec, with the ids of elements, keys and values."""
    if isinstance(declared, str):
        return declared
    if declared["type"] == "record":
        return "struct"
    items = declared["items"]
    if declared.get("logicalType") == "map":
        key, value = items["fields"]
        return f"map<{key['field-id']}: {_type_name(key['type'])}, {value['field-id']}: {_type_name(value['type'])}>"
    return f"list<{declared['element-id']}: {_type_name(items)}>"


def _fields_of(record: Any) -> dict[int, DeclaredField]:
    found: dict[int, DeclaredField] = {}
    for field in record["fields"]:
        optional = isinstance(field["type"], list)
        (inner,) = [option for option in field["type"] if option != "null"] if optional else [field["type"]]
        assert field["field-id"] not in found
        found[field["field-id"]] = (field["name"], _type_name(inner), not optional)
        nested = inner.get("items", inner) if isinstance(inner, dict) and "logicalType" not in inner else None
        if isinstance(nested, dict) and field["name"] != "partition":
            found |= _fields_of(nested)
    return found
