from src.builder.builder_tools import NODE_CLASSES
from src.builder.node_catalog import (
    NODE_PURPOSES,
    build_field_guide,
    build_node_catalog,
    describe_models,
)
from src.builder.prompts import build_system_prompt

EXPECTED_TYPES = {
    "start",
    "end",
    "note",
    "file-trigger",
    "file-write",
    "agent",
    "mcp",
    "http",
    "extract",
    "transform",
    "data-transform",
    "set-state",
    "if-else",
    "decision",
    "while",
    "user-approval",
    "guardrails",
    "vector-db",
    "gamma-ai",
    "email",
    "arcade",
    "join-chunks",
    "jira",
    "confluence",
    "download-pdf",
    "join",
}


def test_catalog_covers_every_workflow_node_type():
    assert set(NODE_PURPOSES) == EXPECTED_TYPES


def test_catalog_mentions_every_type():
    text = build_node_catalog()
    for t in EXPECTED_TYPES:
        assert f"`{t}`" in text


def test_field_guide_covers_every_node_type() -> None:
    guide = build_field_guide(NODE_CLASSES)
    for node_type in NODE_CLASSES:
        assert f"`{node_type}`:" in guide


def test_field_guide_names_the_fields_the_model_kept_leaving_out() -> None:
    lines = {line.split("`")[1]: line for line in build_field_guide(NODE_CLASSES).splitlines()}
    assert "instructions" in lines["agent"] and "model" in lines["agent"]
    assert "piiEnabled (bool)" in lines["guardrails"]
    assert "mcpServerId" in lines["mcp"]
    assert "label" not in lines["agent"]  # passed separately to create_node


def test_field_guide_leaves_out_atlassian_connection_identity() -> None:
    """domain/email identify the Atlassian account that goes with the API token.

    Listed in the guide, the model fills them with invented values
    (``acme.atlassian.net``) instead of calling request_credential.
    """
    lines = {line.split("`")[1]: line for line in build_field_guide(NODE_CLASSES).splitlines()}
    for node_type, real_setting in (("jira", "jql (text)"), ("confluence", "spaceKey (text)")):
        assert "domain (" not in lines[node_type]
        assert "email (" not in lines[node_type]
        assert real_setting in lines[node_type]
    # Other email fields are real workflow settings, not connection identity.
    assert "emailTo" in lines["email"]
    assert "approverEmail" in lines["user-approval"]


def test_field_guide_marks_required_fields_and_literal_choices() -> None:
    lines = {line.split("`")[1]: line for line in build_field_guide(NODE_CLASSES).splitlines()}
    assert "instruction* (text)" in lines["decision"]
    assert "actionOnViolation (block|warn)" in lines["guardrails"]


def test_model_list_lists_ids_or_says_to_leave_unset() -> None:
    assert "`anthropic/claude-sonnet-4-5` (Sonnet)" in describe_models(
        {"anthropic/claude-sonnet-4-5": "Sonnet"}
    )
    assert "leave `model` unset" in describe_models({})


def test_system_prompt_includes_field_guide_and_models() -> None:
    prompt = build_system_prompt("(empty)", {"openai/gpt-5": None})
    assert "piiEnabled" in prompt
    assert "`openai/gpt-5`" in prompt


def test_field_guide_leaves_out_secrets_and_ui_bookkeeping() -> None:
    """Listing credential fields invites the model to invent values for them;
    credentials must come from the user via request_credential."""
    guide = build_field_guide(NODE_CLASSES)
    for hidden in ("apiToken", "vectorDbApiKey", "nodeType"):
        assert hidden not in guide


def test_system_prompt_tells_builder_to_leave_email_from_empty() -> None:
    """2026-11-27: the builder invented a From on an unverified domain and the send
    failed with a 403. The platform's verified sender is used when From is empty."""
    prompt = build_system_prompt("(empty)", {"openai/gpt-5": None})
    assert "emailFrom" in prompt
    assert "empty" in prompt.split("emailFrom", 1)[1].split("\n\n", 1)[0]
    assert "never invent" in prompt.lower()


def test_transform_purpose_describes_a_safe_expression_not_python() -> None:
    """2026-11-28 docs audit: the catalog told the builder `transform` runs sandboxed
    Python (E2B). It evaluates one simpleeval expression over state, so a model that
    believed the catalog wrote Python statements into `transformScript` that cannot run."""
    purpose = NODE_PURPOSES["transform"].lower()
    assert "expression" in purpose
    assert "python" not in purpose
    assert "e2b" not in purpose
    assert "sandboxed" not in purpose


def test_join_purpose_says_it_waits_for_parallel_paths() -> None:
    """A Join fed by parallel paths is a barrier that runs once when every path arrives;
    the builder needs that to place it, not just "converge branches"."""
    purpose = NODE_PURPOSES["join"].lower()
    assert "wait" in purpose
    assert "parallel" in purpose
    assert "once" in purpose


def test_join_purpose_says_any_step_waits_for_parallel_paths() -> None:
    """ADR-0040: every step reached by parallel paths waits for them, so the builder must not
    think a Join is required to stop a step running twice."""
    purpose = NODE_PURPOSES["join"].lower()
    assert "any other step reached by parallel paths also waits" in purpose
    assert "optional" in purpose
