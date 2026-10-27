"""Request/response schemas for the Instance CRUD and action endpoints."""

from __future__ import annotations

from datetime import datetime

from pydantic import BaseModel, ConfigDict, field_serializer, field_validator

from app.core.redaction import redact


class InstanceCreate(BaseModel):
    """Payload for ``POST /api/v1/instances``."""

    entity_id: str
    workspace_id: str
    workspace_path: str | None = None
    runtime_config: dict | None = None

    @field_validator("runtime_config")
    @classmethod
    def validate_knowledge_selection(cls, value):
        if value is not None and value.get("has_knowledge") is not None:
            selection = value["has_knowledge"]
            if not isinstance(selection, list) or any(not isinstance(key, str) for key in selection):
                raise ValueError("has_knowledge must be null or an array of strings")
        return value



class InstanceUpdate(BaseModel):
    """Payload for ``PATCH /api/v1/instances/{instance_id}``.

    Status is intentionally excluded — lifecycle transitions must go
    through dedicated action endpoints (deploy / start / restart / stop / fail).
    """

    runtime_config: dict | None = None

    @field_validator("runtime_config")
    @classmethod
    def validate_knowledge_selection(cls, value):
        if value is not None and value.get("has_knowledge") is not None:
            selection = value["has_knowledge"]
            if not isinstance(selection, list) or any(not isinstance(key, str) for key in selection):
                raise ValueError("has_knowledge must be null or an array of strings")
        return value

    workspace_path: str | None = None


class InstanceOut(BaseModel):
    """Response body for a single Instance without its proxy token."""

    model_config = ConfigDict(from_attributes=True)

    id: str
    entity_id: str
    workspace_id: str
    workspace_path: str | None = None
    status: str
    active_hash: str | None = None
    runtime_config: dict | None = None
    created_at: datetime
    updated_at: datetime
    # Product-facing avatar status (busy/idle/stopped/…); not K8s / harness enums.
    display_status: str | None = None
    in_conversation: bool = False

    @field_serializer("runtime_config")
    def redact_runtime_config(self, value):
        return redact(value)


class InstanceOutWithToken(InstanceOut):
    """Creation response with deploy hints; credentials are delivered only by Secret."""

    # Set when introduce/deploy kicks off a K8s pipeline (portal progress UI).
    deploy_record_id: str | None = None
    # v4.9.3 non-blocking spawn hint: {"missing": [slug, ...]} when the
    # entity's has-knowledge does not cover its required-knowledge.
    knowledge_consistency_warning: dict | None = None
