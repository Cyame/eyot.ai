"""Durable runtime reclamation, separate from logical deletion and storage."""

from datetime import datetime

from sqlalchemy import Boolean, DateTime, ForeignKey, Index, Integer, String, text
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column

from app.core.db import Base
from app.models.base import BaseModel


class RuntimeCleanup(BaseModel, Base):
    __tablename__ = "runtime_cleanups"
    __table_args__ = (
        Index("uq_runtime_cleanup_operation", "operation_key", unique=True,
              postgresql_where=text("deleted_at IS NULL")),
        Index("uq_runtime_cleanup_active_instance", "instance_id", unique=True,
              postgresql_where=text("deleted_at IS NULL AND status IN ('pending','running','failed','blocked')")),
        Index("ix_runtime_cleanup_requested", "requested_by", "created_at"),
    )

    instance_id: Mapped[str] = mapped_column(String(36), ForeignKey("instances.id"))
    organization_id: Mapped[str] = mapped_column(String(36), ForeignKey("organizations.id"))
    namespace_id: Mapped[str] = mapped_column(String(36), ForeignKey("namespaces.id"))
    workspace_id: Mapped[str] = mapped_column(String(36), ForeignKey("workspaces.id"))
    requested_by: Mapped[str | None] = mapped_column(String(36), ForeignKey("users.id"), nullable=True)
    source_kind: Mapped[str] = mapped_column(String(32))
    source_id: Mapped[str] = mapped_column(String(36))
    operation_key: Mapped[str] = mapped_column(String(128))
    status: Mapped[str] = mapped_column(String(16), default="pending", server_default="pending")
    attempt: Mapped[int] = mapped_column(Integer, default=0, server_default="0")
    error_code: Mapped[str | None] = mapped_column(String(100), nullable=True)
    resources: Mapped[list | None] = mapped_column(JSONB, nullable=True)
    retained: Mapped[list] = mapped_column(JSONB, default=list, server_default=text("'[]'::jsonb"))
    stopped_confirmed: Mapped[bool] = mapped_column(Boolean, default=False, server_default="false")
    lease_owner: Mapped[str | None] = mapped_column(String(36), nullable=True)
    lease_until: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    completed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)


class RuntimeOrphan(BaseModel, Base):
    __tablename__ = "runtime_orphans"
    __table_args__ = (Index("uq_runtime_orphan_identity", "namespace_name", "namespace_uid", unique=True,
                           postgresql_where=text("deleted_at IS NULL")),)
    namespace_name: Mapped[str] = mapped_column(String(253))
    namespace_uid: Mapped[str] = mapped_column(String(64))
    instance_id: Mapped[str | None] = mapped_column(String(80), nullable=True)
    classification: Mapped[str] = mapped_column(String(32))
    observed_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    resolved: Mapped[bool] = mapped_column(Boolean, default=False, server_default="false")
