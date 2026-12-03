"""Generated per-workflow pages: ordering, markers, redaction and settings."""

from datetime import UTC, datetime
from types import SimpleNamespace
from typing import Any

from src.api.workflows import WorkflowRead, _to_workflow_read  # pyright: ignore[reportPrivateUsage]
from src.documents.workflow_doc import build_workflow_doc
from src.engine.workflow import JIRA_TOKEN_REDACTED

_TOKEN = "super-secret-plaintext-token"


def _node(node_id: str, node_type: str, y: float, x: float = 0, **data: Any) -> dict[str, Any]:
    return {
        "id": node_id,
        "type": node_type,
        "position": {"x": x, "y": y},
        "data": {"label": data.pop("label", node_id), **data},
    }


def _edge(source: str, target: str, branch: str | None = None) -> dict[str, Any]:
    return {"id": f"{source}-{target}", "source": source, "target": target, "branch": branch}


def _read(nodes: list[dict[str, Any]], edges: list[dict[str, Any]], **extra: Any) -> WorkflowRead:
    now = datetime(2026, 12, 2, tzinfo=UTC)
    row = SimpleNamespace(
        id="wf1",
        user_id="u1",
        name="Triage",
        description="Sorts tickets",
        category=None,
        tags=[],
        difficulty=None,
        estimated_time=None,
        nodes=nodes,
        edges=edges,
        version=None,
        is_template=False,
        is_public=True,
        is_production=False,
        external_slug=None,
        created_at=now,
        updated_at=now,
    )
    for key, value in extra.items():
        setattr(row, key, value)
    return _to_workflow_read(row, with_warnings=True)


def _branching() -> WorkflowRead:
    return _read(
        [
            _node(
                "start",
                "start",
                0,
                inputVariables=[
                    {"name": "ticket", "type": "text", "required": True, "description": "Body"},
                    {"name": "urgent", "type": "boolean"},
                ],
            ),
            _node("check", "if-else", 100, condition="len(ticket) > 10"),
            _node("file", "jira", 200, x=-100, label="File issue", apiToken=_TOKEN, jql=""),
            _node("ping", "http", 200, x=100, label="Ping", httpUrl="https://example.com"),
            _node("merge", "join", 300),
            _node("done", "end", 400, label="Result"),
        ],
        [
            _edge("start", "check"),
            _edge("check", "file", "true"),
            _edge("check", "ping", "false"),
            _edge("file", "merge"),
            _edge("ping", "merge"),
            _edge("merge", "done"),
        ],
    )


def _parallel() -> WorkflowRead:
    return _read(
        [
            _node("start", "start", 0),
            _node("a", "transform", 100, x=-50),
            _node("b", "transform", 100, x=50),
            _node("c", "set-state", 200),
            _node("done", "end", 300),
        ],
        [
            _edge("start", "a"),
            _edge("start", "b"),
            _edge("a", "c"),
            _edge("b", "c"),
            _edge("c", "done"),
        ],
    )


def _loop() -> WorkflowRead:
    return _read(
        [
            _node("start", "start", 0),
            _node("loop", "while", 100, condition="x < 3"),
            _node("work", "set-state", 200),
            _node("done", "end", 300),
        ],
        [
            _edge("start", "loop"),
            _edge("loop", "work", "body"),
            _edge("work", "loop"),
            _edge("loop", "done", "exit"),
        ],
    )


def test_header_fields_use_camel_case_aliases() -> None:
    doc = build_workflow_doc(_branching())
    dumped = doc.model_dump(by_alias=True)
    assert dumped["id"] == "wf1"
    assert dumped["name"] == "Triage"
    assert dumped["ownerId"] == "u1"
    assert dumped["isPublic"] is True
    assert dumped["updatedAt"].startswith("2026-12-02")
    assert dumped["steps"][0]["id"] == "start"


def test_steps_are_in_run_order_with_canvas_tie_break() -> None:
    doc = build_workflow_doc(_branching())
    assert [s.id for s in doc.steps] == ["start", "check", "file", "ping", "merge", "done"]


def test_steps_skip_loop_back_edges() -> None:
    doc = build_workflow_doc(_loop())
    assert [s.id for s in doc.steps] == ["start", "loop", "work", "done"]


def test_step_next_lists_outgoing_edges_with_branches() -> None:
    doc = build_workflow_doc(_branching())
    check = next(s for s in doc.steps if s.id == "check")
    assert [(e.target, e.branch) for e in check.next] == [("file", "true"), ("ping", "false")]


def test_secret_never_appears_and_shows_the_redaction_marker() -> None:
    doc = build_workflow_doc(_branching())
    jira = next(s for s in doc.steps if s.id == "file")
    assert ("apiToken", JIRA_TOKEN_REDACTED) in jira.settings
    assert _TOKEN not in doc.model_dump_json()


def test_unredacted_secret_is_masked_anyway() -> None:
    raw = _branching().model_copy(deep=True)
    for node in raw.nodes:
        if node["id"] == "file":
            node["data"]["apiToken"] = _TOKEN
    doc = build_workflow_doc(raw)
    assert _TOKEN not in doc.model_dump_json()


def test_settings_exclude_bookkeeping_and_empty_values() -> None:
    doc = build_workflow_doc(_branching())
    jira = next(s for s in doc.steps if s.id == "file")
    names = [name for name, _ in jira.settings]
    assert "label" not in names
    assert "jql" not in names
    http = next(s for s in doc.steps if s.id == "ping")
    assert ("httpUrl", "https://example.com") in http.settings


def test_long_settings_are_truncated_with_an_ellipsis() -> None:
    read = _read(
        [_node("start", "start", 0), _node("n", "set-state", 100, stateValue="x" * 500)],
        [_edge("start", "n")],
    )
    doc = build_workflow_doc(read)
    value = dict(next(s for s in doc.steps if s.id == "n").settings)["stateValue"]
    assert len(value) == 200
    assert value.endswith("…")


def test_node_markers_for_branches_and_loops() -> None:
    nodes = {n.id: n for n in build_workflow_doc(_branching()).nodes}
    assert nodes["check"].branch is True
    assert nodes["file"].branch is False
    assert nodes["check"].loop is False
    loop_nodes = {n.id: n for n in build_workflow_doc(_loop()).nodes}
    assert loop_nodes["loop"].branch is True
    assert loop_nodes["loop"].loop is True
    assert loop_nodes["work"].loop is True
    assert loop_nodes["start"].loop is False
    assert loop_nodes["done"].loop is False


def test_waits_marks_the_step_that_joins_parallel_paths() -> None:
    nodes = {n.id: n for n in build_workflow_doc(_parallel()).nodes}
    assert nodes["c"].waits is True
    assert nodes["a"].waits is False
    assert nodes["done"].waits is False


def test_alternative_branches_do_not_wait() -> None:
    nodes = {n.id: n for n in build_workflow_doc(_branching()).nodes}
    assert nodes["merge"].waits is False


def test_node_position_and_label() -> None:
    node = next(n for n in build_workflow_doc(_branching()).nodes if n.id == "file")
    assert node.label == "File issue"
    assert node.position == {"x": -100.0, "y": 200.0}
    assert node.type == "jira"


def test_inputs_come_from_the_start_node() -> None:
    doc = build_workflow_doc(_branching())
    assert [(i.name, i.type, i.required) for i in doc.inputs] == [
        ("ticket", "text", True),
        ("urgent", "boolean", False),
    ]
    assert doc.inputs[0].description == "Body"


def test_outputs_list_end_labels() -> None:
    assert build_workflow_doc(_branching()).outputs == ["Result"]


def test_warnings_mirror_the_read() -> None:
    read = _read(
        [
            _node("start", "start", 0),
            _node("check", "if-else", 100, condition="True"),
            _node("done", "end", 200),
        ],
        [_edge("start", "check"), _edge("check", "done", "true")],
    )
    assert read.warnings
    doc = build_workflow_doc(read)
    assert [(w.code, w.node_id, w.branch, w.message) for w in doc.warnings] == [
        (w.code, w.node_id, w.branch, w.message) for w in read.warnings
    ]


def test_notes_are_nodes_but_not_steps() -> None:
    read = _read(
        [_node("start", "start", 0), _node("memo", "note", 50, content="hi")],
        [_edge("start", "memo")],
    )
    doc = build_workflow_doc(read)
    assert "memo" in {n.id for n in doc.nodes}
    assert [s.id for s in doc.steps] == ["start"]


def test_can_edit_is_passed_through_and_defaults_to_false() -> None:
    assert build_workflow_doc(_branching()).can_edit is False
    assert build_workflow_doc(_branching(), can_edit=True).can_edit is True
    dumped = build_workflow_doc(_branching(), can_edit=True).model_dump(by_alias=True)
    assert dumped["canEdit"] is True
