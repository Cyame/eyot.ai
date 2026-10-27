from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field


class UpgradePreview(BaseModel):
    model_config = ConfigDict(extra="forbid")
    entity_id: UUID
    instance_id: UUID | None = None
    versions: dict[UUID, UUID] = Field(default_factory=dict)


class UpgradeCreate(UpgradePreview):
    expected_hash: str = Field(min_length=64, max_length=64)
    request_key: str = Field(min_length=1, max_length=128)
