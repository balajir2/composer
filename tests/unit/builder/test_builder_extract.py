from typing import Any

from src.builder.builder_tools import (
    BuilderContext,
    _try_build_node,  # pyright: ignore[reportPrivateUsage]
    make_builder_tools,
)
from src.builder.draft import Draft
from src.builder.node_catalog import NODE_PURPOSES


def _create(ctx: BuilderContext, node_type: str, node_id: str, data: dict[str, Any]) -> str:
    tools = {t.name: t for t in make_builder_tools(ctx)}
    return str(
        tools["create_node"].invoke(
            {"node_type": node_type, "node_id": node_id, "label": node_id, "data": data}
        )
    )


def test_purpose_describes_document_extraction() -> None:
    purpose = NODE_PURPOSES["extract"]
    for word in ("instructions", "schema", "long documents"):
        assert word in purpose


def test_created_extract_node_defaults_to_the_document_shape() -> None:
    ctx = BuilderContext(draft=Draft(), events=[])
    assert _create(ctx, "extract", "x", {}).startswith("ok")
    assert ctx.draft.nodes["x"].data.output_shape == "v2"  # type: ignore[attr-defined]  # pyright: ignore[reportAttributeAccessIssue,reportUnknownMemberType]


def test_explicit_extract_data_is_kept() -> None:
    ctx = BuilderContext(draft=Draft(), events=[])
    assert _create(ctx, "extract", "x", {"outputShape": "v2", "instructions": "x"}).startswith("ok")
    data: Any = ctx.draft.nodes["x"].data
    assert data.output_shape == "v2"
    assert data.instructions == "x"


def test_other_node_types_are_unaffected() -> None:
    ctx = BuilderContext(draft=Draft(), events=[])
    assert _create(ctx, "agent", "a", {}).startswith("ok")
    assert "output_shape" not in ctx.draft.nodes["a"].data.model_dump()


def test_update_does_not_upgrade_an_old_extract_node() -> None:
    ctx = BuilderContext(draft=Draft(), events=[])
    node, problem = _try_build_node("extract", "x", {"label": "x"})
    assert node is not None, problem
    ctx.draft.nodes["x"] = node
    tools = {t.name: t for t in make_builder_tools(ctx)}
    assert str(tools["update_node"].invoke({"node_id": "x", "data": {"label": "y"}})).startswith(
        "ok"
    )
    data: Any = ctx.draft.nodes["x"].data
    assert data.output_shape != "v2"
