"""Immutable gene releases and explicit configuration conversion marker."""

from sqlalchemy import ForeignKey, Index, String, text
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column

from app.core.db import Base
from app.models.base import BaseModel


class GeneVersion(BaseModel, Base):
    __tablename__ = "gene_versions"
    __table_args__ = (
        Index("uq_gene_versions_release", "ai_gene_id", "version", unique=True,
              postgresql_where=text("deleted_at IS NULL")),
    )

    ai_gene_id: Mapped[str] = mapped_column(String(36), ForeignKey("ai_genes.id"), nullable=False)
    version: Mapped[str] = mapped_column(String(40), nullable=False)
    content_hash: Mapped[str] = mapped_column(String(64), nullable=False)
    manifest: Mapped[dict] = mapped_column(JSONB, nullable=False)
    migrations: Mapped[list] = mapped_column(JSONB, nullable=False, default=list)


class ConfigurationConversion(BaseModel, Base):
    __tablename__ = "configuration_conversions"
    __table_args__ = (
        Index("uq_configuration_conversions_key", "key", unique=True,
              postgresql_where=text("deleted_at IS NULL")),
    )

    key: Mapped[str] = mapped_column(String(80), nullable=False)
    summary: Mapped[dict] = mapped_column(JSONB, nullable=False, default=dict)
