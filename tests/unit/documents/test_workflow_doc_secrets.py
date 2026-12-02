"""The docs layer masks secrets itself, on top of the workflow API's redaction."""

import logging
from datetime import UTC, datetime
from types import SimpleNamespace
from typing import Any

import pytest

from src.api.workflows import WorkflowRead
from src.documents.workflow_doc import WorkflowDoc, build_workflow_doc
from src.security.encryption import REDACTED_MARKER


def _node(node_id: str, node_type: str, y: float, **data: Any) -> dict[str, Any]:
    return {
        "id": node_id,
        "type": node_type,
        "position": {"x": 0, "y": y},
        "data": {"label": node_id, **data},
    }


def _edge(source: str, target: str) -> dict[str, Any]:
    return {"id": f"{source}-{target}", "source": source, "target": target, "branch": None}


def _raw_read(nodes: list[dict[str, Any]], edges: list[dict[str, Any]]) -> WorkflowRead:
    """A WorkflowRead built WITHOUT the API's redaction, to test the docs layer alone."""
    now = datetime(2026, 12, 2, tzinfo=UTC)
    row = SimpleNamespace(
        id="wf1",
        user_id="u1",
        name="Secrets",
        description=None,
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
    return WorkflowRead.model_validate(row)


def _doc(node: dict[str, Any]) -> WorkflowDoc:
    return build_workflow_doc(
        _raw_read([_node("start", "start", 0), node], [_edge("start", node["id"])])
    )


def _settings(doc: WorkflowDoc, node_id: str) -> dict[str, str]:
    return dict(next(s for s in doc.steps if s.id == node_id).settings)


def _assert_absent(doc: WorkflowDoc, *secrets: str) -> None:
    dumped = doc.model_dump_json()
    for secret in secrets:
        assert secret not in dumped, secret
    assert "enc:" not in dumped


def test_secret_named_setting_with_dict_value_does_not_crash() -> None:
    doc = _doc(_node("n", "http", 100, tokenMap={"a": "x-secret-val"}))
    assert _settings(doc, "n")["tokenMap"] == REDACTED_MARKER
    _assert_absent(doc, "x-secret-val")


def test_secret_named_setting_with_list_value_does_not_crash() -> None:
    doc = _doc(_node("n", "http", 100, tokenList=["list-secret-1"]))
    assert _settings(doc, "n")["tokenList"] == REDACTED_MARKER
    _assert_absent(doc, "list-secret-1")


def test_http_header_dict_masks_secret_looking_names_only() -> None:
    headers = {
        "Authorization": "Bearer hdr-secret-1",
        "X-Custom-Token": "hdr-secret-2",
        "X-Secret": "hdr-secret-3",
        "Cookie": "sid=hdr-secret-4",
        "Content-Type": "application/json",
    }
    doc = _doc(_node("n", "http", 100, httpHeaders=headers))
    shown = _settings(doc, "n")["httpHeaders"]
    assert "application/json" in shown
    assert "Content-Type" in shown
    _assert_absent(doc, "hdr-secret-1", "hdr-secret-2", "hdr-secret-3", "hdr-secret-4")


def test_http_header_list_form_masks_values_by_key_or_name() -> None:
    headers = [
        {"key": "X-Foo-Token", "value": "pair-secret-1"},
        {"name": "Authorization", "value": "pair-secret-2"},
        {"key": "Accept", "value": "text/plain"},
    ]
    doc = _doc(_node("n", "http", 100, httpHeaders=headers))
    shown = _settings(doc, "n")["httpHeaders"]
    assert "text/plain" in shown
    _assert_absent(doc, "pair-secret-1", "pair-secret-2")


def test_url_query_secrets_are_masked_and_other_params_survive() -> None:
    url = "https://example.com/p?api_key=url-secret-1&q=ok&Signature=url-secret-2"
    doc = _doc(_node("n", "http", 100, httpUrl=url))
    shown = _settings(doc, "n")["httpUrl"]
    assert "q=ok" in shown
    assert shown.startswith("https://example.com/p?")
    _assert_absent(doc, "url-secret-1", "url-secret-2")


def test_url_userinfo_is_dropped() -> None:
    doc = _doc(_node("n", "http", 100, httpUrl="https://bob:hunter2@host.example/x"))
    shown = _settings(doc, "n")["httpUrl"]
    assert shown == "https://host.example/x"
    _assert_absent(doc, "hunter2", "bob")


def test_plain_url_is_untouched() -> None:
    doc = _doc(_node("n", "http", 100, httpUrl="https://example.com/a?q=1&page={{page}}"))
    assert _settings(doc, "n")["httpUrl"] == "https://example.com/a?q=1&page={{page}}"


def test_vector_db_keys_and_enc_values_are_masked() -> None:
    doc = _doc(
        _node(
            "n",
            "vector-db",
            100,
            vectorDbApiKey="vdb-secret-1",
            vectorDbEmbeddingApiKey="enc:v1:vdb-secret-2",
            vectorDbNamespace="enc:v1:vdb-secret-3",
            vectorDbCollection="docs",
        )
    )
    shown = _settings(doc, "n")
    assert shown["vectorDbCollection"] == "docs"
    assert shown["vectorDbNamespace"] == REDACTED_MARKER
    _assert_absent(doc, "vdb-secret-1", "vdb-secret-2", "vdb-secret-3")


def test_confluence_token_is_masked() -> None:
    doc = _doc(_node("n", "confluence", 100, apiToken="conf-secret-1", title="Page"))
    shown = _settings(doc, "n")
    assert shown["apiToken"] == REDACTED_MARKER
    assert shown["title"] == "Page"
    _assert_absent(doc, "conf-secret-1")


def test_mcp_style_nested_headers_and_list_secret_are_masked() -> None:
    doc = _doc(
        _node(
            "n",
            "mcp",
            100,
            headers={"Authorization": "nested-secret-1", "Accept": "json"},
            servers=[{"oauthClientSecret": "list-secret-9", "clientId": "app"}],
            toolName="search",
        )
    )
    shown = _settings(doc, "n")
    assert shown["toolName"] == "search"
    assert "app" in shown["servers"]
    _assert_absent(doc, "nested-secret-1", "list-secret-9")


def test_enc_prefixed_string_is_masked_anywhere() -> None:
    doc = _doc(_node("n", "set-state", 100, stateKey="k", stateValue={"deep": ["enc:v1:abc"]}))
    _assert_absent(doc, "enc:v1:abc")


def test_waits_is_true_for_a_merge_of_jira_and_vector_db_paths() -> None:
    read = _raw_read(
        [
            _node("start", "start", 0),
            _node("a", "jira", 100, apiToken="enc:v1:aaa", domain="x.atlassian.net"),
            _node("b", "vector-db", 100, vectorDbApiKey="enc:v1:bbb"),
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
    nodes = {n.id: n for n in build_workflow_doc(read).nodes}
    assert nodes["c"].waits is True


def test_unparseable_workflow_logs_and_reports_no_waits(
    caplog: pytest.LogCaptureFixture,
) -> None:
    read = _raw_read(
        [_node("start", "start", 0), _node("x", "no-such-type", 100)], [_edge("start", "x")]
    )
    with caplog.at_level(logging.DEBUG, logger="src.documents.workflow_doc"):
        doc = build_workflow_doc(read)
    assert all(n.waits is False for n in doc.nodes)
    assert any("barrier" in r.getMessage().lower() for r in caplog.records)


def test_secret_named_input_default_is_masked() -> None:
    read = _raw_read(
        [
            _node(
                "start",
                "start",
                0,
                inputVariables=[
                    {"name": "apiKey", "type": "text", "defaultValue": "input-secret-1"},
                    {"name": "mode", "type": "text", "defaultValue": "fast"},
                    {
                        "name": "url",
                        "type": "text",
                        "defaultValue": "https://h/x?token=input-secret-2",
                    },
                ],
            )
        ],
        [],
    )
    doc = build_workflow_doc(read)
    defaults = {i.name: i.default_value for i in doc.inputs}
    assert defaults["apiKey"] == REDACTED_MARKER
    assert defaults["mode"] == "fast"
    _assert_absent(doc, "input-secret-1", "input-secret-2")
