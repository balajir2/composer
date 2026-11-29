"""Pure insights helpers that need no database."""

from datetime import UTC, datetime

import pytest

from src.insights.queries import _days  # pyright: ignore[reportPrivateUsage]
from src.insights.scope import InsightsScope


def test_days_excludes_an_until_exactly_at_midnight() -> None:
    since = datetime(2001, 3, 10, 0, 0, tzinfo=UTC)
    until = datetime(2001, 3, 12, 0, 0, tzinfo=UTC)
    assert [d.isoformat() for d in _days(since, until)] == ["2001-03-10", "2001-03-11"]


def test_everything_scope_requires_admin() -> None:
    with pytest.raises(ValueError):
        InsightsScope(owner_id=None, viewer_id="u", viewer_is_admin=False)
