"""OAB-parity `{{...}}` variable substitution engine.

Mirrors lib/workflow/variable-substitution.ts. Supports flat keys,
dotted paths, explicit `state.variables.` / `state.nodeResults.`
prefixes, and blocks prototype-pollution segments.

See ADR-0007 and Phase 2 spec §7.
"""

import json
import re
from typing import Any, cast

from src.engine.state import WorkflowStateDict

_PATTERN = re.compile(r"\{\{([^}]+)\}\}")
# Public name for callers that need to spot a placeholder left unresolved.
PLACEHOLDER = _PATTERN

# Block both JS prototype-pollution keys (OAB) and Python dunder-attacks.
_UNSAFE_SEGMENTS: frozenset[str] = frozenset(
    {
        "__proto__",
        "constructor",
        "prototype",
        "__class__",
        "__dict__",
        "__globals__",
        "__builtins__",
        "__subclasses__",
    }
)


def substitute(template: str, state: WorkflowStateDict) -> str:
    """Render `template` with `{{path}}` placeholders resolved from `state`.

    Unresolved placeholders render as the literal `{{path}}` text (matches OAB).
    """
    return _PATTERN.sub(lambda m: _resolve(m.group(1).strip(), state), template)


def _resolve(path: str, state: WorkflowStateDict) -> str:
    value = _lookup(path, state)
    if value is None:
        return f"{{{{{path}}}}}"  # fallback on miss
    return value if isinstance(value, str) else json.dumps(value)


def _lookup(path: str, state: WorkflowStateDict) -> Any:
    """The value at `path`, or None when nothing is there."""
    segments = path.split(".")
    # Explicit state.<root>.<rest> prefix
    if segments[0] == "state":
        if len(segments) < 3:
            return None
        root_name = segments[1]
        rest = segments[2:]
        if root_name == "variables":
            root: Any = state["variables"]
        elif root_name == "nodeResults":
            root = state["node_results"]
        else:
            return None
        return _walk(root, rest)
    return _walk(state["variables"], segments)


def _walk(root: Any, segments: list[str]) -> Any:
    current = root
    for seg in segments:
        if seg in _UNSAFE_SEGMENTS:
            return None
        if isinstance(current, dict):
            current = cast("dict[str, Any]", current).get(seg)
        else:
            return None
        if current is None:
            return None
    return current


_SINGLE = re.compile(r"^\{\{([^}]+)\}\}$")


def resolve_template(template: str, state: WorkflowStateDict) -> Any:
    """Like `substitute`, but a template that is exactly one `{{path}}` keeps the
    value's own type (a number, an object), as a JSON field needs. An unresolved
    single placeholder stays the literal text, as in `substitute`."""
    match = _SINGLE.match(template.strip())
    if match:
        value = _lookup(match.group(1).strip(), state)
        if value is not None:
            return value
    return substitute(template, state)


def substitute_in_value(value: Any, state: WorkflowStateDict) -> Any:
    """Recursively apply {{...}} substitution over nested structures.

    Rules:
      - str: substitute via `substitute()`
      - dict: recurse into values; keys are left untouched
      - list: recurse into items
      - any other type (int, bool, None, etc.): returned unchanged
    """
    if isinstance(value, str):
        return substitute(value, state)
    if isinstance(value, dict):
        value = cast("dict[str, Any]", value)
        return {k: substitute_in_value(v, state) for k, v in value.items()}
    if isinstance(value, list):
        value = cast("list[Any]", value)
        return [substitute_in_value(item, state) for item in value]
    return value


__all__ = ["PLACEHOLDER", "resolve_template", "substitute", "substitute_in_value"]
