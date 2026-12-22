"""Schema copy for the model, checking data, checking a schema."""

from typing import Any

from src.extraction.schema import check, model_copy, schema_problem

INVOICE: dict[str, Any] = {
    "$schema": "https://json-schema.org/draft/2020-12/schema",
    "type": "object",
    "required": ["number", "lines"],
    "properties": {
        "number": {"type": "string", "pattern": "^INV-[0-9]+$"},
        "issued": {"type": "string", "format": "date"},
        "note": {"type": ["string", "null"]},
        "lines": {"type": "array", "minItems": 1, "items": {"$ref": "#/$defs/line"}},
    },
    "$defs": {
        "line": {
            "type": "object",
            "required": ["item", "amount"],
            "properties": {"item": {"type": "string"}, "amount": {"type": "number", "minimum": 0}},
        }
    },
}


def test_model_copy_inlines_refs_and_drops_unenforceable_keywords() -> None:
    copy = model_copy(INVOICE)
    assert "$defs" not in copy and "$schema" not in copy
    assert "pattern" not in copy["properties"]["number"]
    assert "format" not in copy["properties"]["issued"]
    line = copy["properties"]["lines"]["items"]
    assert line["properties"]["amount"] == {"type": "number"}
    assert line["additionalProperties"] is False
    assert copy["additionalProperties"] is False
    assert copy["properties"]["lines"]["minItems"] == 1  # 0 or 1 is kept


def test_model_copy_turns_type_lists_into_any_of() -> None:
    note = model_copy(INVOICE)["properties"]["note"]
    assert note == {"anyOf": [{"type": "string"}, {"type": "null"}]}


def test_model_copy_stops_recursive_refs() -> None:
    tree = {
        "type": "object",
        "properties": {"children": {"type": "array", "items": {"$ref": "#/$defs/node"}}},
        "$defs": {"node": {"type": "object", "properties": {"kids": {"$ref": "#/$defs/node"}}}},
    }
    kids = model_copy(tree)["properties"]["children"]["items"]["properties"]["kids"]
    assert kids == {"type": "object"}


def test_model_copy_leaves_the_original_untouched() -> None:
    before = repr(INVOICE)
    model_copy(INVOICE)
    assert repr(INVOICE) == before


def test_model_copy_keeps_properties_named_like_keywords() -> None:
    schema = {
        "type": "object",
        "properties": {"format": {"type": "string"}, "pattern": {"type": "string"}},
    }
    props = model_copy(schema)["properties"]
    assert set(props) == {"format", "pattern"}


def test_check_enforces_what_the_model_copy_dropped() -> None:
    data = {"number": "X-1", "issued": "not a date", "lines": [{"item": "a", "amount": -1}]}
    paths = {e["path"] for e in check(data, INVOICE)}
    assert paths == {"/number", "/issued", "/lines/0/amount"}


def test_check_passes_valid_data() -> None:
    data = {"number": "INV-7", "issued": "2026-12-22", "lines": [{"item": "a", "amount": 3}]}
    assert check(data, INVOICE) == []


def test_check_enforces_date_time() -> None:
    schema = {"type": "object", "properties": {"at": {"type": "string", "format": "date-time"}}}
    assert check({"at": "2026-12-22T10:00:00Z"}, schema) == []
    assert [e["path"] for e in check({"at": "yesterday"}, schema)] == ["/at"]


def test_check_caps_errors_at_fifty() -> None:
    schema = {"type": "array", "items": {"type": "string"}}
    assert len(check(list(range(80)), schema)) == 50


def test_schema_problem_reports_an_invalid_schema() -> None:
    assert schema_problem({"type": "strnig"}) is not None
    assert schema_problem(INVOICE) is None
