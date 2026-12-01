"""Pre-deploy report for ADR-0040: which stored workflows change under the new barrier rule.

Before ADR-0040 only Join steps waited for their parallel paths. Now every step
reached by two or more parallel paths waits for all of them and runs once. This
script reads every stored workflow and prints, per workflow that the change
touches:

- the steps that become waiting steps (and Joins that already waited);
- the new lane-escape warnings (a parallel path can finish without reaching a
  waiting step, which then does not run -- a warning now, a refusal before for
  Joins);
- any shape still refused (a step whose parallel and alternative inputs cannot
  be waited for);
- any workflow that was runnable before and is refused now;
- how many of its runs are paused at an approval (``waiting_approval``) or in
  flight (``queued``/``running``): the resume check for runs paused before the
  deploy (ADR-0040) only concerns those.

Workflows that do not parse are listed separately, not counted as affected.

Read only: the session runs in a ``SET TRANSACTION READ ONLY`` transaction that
is rolled back, and nothing is written.

Run (``DATABASE_URL`` names the database to inspect):
    python -m scripts.report_step_barriers
"""

from __future__ import annotations

import asyncio
import sys
from dataclasses import dataclass, field
from typing import Any

from sqlalchemy import text

from scripts import _pre_adr0040_rules as before
from src.engine.graph_builder import (
    _VISUAL_ONLY_TYPES,  # pyright: ignore[reportPrivateUsage]
    WorkflowValidationError,
    analyze_barriers,
    collect_missing_branches,
    collect_workflow_violations,
    validate_workflow_runnable,
)
from src.engine.workflow import Workflow, WorkflowEdge, WorkflowNode


@dataclass
class WorkflowReport:
    """What ADR-0040 changes for one stored workflow."""

    workflow_id: str
    name: str
    unparseable: str | None = None
    new_waiting_steps: list[str] = field(default_factory=lambda: [])
    joins_already_waiting: list[str] = field(default_factory=lambda: [])
    lane_escape_warnings: list[str] = field(default_factory=lambda: [])
    loop_warnings: list[str] = field(default_factory=lambda: [])
    still_refused: list[str] = field(default_factory=lambda: [])
    runnable_before: bool = False
    runnable_now: bool = False
    refusal_now: str | None = None
    paused_runs: int = 0  # waiting_approval: resumed on the new wiring after the deploy
    in_flight_runs: int = 0  # queued or running at the time of the report

    @property
    def newly_refused(self) -> bool:
        return self.runnable_before and not self.runnable_now

    @property
    def newly_runnable(self) -> bool:
        return self.runnable_now and not self.runnable_before

    @property
    def changed(self) -> bool:
        if self.unparseable:
            return False  # listed separately
        return bool(
            self.new_waiting_steps
            or self.lane_escape_warnings
            or self.loop_warnings
            or self.still_refused
            or self.newly_refused
            or self.newly_runnable
        )


def _label(node: WorkflowNode) -> str:
    label = getattr(node.data, "label", None) or node.id
    return f'"{label}"' if label == node.id else f'"{label}" ({node.id})'


def _runnable_before(workflow: Workflow) -> bool:
    """Whether the pre-ADR-0040 rules let the workflow run (structural, branches, Joins)."""
    nodes: dict[str, WorkflowNode] = {}
    for node in workflow.nodes:
        nodes.setdefault(node.id, node)
    clean: list[WorkflowEdge] = [
        e for e in workflow.edges if e.source in nodes and e.target in nodes
    ]
    structural = [
        v
        for v in collect_workflow_violations(workflow)
        if not (v.startswith("End node") and "incoming edge" in v)
    ]
    end_ids = [n.id for n in workflow.nodes if n.type == "end"]
    if structural or before.end_rule_violations(nodes, clean, end_ids):
        return False
    if collect_missing_branches(workflow):
        return False
    return not before.analyze_joins(nodes, clean).problems


def report_workflow(
    workflow_id: str,
    name: str,
    nodes: list[Any],
    edges: list[Any],
    *,
    paused_runs: int = 0,
    in_flight_runs: int = 0,
) -> WorkflowReport:
    """The ADR-0040 report for one stored workflow (pure: no database)."""
    report = WorkflowReport(
        workflow_id, name, paused_runs=paused_runs, in_flight_runs=in_flight_runs
    )
    try:
        workflow = Workflow.model_validate({"name": name, "nodes": nodes, "edges": edges})
    except ValueError as exc:
        report.unparseable = f"{type(exc).__name__}: does not parse as a workflow"
        return report
    by_id: dict[str, WorkflowNode] = {}
    for node in workflow.nodes:
        by_id.setdefault(node.id, node)
    executable = {k: v for k, v in by_id.items() if v.type not in _VISUAL_ONLY_TYPES}
    clean = [e for e in workflow.edges if e.source in by_id and e.target in by_id]

    analysis = analyze_barriers(by_id, clean)
    old_joins = before.analyze_joins(by_id, clean).plans
    for node_id in analysis.waiting_steps:
        if node_id not in executable:
            continue
        old = old_joins.get(node_id)
        if old is not None and old.kind == "barrier" and not old.violations:
            report.joins_already_waiting.append(_label(by_id[node_id]))
        else:
            report.new_waiting_steps.append(_label(by_id[node_id]))
    for problem in analysis.problems:
        if problem.blocking:
            report.still_refused.append(problem.message)
        elif problem.code == "loop_repeats":
            report.loop_warnings.append(problem.message)
        else:
            report.lane_escape_warnings.append(problem.message)

    report.runnable_before = _runnable_before(workflow)
    try:
        validate_workflow_runnable(workflow)
        report.runnable_now = True
    except WorkflowValidationError as exc:
        report.refusal_now = str(exc)
    return report


def format_report(reports: list[WorkflowReport]) -> str:
    """Human-readable text: one block per workflow the change touches, unparseable workflows
    separately, then totals."""
    lines: list[str] = []
    touched = [r for r in reports if r.changed]
    broken = [r for r in reports if r.unparseable]
    for r in touched:
        lines.append(f"== {r.name} ({r.workflow_id})")
        for step in r.new_waiting_steps:
            lines.append(f"   now waits for its parallel paths: {step}")
        for step in r.joins_already_waiting:
            lines.append(f"   Join already waited (unchanged): {step}")
        for message in r.lane_escape_warnings:
            lines.append(f"   warning: {message}")
        for message in r.loop_warnings:
            lines.append(f"   loop warning: {message}")
        for message in r.still_refused:
            lines.append(f"   still refused: {message}")
        if r.newly_refused:
            lines.append(f"   RUNNABLE BEFORE, REFUSED NOW: {r.refusal_now}")
        if r.newly_runnable:
            lines.append("   refused before, runnable now")
        if r.paused_runs or r.in_flight_runs:
            lines.append(
                f"   runs: {r.paused_runs} paused at an approval, {r.in_flight_runs} in flight"
            )
    if broken:
        lines.append("")
        lines.append("Workflows that do not parse (not analysed):")
        lines.extend(f"   {r.name} ({r.workflow_id}): {r.unparseable}" for r in broken)
    lines.append("")
    lines.append(
        f"{len(reports)} workflows read; {len(touched)} affected; "
        f"{len(broken)} do not parse; "
        f"{sum(len(r.new_waiting_steps) for r in reports)} steps now wait; "
        f"{sum(len(r.lane_escape_warnings) for r in reports)} lane-escape warnings; "
        f"{sum(len(r.loop_warnings) for r in reports)} loop warnings; "
        f"{sum(1 for r in reports if r.still_refused)} with a refused step; "
        f"{sum(1 for r in reports if r.newly_refused)} runnable before and refused now; "
        f"{sum(1 for r in reports if r.newly_runnable)} refused before and runnable now; "
        f"{sum(r.paused_runs for r in touched)} paused and "
        f"{sum(r.in_flight_runs for r in touched)} in-flight runs on affected workflows."
    )
    return "\n".join(lines)


async def _load_reports() -> list[WorkflowReport]:
    from src.config import get_settings
    from src.db.runtime import one_shot_session

    async with one_shot_session(get_settings()) as session:
        await session.execute(text("SET TRANSACTION READ ONLY"))
        rows = (
            await session.execute(text("SELECT id, name, nodes, edges FROM workflows ORDER BY id"))
        ).all()
        runs = (
            await session.execute(
                text(
                    "SELECT workflow_id, status, count(*) AS n FROM workflow_executions "
                    "WHERE status IN ('waiting_approval', 'queued', 'running') "
                    "GROUP BY workflow_id, status"
                )
            )
        ).all()
        await session.rollback()
    paused: dict[str, int] = {}
    in_flight: dict[str, int] = {}
    for run in runs:
        bucket = paused if run.status == "waiting_approval" else in_flight
        bucket[str(run.workflow_id)] = bucket.get(str(run.workflow_id), 0) + int(run.n)
    return [
        report_workflow(
            str(r.id),
            str(r.name),
            r.nodes or [],
            r.edges or [],
            paused_runs=paused.get(str(r.id), 0),
            in_flight_runs=in_flight.get(str(r.id), 0),
        )
        for r in rows
    ]


async def main() -> None:
    print(format_report(await _load_reports()))


if __name__ == "__main__":
    if sys.platform == "win32":
        # psycopg async cannot use Windows' default Proactor loop.
        with asyncio.Runner(loop_factory=asyncio.SelectorEventLoop) as runner:
            runner.run(main())
    else:
        asyncio.run(main())
