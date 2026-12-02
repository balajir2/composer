"""The step reference is generated from the node catalog and the settings models."""

from src.builder.node_catalog import NODE_PURPOSES
from src.documents.steps import CATEGORIES, StepReference, get_step, list_steps


def test_every_catalog_type_is_in_exactly_one_category() -> None:
    listed = [t for types in CATEGORIES.values() for t in types]
    assert sorted(listed) == sorted(set(listed))
    assert set(listed) == set(NODE_PURPOSES)
    assert list(CATEGORIES) == ["Flow", "AI", "Data", "Integrations", "Files", "People"]


def test_list_steps_covers_every_type_once() -> None:
    steps = list_steps()
    assert sorted(s.type for s in steps) == sorted(NODE_PURPOSES)
    assert {s.category for s in steps} <= set(CATEGORIES)
    by_type = {s.type: s for s in steps}
    assert by_type["http"].category == "Integrations"
    assert by_type["http"].label == "HTTP request"
    assert by_type["if-else"].label == "If / Else"
    assert by_type["join-chunks"].label == "Join Chunks"
    assert by_type["http"].purpose == NODE_PURPOSES["http"]


def test_http_step_lists_its_url_field() -> None:
    step = get_step("http")
    assert step is not None
    fields = {f.name: f for f in step.fields}
    url = fields["httpUrl"]
    assert url.type == "text"
    assert url.required is False
    assert url.secret is False


def test_secret_fields_are_marked_and_show_no_default() -> None:
    step = get_step("jira")
    assert step is not None
    fields = {f.name: f for f in step.fields}
    assert fields["apiToken"].secret is True
    assert fields["apiToken"].default is None
    assert fields["jql"].secret is False
    assert step.credentials == ["jira"]


def test_defaults_are_shown_as_repr() -> None:
    step = get_step("while")
    assert step is not None
    fields = {f.name: f for f in step.fields}
    assert fields["maxIterations"].default == "100"
    assert fields["maxIterations"].type == "number"


def test_required_fields_have_no_default() -> None:
    step = get_step("decision")
    assert step is not None
    fields = {f.name: f for f in step.fields}
    assert fields["instruction"].required is True
    assert fields["instruction"].default is None


def test_builder_bookkeeping_fields_are_excluded() -> None:
    for summary in list_steps():
        step = get_step(summary.type)
        assert step is not None
        names = {f.name for f in step.fields}
        assert not names & {"label", "nodeName", "nodeType"}


def test_join_notes_explain_waiting() -> None:
    step = get_step("join")
    assert step is not None
    assert any("wait" in n and "parallel" in n for n in step.notes)


def test_every_step_has_the_generic_waiting_note() -> None:
    for summary in list_steps():
        if summary.type in ("note", "start"):
            continue
        step = get_step(summary.type)
        assert step is not None
        assert any("waits for all of them and runs once" in n for n in step.notes)


def test_while_notes_mention_the_iteration_limit() -> None:
    step = get_step("while")
    assert step is not None
    assert any("100" in n for n in step.notes)


def test_unknown_step_is_none() -> None:
    assert get_step("nope") is None


def test_note_and_start_do_not_get_the_waiting_note() -> None:
    for node_type in ("note", "start"):
        step = get_step(node_type)
        assert step is not None
        assert not any("waits for all of them" in n for n in step.notes)


def test_while_note_describes_the_two_repeating_shapes_only() -> None:
    step = get_step("while")
    assert step is not None
    text = " ".join(step.notes)
    assert "raises a loop_repeats warning" not in text
    assert "also fed from outside the loop" in text
    assert "single-input End" in text
    assert "only from inside the loop" in text


def test_defaults_are_json_style() -> None:
    agent = {f.name: f for f in (get_step("agent") or _missing()).fields}
    assert agent["includeChatHistory"].default == "false"
    http = {f.name: f for f in (get_step("http") or _missing()).fields}
    assert http["httpUrl"].default is None
    assert http["httpHeaders"].default is None
    gamma = {f.name: f for f in (get_step("gamma-ai") or _missing()).fields}
    assert gamma["format"].default == '"presentation"'


def _missing() -> "StepReference":
    raise AssertionError("step missing")
