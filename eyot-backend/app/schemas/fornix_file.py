"""FornixFile schemas — 穹窿脑区 (virtual filesystem inside a CentralHub).

> **15d-rename (2026-07-29)**: Renamed from `fornix_file.py`. Class names
> `FornixFileCreate` / `FornixFileUpdate` / `FornixFileOut` are 15d+
> canonical. No back-compat aliases.
"""

from __future__ import annotations

from datetime import datetime

from pydantic import BaseModel, ConfigDict, field_validator

from app.core.fornix_paths import normalize_parent, validate_component


class FornixFileCreate(BaseModel):
    """Create a file or directory inside the 穹窿 (fornix) brain of a CentralHub."""

    workspace_id: str
    name: str
    parent_path: str | None = None
    storage_key: str = ""
    content_type: str | None = None
    file_size: int | None = None
    is_directory: bool = False
    content: str | None = None

    @field_validator("name")
    @classmethod
    def name_max_length(cls, v: str) -> str:
        return validate_component(v)

    @field_validator("parent_path")
    @classmethod
    def canonical_parent(cls, value):
        return normalize_parent(value)


class FornixFileUpdate(BaseModel):
    """Rename or move a FornixFile (parent_path is the new parent directory)."""

    name: str | None = None
    content: str | None = None
    parent_path: str | None = None

    @field_validator("name")
    @classmethod
    def valid_name(cls, value):
        return validate_component(value)

    @field_validator("parent_path")
    @classmethod
    def canonical_parent(cls, value):
        return normalize_parent(value)


class FornixFileOut(BaseModel):
    """Read-only representation of a FornixFile."""

    model_config = ConfigDict(from_attributes=True)

    id: str
    workspace_id: str
    name: str
    parent_path: str | None
    storage_key: str
    content_type: str | None
    file_size: int | None
    is_directory: bool
    content: str | None
    content_sha256: str | None = None
    uploader_user_id: str | None
    uploader_instance_id: str | None
    created_at: datetime
