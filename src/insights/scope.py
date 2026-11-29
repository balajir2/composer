"""Who an Insights query covers, and the supported time ranges."""

from dataclasses import dataclass
from datetime import timedelta
from typing import Literal

RangeKey = Literal["24h", "7d", "30d", "90d"]

RANGES: dict[str, timedelta] = {
    "24h": timedelta(hours=24),
    "7d": timedelta(days=7),
    "30d": timedelta(days=30),
    "90d": timedelta(days=90),
}


@dataclass(frozen=True)
class InsightsScope:
    """owner_id None = every workflow (admin); otherwise only workflows that user owns.

    viewer_* decide whether a run's id and error text may be shown (runner or admin).
    """

    owner_id: str | None
    viewer_id: str
    viewer_is_admin: bool

    def __post_init__(self) -> None:
        if self.owner_id is None and not self.viewer_is_admin:
            raise ValueError("only an admin may use the everything scope")
