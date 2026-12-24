"""Known values: fields of an extraction result that the workflow already knows.

A designer maps a dotted path in the result (`document.sha256`) to a value from
the run (`{{file.sha256}}`). The values are written into the model's result
before the schema check, so a model never has to guess them (a checksum, a file
name, a timestamp) and its guess can never reach the output.
"""

from __future__ import annotations

from typing import Any, cast


class KnownValueError(ValueError):
    """A known value cannot be placed: a bad path, or the result has another shape there."""


def path_problem(path: str) -> str | None:
    """Why `path` cannot name a field, or None. Used on save and at run time."""
    if not path.strip():
        return "a known value has an empty field path"
    if any(not segment.strip() for segment in path.split(".")):
        return f"known value field path {path!r} has an empty part (check the dots)"
    return None


def apply_known_values(data: Any, known: dict[str, Any]) -> Any:
    """Return a copy of `data` with every known value set at its path.

    Missing objects along a path are created. A path that runs into something
    other than an object (a list, text, a number) is an error: overwriting it
    would silently throw the model's data away.
    """
    if not known:
        return data
    if not isinstance(data, dict):
        raise KnownValueError(
            "known values need the result to be a JSON object, "
            f"but the model returned {type(data).__name__}"
        )
    result = _copy_objects(cast("dict[str, Any]", data))
    for path, value in known.items():
        if problem := path_problem(path):
            raise KnownValueError(problem)
        *parents, leaf = path.split(".")
        current = result
        walked: list[str] = []
        for segment in parents:
            walked.append(segment)
            child = current.get(segment)
            if child is None:
                child = {}
                current[segment] = child
            elif not isinstance(child, dict):
                raise KnownValueError(
                    f"known value {path!r}: {'.'.join(walked)!r} is "
                    f"{type(child).__name__} in the result, not an object"
                )
            current = cast("dict[str, Any]", child)
        current[leaf] = value
    return result


def _copy_objects(data: dict[str, Any]) -> dict[str, Any]:
    """Copy the nested objects a path may write into; lists and leaves are shared."""
    return {
        key: _copy_objects(cast("dict[str, Any]", value)) if isinstance(value, dict) else value
        for key, value in data.items()
    }


__all__ = ["KnownValueError", "apply_known_values", "path_problem"]
