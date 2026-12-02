"""The step reference: every node type, generated from the builder's catalog and models.

Purpose lines and credential hints come from ``src/builder/node_catalog.py``; the
settings table is read off each node type's Pydantic data model, so the reference
cannot drift from what the Designer and the engine actually accept.
"""

import json

from pydantic import BaseModel
from pydantic_core import PydanticUndefined

from src.builder.builder_tools import NODE_CLASSES
from src.builder.node_catalog import (
    _GUIDE_SKIP,  # pyright: ignore[reportPrivateUsage]
    NODE_CREDENTIALS,
    NODE_PURPOSES,
    SECRET_FIELD,
    describe_type,
)

CATEGORIES: dict[str, list[str]] = {
    "Flow": ["start", "end", "join", "note", "if-else", "decision", "while"],
    "AI": ["agent", "extract", "guardrails", "mcp"],
    "Data": ["transform", "data-transform", "set-state", "join-chunks", "vector-db"],
    "Integrations": ["http", "email", "jira", "confluence", "arcade", "gamma-ai"],
    "Files": ["file-trigger", "file-write", "download-pdf"],
    "People": ["user-approval"],
}

_CATEGORY_OF = {t: category for category, types in CATEGORIES.items() for t in types}

LABELS: dict[str, str] = {
    "if-else": "If / Else",
    "user-approval": "Approval",
    "gamma-ai": "Gamma",
    "vector-db": "Vector database",
    "mcp": "MCP tool",
    "http": "HTTP request",
    "file-trigger": "File trigger",
}

_WAIT_NOTE = (
    "If two or more parallel paths lead into this step, it waits for all of them and runs once."
)

# These never have two parallel paths leading into them.
_NO_WAIT_NOTE = {"note", "start"}

NOTES: dict[str, list[str]] = {
    "join": [
        "Waits for every parallel path that leads into it and runs once; any other step "
        "does the same (ADR-0040), so a Join is optional and only makes the merge visible.",
        "When it is fed by alternative branches (If / Else, Decision) it just passes through.",
    ],
    "if-else": [
        "Both branches must be connected; a workflow with an open branch is refused when it "
        "runs, is published or is invoked.",
        "The two branches are alternatives: a step after them does not wait for the branch "
        "that was not taken.",
    ],
    "decision": [
        "Both branches (or every option in choice mode) must be connected.",
        "Branches are alternatives: a step after them does not wait for the branch that was "
        "not taken.",
    ],
    "while": [
        "Has two branches: body (repeats while the condition holds) and exit (taken once it "
        "stops holding).",
        "Stops after at most 100 iterations, whatever the condition says.",
        "A step reached only from inside the loop is part of the loop and gets no warning. "
        "Two shapes repeat and raise a loop_repeats warning on save: a step also fed from "
        "outside the loop (it runs once per iteration, plus once after the loop), and a "
        "single-input End that the loop reaches on every iteration.",
    ],
    "user-approval": [
        "Pauses the run until someone approves or rejects it; resume it from the approval "
        "link or from Runs.",
    ],
    "end": [
        "Captures the workflow output. With several End steps, the one that finishes provides it.",
    ],
    "note": ["Never runs; it only annotates the canvas."],
}


class StepField(BaseModel):
    name: str
    type: str
    required: bool
    default: str | None
    description: str | None
    secret: bool


class StepSummary(BaseModel):
    type: str
    label: str
    category: str
    purpose: str


class StepReference(BaseModel):
    type: str
    label: str
    category: str
    purpose: str
    credentials: list[str]
    fields: list[StepField]
    notes: list[str]


def _label(node_type: str) -> str:
    return LABELS.get(node_type) or node_type.replace("-", " ").title()


def list_steps() -> list[StepSummary]:
    """Every step type, grouped by category in CATEGORIES order."""
    return [
        StepSummary(
            type=t,
            label=_label(t),
            category=category,
            purpose=NODE_PURPOSES[t],
        )
        for category, types in CATEGORIES.items()
        for t in types
    ]


def _fields(node_type: str) -> list[StepField]:
    node_cls = NODE_CLASSES.get(node_type)
    if node_cls is None:
        return []
    data_cls = node_cls.model_fields["data"].annotation
    if not (isinstance(data_cls, type) and issubclass(data_cls, BaseModel)):
        return []
    fields: list[StepField] = []
    for name, info in data_cls.model_fields.items():
        shown = info.alias or name
        if shown in _GUIDE_SKIP:
            continue
        secret = bool(SECRET_FIELD.search(shown))
        required = info.is_required()
        default = None
        if not (required or secret or info.default is PydanticUndefined or info.default is None):
            default = json.dumps(info.default, default=str, ensure_ascii=False)
        fields.append(
            StepField(
                name=shown,
                type=describe_type(info.annotation),
                required=required,
                default=default,
                description=info.description,
                secret=secret,
            )
        )
    return fields


def get_step(node_type: str) -> StepReference | None:
    """The full reference for one step type, or None when the type is unknown."""
    if node_type not in NODE_PURPOSES:
        return None
    return StepReference(
        type=node_type,
        label=_label(node_type),
        category=_CATEGORY_OF[node_type],
        purpose=NODE_PURPOSES[node_type],
        credentials=list(NODE_CREDENTIALS.get(node_type, [])),
        fields=_fields(node_type),
        notes=[
            *NOTES.get(node_type, []),
            *([] if node_type in _NO_WAIT_NOTE else [_WAIT_NOTE]),
        ],
    )
