"""The user's JSON Schema: a simplified copy for the model, and checks against the original.

The model copy is what strict structured output can enforce. Everything it drops is
still enforced afterwards by `check`, which uses the user's original schema.
"""

import importlib
import re
from collections.abc import Iterable, Iterator
from typing import Any, cast

from jsonschema import Draft202012Validator
from jsonschema.exceptions import SchemaError
from referencing import Registry
from referencing.exceptions import Unresolvable
from referencing.jsonschema import DRAFT202012

MAX_ERRORS = 50

# The regex parser is private, but it is the one way to see a pattern's structure
# without running it; it is stable across the supported 3.11 and 3.12.
_re_parser: Any = importlib.import_module("re._parser")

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


class SchemaUnusableError(ValueError):
    """The schema cannot be applied (for example, a reference that points to nothing)."""


def schema_problem(schema: dict[str, Any]) -> str | None:
    """Why `schema` cannot be used (not valid 2020-12, bad reference or pattern), or None."""
    try:
        Draft202012Validator.check_schema(schema)
    except SchemaError as exc:
        return exc.message
    return _reference_problem(schema) or _pattern_problem(schema)


def check(data: Any, schema: dict[str, Any]) -> list[dict[str, str]]:
    """Errors in `data` against the user's original schema, at most MAX_ERRORS.

    Raises SchemaUnusableError when the schema cannot be applied. Callers refuse a
    schema with a `schema_problem` first, so this is defence in depth.
    """
    validator = Draft202012Validator(schema, format_checker=Draft202012Validator.FORMAT_CHECKER)
    try:
        errors = sorted(
            validator.iter_errors(data), key=lambda e: [str(p) for p in e.absolute_path]
        )
    except Unresolvable as exc:
        raise SchemaUnusableError(
            f"the schema has a reference that points to nothing: {exc}"
        ) from exc
    except Exception as exc:
        if type(exc).__module__.startswith("referencing"):
            raise SchemaUnusableError(f"the schema has an unusable reference: {exc}") from exc
        raise
    return [{"path": _pointer(e.absolute_path), "message": e.message} for e in errors[:MAX_ERRORS]]


# Keywords whose values are data, not schemas.
_DATA_KEYWORDS = frozenset({"const", "enum", "default", "examples"})
# Keywords whose values are maps of name -> schema.
_SCHEMA_MAPS = frozenset(
    {"properties", "patternProperties", "$defs", "definitions", "dependentSchemas"}
)


def _subschemas(node: Any) -> Iterator[dict[str, Any]]:
    """Every schema object in `node`, itself included."""
    if isinstance(node, list):
        for item in cast("list[Any]", node):
            yield from _subschemas(item)
    elif isinstance(node, dict):
        schema = cast("dict[str, Any]", node)
        yield schema
        for key, value in schema.items():
            if key in _DATA_KEYWORDS:
                continue
            if key in _SCHEMA_MAPS and isinstance(value, dict):
                for sub in cast("dict[str, Any]", value).values():
                    yield from _subschemas(sub)
            else:
                yield from _subschemas(value)


def _reference_problem(schema: dict[str, Any]) -> str | None:
    refs = [sub["$ref"] for sub in _subschemas(schema) if isinstance(sub.get("$ref"), str)]
    if not refs:
        return None
    resource = DRAFT202012.create_resource(schema)
    resolver = (Registry().with_resource("", resource)).resolver_with_root(resource)
    for ref in refs:
        if not ref.startswith("#"):
            return f"only references inside the schema (starting with #) are supported: {ref}"
        try:
            resolver.lookup(ref)
        except Unresolvable:
            return f"reference {ref} points to nothing in the schema"
        except Exception:  # a malformed pointer is also a reference to nothing
            return f"reference {ref} points to nothing in the schema"
    return None


def _pattern_problem(schema: dict[str, Any]) -> str | None:
    for sub in _subschemas(schema):
        patterns: list[str] = []
        if isinstance(sub.get("pattern"), str):
            patterns.append(sub["pattern"])
        pp = sub.get("patternProperties")
        if isinstance(pp, dict):
            patterns.extend(cast("dict[str, Any]", pp))
        for pattern in patterns:
            why = _unsafe_pattern(pattern)
            if why:
                return why
    return None


_MAX_REPEATS = frozenset({_re_parser.MAX_REPEAT, _re_parser.MIN_REPEAT})


def _unsafe_pattern(pattern: str) -> str | None:
    """Why `pattern` could make checking very slow (or cannot compile), or None.

    Python's `re` cannot be interrupted, so a repeat inside a repeat (the shape behind
    catastrophic backtracking) is refused rather than run.
    """
    try:
        re.compile(pattern)
        parsed = _re_parser.parse(pattern)
    except (re.error, RecursionError, OverflowError) as exc:
        return f'pattern "{pattern}" is not a valid regular expression: {exc}'
    if _nested_repeat(parsed, inside_repeat=False):
        return (
            f'pattern "{pattern}" could make checking very slow '
            "(a repeat inside a repeat); simplify it"
        )
    return None


def _nested_repeat(items: Any, *, inside_repeat: bool) -> bool:
    for item in _children(items):
        op, arg = item
        if op in _MAX_REPEATS:
            _low, high, sub = arg
            repeats = high > 1
            if repeats and inside_repeat:
                return True
            if _nested_repeat(sub, inside_repeat=inside_repeat or repeats):
                return True
        elif op == _re_parser.BRANCH:
            if inside_repeat:
                return True
            if any(_nested_repeat(branch, inside_repeat=False) for branch in arg[1]):
                return True
        else:
            for part in cast("tuple[Any, ...]", arg if isinstance(arg, tuple) else (arg,)):
                if _is_pattern_seq(part) and _nested_repeat(part, inside_repeat=inside_repeat):
                    return True
    return False


def _children(items: Any) -> list[tuple[Any, Any]]:
    return list(items)


def _is_pattern_seq(part: Any) -> bool:
    if isinstance(part, _re_parser.SubPattern):
        return True
    return (
        isinstance(part, list)
        and bool(part)
        and all(
            isinstance(x, tuple) and len(cast("tuple[Any, ...]", x)) == 2
            for x in cast("list[Any]", part)
        )
    )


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
    # Only objects with named properties are closed: a free-form object (no
    # `properties`) would otherwise be forced to `{}` by strict structured output.
    if node.get("type") == "object" and "properties" in node and "additionalProperties" not in node:
        return {**node, "additionalProperties": False}
    return node


__all__ = ["MAX_ERRORS", "SchemaUnusableError", "check", "model_copy", "schema_problem"]
