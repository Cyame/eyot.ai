"""Version 2 execution contract. No native engine types cross this boundary."""

from typing import Any, Literal
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field

CONTRACT_VERSION = 2
LEASE_SECONDS = 30
HEARTBEAT_SECONDS = 5
TERMINAL_STATUSES = {"completed", "blocked", "interrupted", "failed"}
ControlAction = Literal["pause", "resume", "interrupt", "status", "snapshot"]
RuntimeEventKind = Literal[
    "configuration.applied", "heartbeat", "execution.started", "execution.settled", "execution.failed",
    "input.accepted", "input.applied", "input.failed", "input.recorded",
    "control.accepted", "control.applied", "control.failed",
    "checkpoint", "usage", "report", "phase", "owner.stopped", "recovery.required",
]


class RuntimeEventIn(BaseModel):
    model_config = ConfigDict(extra="forbid")

    event_id: UUID
    owner_epoch: int = Field(ge=1)
    kind: RuntimeEventKind
    execution_id: UUID | None = None
    input_id: UUID | None = None
    control_request_id: UUID | None = None
    data: dict[str, Any] = Field(default_factory=dict)


class OwnerClaim(BaseModel):
    model_config = ConfigDict(extra="forbid")

    owner_id: UUID
    contract_version: Literal[2]
    support: list[str] = Field(default_factory=list, max_length=30)


class InputReceipt(BaseModel):
    model_config = ConfigDict(extra="forbid")

    input_id: UUID
    owner_epoch: int = Field(ge=1)
    status: Literal["accepted", "applied", "recorded", "failed"]
    error_code: str | None = Field(default=None, max_length=100)
