"""Durable configuration upgrade and exclusive consumer reservations."""
from datetime import datetime

from sqlalchemy import DateTime, ForeignKey, Index, Integer, String, text
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column

from app.core.db import Base
from app.models.base import BaseModel


class ConfigUpgrade(BaseModel, Base):
    __tablename__ = "config_upgrades"
    __table_args__ = (Index("uq_upgrade_request", "entity_id", "request_key", unique=True,
                           postgresql_where=text("deleted_at IS NULL")),)
    entity_id: Mapped[str] = mapped_column(String(36), ForeignKey("entities.id"))
    requested_by: Mapped[str] = mapped_column(String(36), ForeignKey("users.id"))
    request_key: Mapped[str] = mapped_column(String(128))
    request_hash: Mapped[str] = mapped_column(String(64))
    status: Mapped[str] = mapped_column(String(32), default="pending")
    phase: Mapped[str] = mapped_column(String(32), default="draining")
    attempt: Mapped[int] = mapped_column(Integer, default=0)
    deadline: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    plan: Mapped[dict] = mapped_column(JSONB, default=dict)
    progress: Mapped[dict] = mapped_column(JSONB, default=dict)
    error_code: Mapped[str | None] = mapped_column(String(100), nullable=True)


class UpgradeConsumer(BaseModel, Base):
    __tablename__ = "upgrade_consumers"
    __table_args__ = (Index("uq_upgrade_consumer_active", "instance_id", unique=True,
                           postgresql_where=text("deleted_at IS NULL")),)
    upgrade_id: Mapped[str] = mapped_column(String(36), ForeignKey("config_upgrades.id"))
    instance_id: Mapped[str] = mapped_column(String(36), ForeignKey("instances.id"))
    cutoff_sequence: Mapped[int] = mapped_column(Integer, default=0)
    execution_id: Mapped[str | None] = mapped_column(String(36), nullable=True)
