"""Runtime-neutral execution records. Native sessions remain adapter-private."""

from datetime import datetime

from sqlalchemy import BigInteger, Boolean, DateTime, Float, ForeignKey, Index, Integer, String, Text, text
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column

from app.core.db import Base
from app.models.base import BaseModel

ACTIVE_EXECUTION_STATUSES = ("queued", "running", "paused", "recovering", "finalizing")
TERMINAL_EXECUTION_STATUSES = ("completed", "blocked", "interrupted", "failed")


class InstanceExecution(BaseModel, Base):
    __tablename__ = "instance_executions"
    __table_args__ = (
        Index("uq_instance_executions_active", "instance_id", unique=True,
              postgresql_where=text("deleted_at IS NULL AND status IN "
                                    "('queued','running','paused','recovering','finalizing')")),
        Index("ix_instance_executions_workspace_created", "workspace_id", "created_at"),
    )

    instance_id: Mapped[str] = mapped_column(String(36), ForeignKey("instances.id"))
    workspace_id: Mapped[str] = mapped_column(String(36), ForeignKey("workspaces.id"))
    root_turn_id: Mapped[str | None] = mapped_column(String(36), nullable=True)
    resumes_execution_id: Mapped[str | None] = mapped_column(String(36), nullable=True)
    status: Mapped[str] = mapped_column(String(20), default="queued", server_default="queued")
    reply_text: Mapped[str] = mapped_column(Text, default="", server_default="")
    result: Mapped[dict | None] = mapped_column(JSONB, nullable=True)
    error_code: Mapped[str | None] = mapped_column(String(100), nullable=True)
    event_sequence: Mapped[int] = mapped_column(BigInteger, default=0, server_default="0")
    applied_input_sequence: Mapped[int] = mapped_column(BigInteger, default=0, server_default="0")
    owner_epoch: Mapped[int] = mapped_column(Integer, default=0, server_default="0")
    continuation_count: Mapped[int] = mapped_column(Integer, default=0, server_default="0")
    token_total: Mapped[int | None] = mapped_column(BigInteger, nullable=True)
    usage_kind: Mapped[str] = mapped_column(String(16), default="unknown", server_default="unknown")
    started_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    last_progress_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    ended_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    paused_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    paused_seconds: Mapped[float] = mapped_column(Float, default=0, server_default="0")
    report_attempts: Mapped[int] = mapped_column(Integer, default=0, server_default="0")


class ExecutionEvent(BaseModel, Base):
    __tablename__ = "execution_events"
    __table_args__ = (
        Index("uq_execution_events_sequence", "execution_id", "sequence", unique=True,
              postgresql_where=text("deleted_at IS NULL")),
        Index("uq_execution_events_source", "instance_id", "source_event_id", unique=True,
              postgresql_where=text("deleted_at IS NULL")),
    )

    instance_id: Mapped[str] = mapped_column(String(36), ForeignKey("instances.id"))
    execution_id: Mapped[str] = mapped_column(String(36), ForeignKey("instance_executions.id"))
    sequence: Mapped[int] = mapped_column(BigInteger)
    source_event_id: Mapped[str] = mapped_column(String(36))
    kind: Mapped[str] = mapped_column(String(64))
    payload: Mapped[dict] = mapped_column(JSONB, default=dict, server_default=text("'{}'::jsonb"))


class RuntimeControlRequest(BaseModel, Base):
    __tablename__ = "runtime_control_requests"
    __table_args__ = (
        Index("uq_runtime_controls_key", "instance_id", "idempotency_key", unique=True,
              postgresql_where=text("deleted_at IS NULL AND idempotency_key IS NOT NULL")),
        Index("ix_runtime_controls_pending", "instance_id", "status", "created_at"),
    )

    instance_id: Mapped[str] = mapped_column(String(36), ForeignKey("instances.id"))
    execution_id: Mapped[str | None] = mapped_column(String(36), ForeignKey("instance_executions.id"), nullable=True)
    action: Mapped[str] = mapped_column(String(32))
    status: Mapped[str] = mapped_column(String(16), default="requested", server_default="requested")
    requested_by: Mapped[str | None] = mapped_column(String(36), ForeignKey("users.id"), nullable=True)
    idempotency_key: Mapped[str | None] = mapped_column(String(128), nullable=True)
    request_hash: Mapped[str] = mapped_column(String(64))
    owner_epoch: Mapped[int | None] = mapped_column(Integer, nullable=True)
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    delivered_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    accepted_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    applied_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    confirmed: Mapped[bool] = mapped_column(Boolean, default=False, server_default=text("false"))
    error_code: Mapped[str | None] = mapped_column(String(100), nullable=True)
    result: Mapped[dict] = mapped_column(JSONB, default=dict, server_default=text("'{}'::jsonb"))


class RuntimeCheckpoint(BaseModel, Base):
    __tablename__ = "runtime_checkpoints"
    __table_args__ = (
        Index("uq_runtime_checkpoints_source", "instance_id", "source_event_id", unique=True,
              postgresql_where=text("deleted_at IS NULL")),
        Index("ix_runtime_checkpoints_execution", "execution_id", "created_at"),
    )

    instance_id: Mapped[str] = mapped_column(String(36), ForeignKey("instances.id"))
    execution_id: Mapped[str] = mapped_column(String(36), ForeignKey("instance_executions.id"))
    source_event_id: Mapped[str] = mapped_column(String(36))
    owner_epoch: Mapped[int] = mapped_column(Integer)
    input_sequence: Mapped[int] = mapped_column(BigInteger)
    is_safe: Mapped[bool] = mapped_column(Boolean)
    phase: Mapped[str] = mapped_column(String(32))
    boulder: Mapped[dict] = mapped_column(JSONB)
    restore_ref: Mapped[dict] = mapped_column(JSONB)
    checksum: Mapped[str] = mapped_column(String(64))
