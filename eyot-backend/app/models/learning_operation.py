"""Atomic learning request replay journal."""

from sqlalchemy import ForeignKey, Index, String, text
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column

from app.core.db import Base
from app.models.base import BaseModel


class LearningOperation(BaseModel, Base):
    __tablename__ = "learning_operations"
    __table_args__ = (
        Index(
            "uq_learning_request",
            "actor_id",
            "action",
            "request_key",
            unique=True,
            postgresql_where=text("deleted_at IS NULL"),
        ),
    )
    actor_id: Mapped[str] = mapped_column(String(36), ForeignKey("users.id"))
    action: Mapped[str] = mapped_column(String(32))
    request_key: Mapped[str] = mapped_column(String(128))
    request_hash: Mapped[str] = mapped_column(String(64))
    response: Mapped[dict] = mapped_column(JSONB, default=dict)
