"""Insights response models (camelCase on the wire, like the rest of the API)."""

from datetime import date, datetime
from typing import Literal

from pydantic import BaseModel, ConfigDict
from pydantic.alias_generators import to_camel


class _Camel(BaseModel):
    model_config = ConfigDict(populate_by_name=True, alias_generator=to_camel)


class WorkflowRef(_Camel):
    id: str
    name: str


class Headline(_Camel):
    runs: int
    completed: int
    failed: int
    success_rate: float | None
    median_run_seconds: float | None
    input_tokens: int
    output_tokens: int


class DayVolume(_Camel):
    day: date
    completed: int
    failed: int
    waiting: int
    in_progress: int
    canceled: int


class FailureCodeRow(_Camel):
    failure_code: str | None
    count: int
    guidance: str
    workflows: list[WorkflowRef]


class RecentFailure(_Camel):
    execution_id: str | None
    workflow: WorkflowRef
    failed_at: datetime
    failure_code: str | None
    viewable: bool
    error: str | None


class Failures(_Camel):
    by_code: list[FailureCodeRow]
    recent: list[RecentFailure]


class WorkflowSpeed(_Camel):
    workflow: WorkflowRef
    runs: int
    median_seconds: float
    max_seconds: float


class StepSpeed(_Camel):
    workflow: WorkflowRef
    node_id: str
    node_label: str
    runs: int
    median_ms: float
    max_ms: float


class ApprovalWait(_Camel):
    decisions: int
    median_seconds: float | None
    max_seconds: float | None


class Speed(_Camel):
    workflows: list[WorkflowSpeed]
    slowest_steps: list[StepSpeed]
    approval_wait: ApprovalWait


class DayTokens(_Camel):
    day: date
    model: str
    input_tokens: int
    output_tokens: int


class WorkflowTokens(_Camel):
    workflow: WorkflowRef
    model: str
    calls: int
    input_tokens: int
    output_tokens: int


class Tokens(_Camel):
    by_day: list[DayTokens]
    by_workflow: list[WorkflowTokens]


class InsightsResponse(_Camel):
    range: Literal["24h", "7d", "30d", "90d"]
    generated_at: datetime
    scope: Literal["all", "mine"]
    headline: Headline
    volume: list[DayVolume]
    failures: Failures
    speed: Speed
    tokens: Tokens
