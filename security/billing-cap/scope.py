"""Which projects one budget report may detach.

Several budgets publish to the same topic: an account-wide cap, which stops
every project, and one cap per project, which must stop only its own project.
This module has no Google dependencies so it can be tested on its own.
"""

from __future__ import annotations

from collections.abc import Callable, Mapping, Sequence
from typing import Any


def budget_project_numbers(budget_filter: Mapping[str, Any]) -> list[str] | None:
    """The project numbers a budget covers, or None for an account-wide budget.

    Budgets name projects as ``projects/<number>``.
    """
    projects: Sequence[str] = budget_filter.get("projects") or []
    if not projects:
        return None
    return [p.removeprefix("projects/") for p in projects]


def projects_to_detach(
    scope: Sequence[str] | None,
    *,
    linked: Sequence[str],
    resolve: Callable[[str], str],
    protected: frozenset[str],
    own: str,
) -> list[str]:
    """Project IDs to detach when the budget is reached.

    ``scope`` is the budget's project numbers (None: every linked project).
    ``resolve`` turns a project number into its ID and raises if it cannot.
    Only currently linked, unprotected projects are returned, with ``own``
    (the project hosting the cap) last so the others go first.
    """
    if scope is None:
        targets = list(linked)
    else:
        wanted = {resolve(number) for number in scope}
        targets = [project for project in linked if project in wanted]
    targets = [project for project in targets if project not in protected]
    targets.sort(key=lambda project: project == own)
    return targets
