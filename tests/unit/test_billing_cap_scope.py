"""Which projects a budget report may detach (security/billing-cap/scope.py).

The function serves several budgets on one topic: an account-wide cap and one
cap per project. A per-project cap must never cut billing from any other
project; only an account-wide budget stops everything.
"""

from __future__ import annotations

import importlib.util
from pathlib import Path
from typing import TYPE_CHECKING, Any, cast

import pytest

if TYPE_CHECKING:
    from collections.abc import Callable, Mapping, Sequence

_SCOPE = Path(__file__).resolve().parents[2] / "security" / "billing-cap" / "scope.py"
_spec = importlib.util.spec_from_file_location("billing_cap_scope", _SCOPE)
assert _spec is not None and _spec.loader is not None
_module = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(_module)

budget_project_numbers = cast(
    "Callable[[Mapping[str, Any]], list[str] | None]", _module.budget_project_numbers
)
projects_to_detach = cast(
    "Callable[..., list[str]]",
    _module.projects_to_detach,
)

LINKED = ["composer-497608", "nora-516905", "cosmos-strategy", "prajna-learning"]
NUMBERS = {
    "922904167269": "nora-516905",
    "378946324391": "cosmos-strategy",
    "1048110582195": "composer-497608",
}


def _resolve(number: str) -> str:
    return NUMBERS[number]


def _detach(
    scope: Sequence[str] | None,
    *,
    linked: Sequence[str] = LINKED,
    protected: frozenset[str] = frozenset(),
    own: str = "composer-497608",
) -> list[str]:
    return projects_to_detach(scope, linked=linked, resolve=_resolve, protected=protected, own=own)


def test_account_wide_budget_has_no_project_scope() -> None:
    assert budget_project_numbers({"creditTypesTreatment": "INCLUDE_ALL_CREDITS"}) is None
    assert budget_project_numbers({"projects": []}) is None


def test_project_budget_scope_is_its_project_numbers() -> None:
    assert budget_project_numbers({"projects": ["projects/922904167269"]}) == ["922904167269"]


def test_account_wide_budget_detaches_every_linked_project_host_last() -> None:
    assert _detach(None) == ["nora-516905", "cosmos-strategy", "prajna-learning", "composer-497608"]


def test_project_cap_detaches_only_its_own_project() -> None:
    # The bug this guards against: Nora reaching its INR 500 cap took every
    # other project, Composer production included, down with it.
    assert _detach(["922904167269"]) == ["nora-516905"]


def test_project_cap_for_the_host_detaches_only_the_host() -> None:
    assert _detach(["1048110582195"]) == ["composer-497608"]


def test_project_cap_skips_a_project_that_is_already_detached() -> None:
    assert _detach(["378946324391"], linked=["composer-497608"]) == []


def test_protected_projects_are_never_detached() -> None:
    protected = frozenset({"composer-497608"})
    assert _detach(["1048110582195"], protected=protected) == []
    assert "composer-497608" not in _detach(None, protected=protected)


def test_unresolvable_project_number_fails_loudly() -> None:
    with pytest.raises(KeyError):
        _detach(["111"])
