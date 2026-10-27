"""Business task definitions; no adapter-specific fields are accepted."""

from datetime import datetime
from typing import Literal
from uuid import UUID
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from croniter import croniter
from pydantic import BaseModel, ConfigDict, Field

from app.schemas.internal import ContentRef


def validate_cron(value: str) -> str:
    if len(value.split()) != 5 or not croniter.is_valid(value):
        raise ValueError("A valid five-field cron expression is required")
    # Reject syntactically valid expressions with no reachable date.
    croniter(value).get_next(datetime)
    return value


def validate_timezone(value: str) -> str:
    try:
        ZoneInfo(value)
    except (ZoneInfoNotFoundError, ValueError) as exc:
        raise ValueError("A valid IANA timezone is required") from exc
    return value


class ScheduleAction(BaseModel):
    model_config = ConfigDict(extra="forbid")

    text: str = Field(min_length=1, max_length=16000)
    delivery_mode: Literal["notify", "soft_inject", "wake"] = "wake"
    tldr: str | None = Field(default=None, max_length=200)
    content_refs: list[ContentRef] = Field(default_factory=list, max_length=20)
    # Accepted only for normalizing a legacy API definition to a stable Entity.
    instance_id: UUID | None = None
    entity_id: UUID | None = None


class ReviewRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    status: Literal["accepted", "rejected"]


class PeerMessage(BaseModel):
    model_config = ConfigDict(extra="forbid")

    target_entity: str = Field(min_length=1, max_length=255)
    text: str = Field(min_length=1, max_length=16000)
    delivery_mode: Literal["notify", "soft_inject", "wake"] = "notify"
    tldr: str | None = Field(default=None, max_length=200)
    content_refs: list[ContentRef] = Field(default_factory=list, max_length=20)


class RetryRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    idempotency_key: UUID


class CollaborationRunOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: str
    workspace_id: str
    entity_id: str | None
    schedule_id: str | None
    meeting_participant_id: str | None
    retry_of_id: str | None
    status: str
    independent: bool
    due_at: datetime
    expires_at: datetime
    instance_id: str | None
    input_id: str | None
    execution_id: str | None
    configuration_hash: str | None
    error_code: str | None
    result: dict | None
    applied_at: datetime | None
    ended_at: datetime | None
    skipped_count: int
    skipped_count_capped: bool
    review_status: str
    created_at: datetime
