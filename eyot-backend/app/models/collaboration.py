"""Durable business runs layered on the existing runtime execution contract."""

from datetime import datetime

from sqlalchemy import Boolean, DateTime, ForeignKey, Index, Integer, String, text
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column

from app.core.db import Base
from app.models.base import BaseModel

ACTIVE_RUN_STATUSES = ("due", "dispatched", "applied")


class CollaborationRun(BaseModel, Base):
    __tablename__ = "collaboration_runs"
    __table_args__ = (
        Index("uq_collaboration_run_request", "request_key", unique=True,
              postgresql_where=text("deleted_at IS NULL")),
        Index("uq_collaboration_schedule_active", "schedule_id", unique=True,
              postgresql_where=text("deleted_at IS NULL AND schedule_id IS NOT NULL "
                                    "AND status IN ('due','dispatched','applied')")),
        Index("ix_collaboration_run_workspace", "workspace_id", "created_at"),
    )

    workspace_id: Mapped[str] = mapped_column(String(36), ForeignKey("workspaces.id"))
    entity_id: Mapped[str | None] = mapped_column(String(36), ForeignKey("entities.id"), nullable=True)
    schedule_id: Mapped[str | None] = mapped_column(String(36), ForeignKey("brainstem_schedules.id"), nullable=True)
    meeting_participant_id: Mapped[str | None] = mapped_column(
        String(36), ForeignKey("meeting_participants.id"), nullable=True)
    source_membership_id: Mapped[str | None] = mapped_column(String(36), ForeignKey("memberships.id"), nullable=True)
    retry_of_id: Mapped[str | None] = mapped_column(String(36), ForeignKey("collaboration_runs.id"), nullable=True)
    request_key: Mapped[str] = mapped_column(String(160))
    status: Mapped[str] = mapped_column(String(20), default="due", server_default="due")
    independent: Mapped[bool] = mapped_column(Boolean, default=True, server_default=text("true"))
    payload: Mapped[dict] = mapped_column(JSONB, default=dict, server_default=text("'{}'::jsonb"))
    due_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    instance_id: Mapped[str | None] = mapped_column(String(36), ForeignKey("instances.id"), nullable=True)
    input_id: Mapped[str | None] = mapped_column(String(36), ForeignKey("instance_inject_queue.id"), nullable=True)
    execution_id: Mapped[str | None] = mapped_column(String(36), ForeignKey("instance_executions.id"), nullable=True)
    configuration_hash: Mapped[str | None] = mapped_column(String(64), nullable=True)
    error_code: Mapped[str | None] = mapped_column(String(100), nullable=True)
    result: Mapped[dict | None] = mapped_column(JSONB, nullable=True)
    applied_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    ended_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    skipped_count: Mapped[int] = mapped_column(Integer, default=0, server_default="0")
    skipped_count_capped: Mapped[bool] = mapped_column(Boolean, default=False, server_default=text("false"))
    review_status: Mapped[str] = mapped_column(String(20), default="unreviewed", server_default="unreviewed")
