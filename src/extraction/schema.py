"""The user's JSON Schema: a simplified copy for the model, and checks against the original.

The model copy is what strict structured output can enforce. Everything it drops is
still enforced afterwards by `check`, which uses the user's original schema.
"""

from collections.abc import Iterable
from typing import Any, cast

from jsonschema import Draft202012Validator
from jsonschema.exceptions import SchemaError

MAX_ERRORS = 50

# Keywords strict structured output cannot enforce; `check` enforces them afterwards.
_DROPPED = frozenset(
    {
        "$schema",
        "$id",
        "$comment",
        "$anchor",
        "examples",
        "default",
        "format",
        "pattern",
        "patternProperties",
        "minLength",
        "maxLength",
        "minimum",
        "maximum",
        "exclusiveMinimum",
        "exclusiveMaximum",
        "multipleOf",
        "maxItems",
        "uniqueItems",
        "minProperties",
        "maxProperties",
        "$defs",
        "definitions",
    }
)


def schema_problem(schema: dict[str, Any]) -> str | None:
    """Why `schema` is not a valid JSON Schema (2020-12), or None when it is."""
    try:
        Draft202012Validator.check_schema(schema)
    except SchemaError as exc:
        return exc.message
    return None


def check(data: Any, schema: dict[str, Any]) -> list[dict[str, str]]:
    """Errors in `data` against the user's original schema, at most MAX_ERRORS."""
    validator = Draft202012Validator(schema, format_checker=Draft202012Validator.FORMAT_CHECKER)
    errors = sorted(validator.iter_errors(data), key=lambda e: [str(p) for p in e.absolute_path])
    return [{"path": _pointer(e.absolute_path), "message": e.message} for e in errors[:MAX_ERRORS]]


def model_copy(schema: dict[str, Any]) -> dict[str, Any]:
    """A copy of `schema` that strict structured output accepts."""
    defs: dict[str, Any] = {**schema.get("definitions", {}), **schema.get("$defs", {})}
    return cast("dict[str, Any]", _simplify(schema, defs, frozenset()))


def _pointer(path: Iterable[Any]) -> str:
    return "".join(f"/{part}" for part in path) or "/"


def _simplify(node: Any, defs: dict[str, Any], seen: frozenset[str]) -> Any:
    if isinstance(node, list):
        return [_simplify(item, defs, seen) for item in cast("list[Any]", node)]
    if not isinstance(node, dict):
        return node
    node = cast("dict[str, Any]", node)
    ref = node.get("$ref")
    if isinstance(ref, str) and ref.startswith("#/"):
        name = ref.rsplit("/", 1)[-1]
        if name in seen or name not in defs:
            return {"type": "object"}
        return _simplify(defs[name], defs, seen | {name})
    out: dict[str, Any] = {}
    for key, value in node.items():
        if key in _DROPPED or key == "$ref":
            continue
        if key == "minItems" and isinstance(value, int) and value > 1:
            continue
        if key == "properties" and isinstance(value, dict):
            props = cast("dict[str, Any]", value)
            out[key] = {name: _simplify(sub, defs, seen) for name, sub in props.items()}
        else:
            out[key] = _simplify(value, defs, seen)
    types = out.get("type")
    if isinstance(types, list):
        rest = {k: v for k, v in out.items() if k != "type"}
        return {
            "anyOf": [
                {"type": "null"} if t == "null" else _closed({**rest, "type": t})
                for t in cast("list[str]", types)
            ]
        }
    return _closed(out)


def _closed(node: dict[str, Any]) -> dict[str, Any]:
    if node.get("type") == "object" and "additionalProperties" not in node:
        return {**node, "additionalProperties": False}
    return node


__all__ = ["MAX_ERRORS", "check", "model_copy", "schema_problem"]
