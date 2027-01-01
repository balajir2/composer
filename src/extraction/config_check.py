"""Problems with upgraded Extract steps' settings, for save warnings and the run gate."""

import json
from typing import NamedTuple

from src.engine.workflow import ExtractNode, Workflow
from src.extraction.known_values import path_problem
from src.extraction.schema import SchemaUnusableError, check, schema_problem


class ExtractConfigProblem(NamedTuple):
    node_id: str
    message: str
    # True: running refuses the canvas. False: advice only.
    blocking: bool


def find_extract_config_problems(workflow: Workflow) -> list[ExtractConfigProblem]:
    """Bad schema, example or known-value paths on upgraded (`outputShape == "v2"`) Extract steps."""
    problems: list[ExtractConfigProblem] = []
    for node in workflow.nodes:
        if not isinstance(node, ExtractNode) or node.data.output_shape != "v2":
            continue
        name = node.data.label or node.id
        for path in node.data.known_values or {}:
            if bad_path := path_problem(path):
                problems.append(ExtractConfigProblem(node.id, f'Step "{name}": {bad_path}.', True))
        schema = node.data.json_schema
        bad_schema = schema_problem(schema) if schema else None
        if bad_schema:
            problems.append(
                ExtractConfigProblem(
                    node.id,
                    f'Step "{name}": the output schema is not a valid JSON Schema: {bad_schema}',
                    True,
                )
            )
        text = node.data.example_output
        if not text or not text.strip():
            continue
        try:
            example = json.loads(text)
        except json.JSONDecodeError:
            problems.append(
                ExtractConfigProblem(
                    node.id, f'Step "{name}": the example output is not valid JSON.', True
                )
            )
            continue
        if not schema or bad_schema:
            continue
        try:
            mismatch = bool(check(example, schema))
        except SchemaUnusableError as exc:
            problems.append(
                ExtractConfigProblem(
                    node.id, f'Step "{name}": the output schema cannot be used: {exc}', True
                )
            )
            continue
        if mismatch:
            problems.append(
                ExtractConfigProblem(
                    node.id,
                    f'Step "{name}": the example output does not match the output schema.',
                    False,
                )
            )
    return problems


__all__ = ["ExtractConfigProblem", "find_extract_config_problems"]
