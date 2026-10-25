"""Organization + world Provider schemas (PRD-v2 / PRD-v3)."""

from __future__ import annotations

from datetime import datetime
from enum import Enum
from typing import Any, Literal
from urllib.parse import urlsplit

from pydantic import BaseModel, ConfigDict, Field, computed_field, field_serializer, field_validator, model_validator

from app.core.slug import KebabSlug
from app.services.llm.egress import LEGACY_PROXY_FIELDS, PROXY_FIELDS, public_url, validate_no_proxy, validate_proxy_url


class ProxyInput(BaseModel):
    http_proxy: str | None = None
    https_proxy: str | None = None
    all_proxy: str | None = None
    no_proxy: str | None = None

    @model_validator(mode="before")
    @classmethod
    def reject_conflicting_proxy_inputs(cls, values):
        if (
            isinstance(values, dict)
            and set(PROXY_FIELDS).intersection(values)
            and set(LEGACY_PROXY_FIELDS).intersection(values)
        ):
            from app.core.errors import ValidationError

            raise ValidationError(
                "proxy.input_conflict", "errors.proxy.input_conflict", "Use standard or legacy proxy fields"
            )
        return values

    @field_validator("http_proxy", "https_proxy", "all_proxy")
    @classmethod
    def valid_proxy(cls, value):
        return validate_proxy_url(value)

    @field_validator("no_proxy")
    @classmethod
    def valid_no_proxy(cls, value):
        return validate_no_proxy(value)


class OrganizationOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: str
    slug: str
    name: str
    description: str | None = None
    system_hub_provider_id: str | None = None
    system_hub_model: str | None = None
    cerebellum_default_provider_id: str | None = None
    cerebellum_default_model: str | None = None
    use_proxy: bool = False
    proxy_host: str | None = None
    proxy_port: int | None = None
    proxy_username: str | None = None
    proxy_password: str | None = None
    http_proxy: str | None = None
    https_proxy: str | None = None
    all_proxy: str | None = None
    no_proxy: str | None = None

    @field_serializer("proxy_password", "proxy_username")
    def hide_legacy_credentials(self, value):
        return None

    @field_serializer("proxy_host")
    def hide_legacy_url_credentials(self, value):
        if value and "@" in value:
            return public_url(value if "://" in value else "http://" + value)
        return value

    @field_serializer("http_proxy", "https_proxy", "all_proxy")
    def hide_proxy_credentials(self, value):
        return public_url(value)

    @computed_field
    @property
    def has_proxy_password(self) -> bool:
        return bool(self.proxy_password)

    @computed_field
    @property
    def has_http_proxy_credentials(self) -> bool:
        return bool(self.http_proxy and urlsplit(self.http_proxy).username is not None)

    @computed_field
    @property
    def has_https_proxy_credentials(self) -> bool:
        return bool(self.https_proxy and urlsplit(self.https_proxy).username is not None)

    @computed_field
    @property
    def has_all_proxy_credentials(self) -> bool:
        return bool(self.all_proxy and urlsplit(self.all_proxy).username is not None)

    created_at: datetime
    updated_at: datetime | None = None


class OrganizationUpdate(ProxyInput):
    slug: KebabSlug | None = None
    name: str | None = None
    description: str | None = None
    system_hub_provider_id: str | None = None
    system_hub_model: str | None = None
    cerebellum_default_provider_id: str | None = None
    cerebellum_default_model: str | None = None
    use_proxy: bool | None = None
    proxy_host: str | None = None
    proxy_port: int | None = None
    proxy_username: str | None = None
    proxy_password: str | None = None


class OrganizationCreate(ProxyInput):
    slug: KebabSlug = Field(min_length=1, max_length=255)
    name: str = Field(min_length=1, max_length=255)
    description: str | None = None
    use_proxy: bool = False
    proxy_host: str | None = None
    proxy_port: int | None = None
    proxy_username: str | None = None
    proxy_password: str | None = None


class ProviderOrigin(str, Enum):
    catalog = "catalog"
    custom = "custom"


class RequestFormat(str, Enum):
    completion = "completion"
    response = "response"
    anthropic = "anthropic"
    gemini = "gemini"


class ModelsEndpointMode(str, Enum):
    inherit = "inherit"
    separate = "separate"


class ProviderUrls(BaseModel):
    @field_validator("base_url", "models_base_url", check_fields=False)
    @classmethod
    def valid_provider_url(cls, value):
        if value is None:
            return value
        try:
            parsed = urlsplit(value)
            if (
                parsed.scheme not in {"http", "https"}
                or not parsed.hostname
                or parsed.username is not None
                or parsed.password is not None
                or parsed.query
                or parsed.fragment
            ):
                raise ValueError
        except ValueError:
            from app.core.errors import ValidationError

            raise ValidationError(
                "llm.base_url_invalid", "errors.llm.base_url_invalid", "Invalid provider base URL"
            ) from None
        return value


class OrganizationProviderCreate(ProviderUrls):
    origin: ProviderOrigin
    catalog_provider_id: str | None = None
    name: str | None = None
    slug: str | None = None
    request_format: RequestFormat | None = None
    base_url: str | None = None
    api_key_ref: str
    default_model: str | None = None
    models_allowlist: list[str] | None = None
    verify_ssl: bool = True
    models_endpoint_mode: ModelsEndpointMode = ModelsEndpointMode.inherit
    models_base_url: str | None = None
    enabled: bool = True

    @model_validator(mode="after")
    def _validate_origin(self) -> OrganizationProviderCreate:
        if self.origin == ProviderOrigin.catalog:
            if not self.catalog_provider_id:
                raise ValueError("catalog_provider_id is required when origin=catalog")
        else:
            if not self.name:
                raise ValueError("name is required when origin=custom")
            if not self.request_format:
                raise ValueError("request_format is required when origin=custom")
            if not self.default_model:
                raise ValueError("default_model is required when origin=custom")
            if not self.base_url:
                raise ValueError("base_url is required when origin=custom")
        if self.models_endpoint_mode == ModelsEndpointMode.separate and not self.models_base_url:
            raise ValueError("models_base_url is required when models_endpoint_mode=separate")
        return self


class PreviewModelsRequest(ProviderUrls):
    """Fetch /models before saving a provider row."""

    api_key_ref: str
    base_url: str | None = None
    request_format: RequestFormat = RequestFormat.completion
    verify_ssl: bool = True
    models_endpoint_mode: ModelsEndpointMode = ModelsEndpointMode.inherit
    models_base_url: str | None = None
    catalog_provider_id: str | None = None


class OrganizationProviderUpdate(ProviderUrls):
    name: str | None = None
    request_format: RequestFormat | None = None
    base_url: str | None = None
    api_key_ref: str | None = None
    default_model: str | None = None
    models_allowlist: list[str] | None = None
    model_overrides: dict[str, Any] | None = None
    verify_ssl: bool | None = None
    models_endpoint_mode: ModelsEndpointMode | None = None
    models_base_url: str | None = None
    enabled: bool | None = None


class OrganizationProviderOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: str
    organization_id: str
    origin: str
    catalog_provider_id: str | None = None
    name: str
    slug: str
    request_format: str
    base_url: str | None = None
    api_key_ref: str | None = None
    default_model: str
    models_allowlist: list[str] | None = None
    model_overrides: dict[str, Any] | None = None
    verify_ssl: bool
    models_endpoint_mode: str
    models_base_url: str | None = None
    enabled: bool
    last_test_status: str | None = None
    last_tested_at: datetime | None = None
    last_test_detail: dict[str, Any] | None = None
    created_at: datetime
    updated_at: datetime | None = None

    @field_serializer("base_url", "models_base_url")
    def hide_url_credentials(self, value):
        from app.core.redaction import redact

        return redact(public_url(value))

    @field_serializer("last_test_detail", "model_overrides")
    def hide_detail_credentials(self, value):
        from app.core.redaction import redact

        return redact(value)

    @field_serializer("api_key_ref")
    def hide_api_key(self, value):
        return None

    @computed_field
    @property
    def has_api_key(self) -> bool:
        return bool(self.api_key_ref)


class SetDefaultTarget(str, Enum):
    base_class = "base_class"
    system_hub = "system_hub"
    cerebellum = "cerebellum"


class SetDefaultRequest(BaseModel):
    target: SetDefaultTarget
    model: str
    base_class_ids: list[str] | None = Field(
        default=None,
        description="Required when target=base_class; multi-select 神职 ids",
    )

    @model_validator(mode="after")
    def _validate_target(self) -> SetDefaultRequest:
        if self.target == SetDefaultTarget.base_class and not self.base_class_ids:
            raise ValueError("base_class_ids required when target=base_class")
        return self


class SetDefaultOut(BaseModel):
    status: str = "ok"
    target: str
    provider_id: str
    model: str
    base_class_ids: list[str] | None = None


class SystemHubOut(BaseModel):
    provider_id: str | None = None
    model: str | None = None
    configured: bool = False


class SystemHubUpdate(BaseModel):
    provider_id: str | None = None
    model: str | None = None


class CerebellumDefaultsOut(BaseModel):
    provider_id: str | None = None
    model: str | None = None


class CerebellumDefaultsUpdate(BaseModel):
    provider_id: str | None = None
    model: str | None = None


class BaseClassProviderDefaultOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: str
    base_class_id: str
    organization_id: str
    provider_id: str
    model: str
    created_at: datetime
    updated_at: datetime | None = None


class BaseClassProviderDefaultUpdate(BaseModel):
    provider_id: str | None = None
    model: str | None = None


class ProviderCatalogEntryOut(BaseModel):
    id: str
    name: str
    api: str | None = None
    inferred_request_format: str
    model_count: int
    doc: str | None = None


class ProviderCatalogListOut(BaseModel):
    items: list[ProviderCatalogEntryOut]
    degraded: bool = False


class CatalogModelOut(BaseModel):
    id: str
    name: str
    provider: str
    context_length: int | None = None
    description: str | None = None
    reasoning: bool | None = None
    tool_call: bool | None = None
    attachment: bool | None = None
    modalities: dict[str, Any] | None = None
    limit_output: int | None = None
    cost: dict[str, Any] | None = None


class CatalogModelsOut(BaseModel):
    items: list[CatalogModelOut]
    degraded: bool = False
    default_model: str | None = None
    error: str | None = None


class ProviderTestOut(BaseModel):
    status: Literal["ok", "error"]
    detail: dict[str, Any] | None = None


class GenerateDescriptionRequest(BaseModel):
    name: str = Field(..., min_length=1, max_length=255)
    description: str | None = None
    # entity (default) | world | namespace | gene | generic
    kind: str = "entity"


class GenerateDescriptionOut(BaseModel):
    description: str


class OrganizationMemberUserRef(BaseModel):
    """Nested user payload — never a UUID wall (v4-3 D14)."""

    id: str
    username: str
    email: str
    nickname: str | None = None


class OrganizationMemberAtomRef(BaseModel):
    """One atom entry in a world-member (世界契印) item."""

    id: str
    slug: str
    name: str


class OrganizationMemberCreate(BaseModel):
    """POST /organizations/{id}/members — user_id OR unique-prefix q.

    Exactly one of ``user_id`` / ``q`` must be provided (422 otherwise).
    ``atom_slugs`` is validated against ``ATOM_CATALOG`` by the route.
    """

    user_id: str | None = Field(default=None, min_length=1, max_length=36)
    q: str | None = Field(default=None, max_length=255)
    atom_slugs: list[str] = Field(default_factory=list)

    @model_validator(mode="after")
    def _exactly_one_target(self) -> OrganizationMemberCreate:
        if (self.user_id is None) == (self.q is None):
            raise ValueError("Provide exactly one of user_id or q")
        return self


class OrganizationMemberAtomsUpdate(BaseModel):
    """PATCH /organizations/{id}/members/{contract_id} — full atom replace."""

    atom_slugs: list[str]


class OrganizationMemberOut(BaseModel):
    """One world-member item — v4-3 D14 locked response shape."""

    id: str
    user: OrganizationMemberUserRef
    atoms: list[OrganizationMemberAtomRef] = Field(default_factory=list)
    created_at: datetime
