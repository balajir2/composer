"""The ADR-0040 pre-deploy report, on in-memory workflows (no database)."""

from typing import Any

from scripts.report_step_barriers import format_report, report_workflow


def _n(node_id: str, kind: str, data: dict[str, Any] | None = None) -> dict[str, Any]:
    return {
        "id": node_id,
        "type": kind,
        "position": {"x": 0, "y": 0},
        "data": {"label": node_id, **(data or {})},
    }


def _ss(node_id: str) -> dict[str, Any]:
    return _n(node_id, "set-state", {"stateKey": node_id, "stateValue": "v"})


def _ie(node_id: str) -> dict[str, Any]:
    return _n(node_id, "if-else", {"condition": "True"})


def _ed(source: str, target: str, branch: str | None = None) -> dict[str, Any]:
    edge: dict[str, Any] = {"id": f"{source}-{target}-{branch}", "source": source, "target": target}
    if branch is not None:
        edge["branch"] = branch
    return edge


S, END, J = _n("s", "start"), _n("end", "end"), _n("j", "join")


def test_plain_step_reached_by_parallel_paths_becomes_a_waiting_step() -> None:
    report = report_workflow(
        "w1",
        "Plain",
        [S, _ss("p"), _ss("a"), _ss("b"), _ss("m"), END],
        [
            _ed("s", "p"),
            _ed("p", "a"),
            _ed("p", "b"),
            _ed("a", "m"),
            _ed("b", "m"),
            _ed("m", "end"),
        ],
    )
    assert report.new_waiting_steps == ['"m"']
    assert report.joins_already_waiting == []
    assert report.runnable_before and report.runnable_now
    assert report.changed and not report.newly_refused


def test_join_that_already_waited_is_not_reported_as_new() -> None:
    report = report_workflow(
        "w2",
        "Join",
        [S, _ss("p"), _ss("a"), _ss("b"), J, END],
        [
            _ed("s", "p"),
            _ed("p", "a"),
            _ed("p", "b"),
            _ed("a", "j"),
            _ed("b", "j"),
            _ed("j", "end"),
        ],
    )
    assert report.new_waiting_steps == []
    assert report.joins_already_waiting == ['"j"']
    assert not report.changed


def test_end_reached_by_parallel_paths_was_refused_and_now_runs() -> None:
    report = report_workflow(
        "w3",
        "End",
        [S, _ss("p"), _ss("a"), _ss("b"), END],
        [_ed("s", "p"), _ed("p", "a"), _ed("p", "b"), _ed("a", "end"), _ed("b", "end")],
    )
    assert report.new_waiting_steps == ['"end"']
    assert not report.runnable_before
    assert report.newly_runnable


def test_lane_escape_was_a_refusal_and_is_now_a_warning() -> None:
    report = report_workflow(
        "w4",
        "Escape",
        [S, _ss("p"), _ss("a"), _ie("c"), _ss("b"), J, END, _n("end2", "end")],
        [
            _ed("s", "p"),
            _ed("p", "a"),
            _ed("a", "c"),
            _ed("c", "j", "true"),
            _ed("c", "end2", "false"),
            _ed("p", "b"),
            _ed("b", "j"),
            _ed("j", "end"),
        ],
    )
    (warning,) = report.lane_escape_warnings
    assert 'can finish at "end2" without reaching it' in warning
    assert not report.runnable_before
    assert report.runnable_now


def test_tangled_step_was_runnable_and_is_refused_now() -> None:
    """A plain step the old rules never planned: it ran (twice); now it is refused."""
    report = report_workflow(
        "w5",
        "Tangled",
        [
            S,
            _ss("F"),
            _ie("c"),
            _ie("d"),
            _ss("A1"),
            _ss("A2"),
            _ss("A3"),
            _ss("B4"),
            _ss("N"),
            END,
        ],
        [
            _ed("s", "F"),
            _ed("F", "c"),
            _ed("F", "d"),
            _ed("c", "A1", "true"),
            _ed("c", "A3", "false"),
            _ed("d", "A2", "true"),
            _ed("d", "B4", "false"),
            _ed("A1", "N"),
            _ed("A2", "N"),
            _ed("A3", "N"),
            _ed("A3", "B4"),
            _ed("B4", "N"),
            _ed("N", "end"),
        ],
    )
    assert report.runnable_before
    assert not report.runnable_now
    assert report.newly_refused
    (refused,) = report.still_refused
    assert refused.startswith('Step "N" mixes parallel paths')
    assert "RUNNABLE BEFORE, REFUSED NOW" in format_report([report])


def test_unchanged_workflow_is_left_out_of_the_text_but_counted() -> None:
    plain = report_workflow("w6", "Line", [S, _ss("a"), END], [_ed("s", "a"), _ed("a", "end")])
    assert not plain.changed
    text = format_report([plain])
    assert "== Line" not in text
    assert text.splitlines()[-1].startswith("1 workflows read; 0 affected;")


def test_unparseable_workflow_is_reported() -> None:
    report = report_workflow("w7", "Broken", [{"id": "x", "type": "no-such-type"}], [])
    assert report.unparseable
    assert "does not parse" in format_report([report])


def test_unparseable_workflow_is_listed_separately_not_as_affected() -> None:
    report = report_workflow("w8", "Broken", [{"id": "x", "type": "no-such-type"}], [])
    assert not report.changed
    text = format_report([report])
    assert "== Broken" not in text
    assert "Workflows that do not parse (not analysed):" in text
    assert "0 affected; 1 do not parse;" in text.splitlines()[-1]


def test_paused_and_in_flight_runs_are_shown_for_an_affected_workflow() -> None:
    report = report_workflow(
        "w9",
        "Plain",
        [S, _ss("p"), _ss("a"), _ss("b"), _ss("m"), END],
        [
            _ed("s", "p"),
            _ed("p", "a"),
            _ed("p", "b"),
            _ed("a", "m"),
            _ed("b", "m"),
            _ed("m", "end"),
        ],
        paused_runs=2,
        in_flight_runs=1,
    )
    text = format_report([report])
    assert "   runs: 2 paused at an approval, 1 in flight" in text
    assert "2 paused and 1 in-flight runs on affected workflows." in text


def test_loop_warning_is_reported_apart_from_lane_escapes() -> None:
    w = _n("w", "while", {"condition": "False", "maxIterations": 3})
    report = report_workflow(
        "w10",
        "Loop",
        [S, w, _ss("u"), END, _n("end2", "end")],
        [
            _ed("s", "w"),
            _ed("w", "u", "body"),
            _ed("u", "w"),
            _ed("u", "end2"),
            _ed("w", "end", "exit"),
        ],
    )
    assert report.lane_escape_warnings == []
    (warning,) = report.loop_warnings
    assert warning.startswith('End "end2" finishes once per loop iteration')
    assert "loop warning:" in format_report([report])
