from typing import Any

from src.engine.workflow import ExtractNode, Workflow
from src.extraction.config_check import find_extract_config_problems


def make_workflow(**extract: Any) -> Workflow:
    return Workflow.model_validate(
        {
            "name": "w",
            "nodes": [
                {
                    "id": "start",
                    "type": "start",
                    "position": {"x": 0, "y": 0},
                    "data": {"label": "Start"},
                },
                {
                    "id": "x",
                    "type": "extract",
                    "position": {"x": 0, "y": 0},
                    "data": {"label": "Read invoice", "outputShape": "v2", **extract},
                },
                {
                    "id": "end",
                    "type": "end",
                    "position": {"x": 0, "y": 0},
                    "data": {"label": "End"},
                },
            ],
            "edges": [
                {"id": "a", "source": "start", "target": "x"},
                {"id": "b", "source": "x", "target": "end"},
            ],
        }
    )


def test_invalid_schema_blocks() -> None:
    (problem,) = find_extract_config_problems(make_workflow(jsonSchema={"type": "strnig"}))
    assert problem.blocking and "Read invoice" in problem.message and "schema" in problem.message


def test_invalid_example_blocks() -> None:
    (problem,) = find_extract_config_problems(make_workflow(exampleOutput="{nope"))
    assert problem.blocking and "example" in problem.message


def test_example_not_matching_schema_only_advises() -> None:
    (problem,) = find_extract_config_problems(
        make_workflow(jsonSchema={"type": "object", "required": ["n"]}, exampleOutput="{}")
    )
    assert not problem.blocking


def test_old_steps_are_not_checked() -> None:
    wf = make_workflow(jsonSchema={"type": "strnig"})
    node = wf.nodes[1]
    assert isinstance(node, ExtractNode)
    node.data.output_shape = None
    assert find_extract_config_problems(wf) == []


def test_good_settings_have_no_problems() -> None:
    wf = make_workflow(jsonSchema={"type": "object"}, exampleOutput='{"n": 1}')
    assert find_extract_config_problems(wf) == []
