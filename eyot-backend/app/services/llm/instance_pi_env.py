"""Resolve one organization-owned effective provider for backend and native pi."""

from __future__ import annotations

import json

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.errors import ValidationError
from app.core.org_scope import scoped_visibility_clause
from app.core.preset_aliases import candidate_slugs
from app.core.redaction import redact
from app.core.resource_scope import load_resource_scope
from app.models.base_class import BaseClass
from app.models.base_class_provider_default import BaseClassProviderDefault
from app.models.entity import Entity
from app.models.instance import Instance
from app.models.organization import Organization
from app.models.organization_provider import OrganizationProvider
from app.services.llm.egress import ProxyPolicy
from app.services.llm.org_provider import build_llm_client_from_org_provider, resolve_api_key, validate_provider

_FORMAT_API = {
    "completion": "openai-completions",
    "response": "openai-responses",
    "anthropic": "anthropic-messages",
    "gemini": "google-generative-ai",
}


def provider_to_pi_env(
    provider: OrganizationProvider, *, model: str | None = None, organization=None
) -> dict[str, str]:
    selected = validate_provider(provider, provider.organization_id, model)
    key = resolve_api_key(provider.api_key_ref, organization_id=provider.organization_id)
    # Dedicated ID avoids a custom slug accidentally selecting pi's builtin provider.
    provider_id = "eyot-" + str(provider.id or provider.slug)
    models = {
        "providers": {
            provider_id: {
                "baseUrl": provider.base_url.rstrip("/"),
                "api": _FORMAT_API[provider.request_format],
                "apiKey": "$EYOT_PROVIDER_API_KEY",
                "authHeader": provider.request_format in {"completion", "response"},
                "models": [
                    {"id": selected, "name": selected, "input": ["text"], "contextWindow": 128000, "maxTokens": 4096}
                ],
            }
        }
    }
    policy = ProxyPolicy.from_organization(organization) if organization else ProxyPolicy()
    return {
        "EYOT_PROVIDER_API_KEY": key,
        "EYOT_PI_MODELS_JSON": json.dumps(models),
        "EYOT_PI_VERIFY_SSL": "true" if provider.verify_ssl else "false",
        "PI_PROVIDER": provider_id,
        "PI_MODEL": selected,
        "EYOT_PI_PROXY_JSON": json.dumps(policy.child_environment()),
    }


async def resolve_provider_for_instance(db: AsyncSession, instance_id: str):
    scope = await load_resource_scope(db, "instance", instance_id)
    instance = await db.get(Instance, instance_id)
    entity = await db.get(Entity, instance.entity_id)
    org = await db.get(Organization, scope.organization_id)
    if entity.preset_slug:
        wanted = candidate_slugs(entity.preset_slug)
        rows = list(
            (
                await db.scalars(
                    select(BaseClass).where(
                        BaseClass.slug.in_(wanted),
                        BaseClass.deleted_at.is_(None),
                        scoped_visibility_clause(BaseClass, org.id, None, namespace_id=scope.namespace_id),
                    )
                )
            ).all()
        )
        by_slug = {row.slug: row for row in rows}
        base_class = next((by_slug[slug] for slug in wanted if slug in by_slug), None)
        if base_class:
            binding = await db.scalar(
                select(BaseClassProviderDefault).where(
                    BaseClassProviderDefault.organization_id == org.id,
                    BaseClassProviderDefault.base_class_id == base_class.id,
                    BaseClassProviderDefault.deleted_at.is_(None),
                )
            )
            if binding:
                provider = await db.get(OrganizationProvider, binding.provider_id)
                return provider, validate_provider(provider, org.id, binding.model)
    for provider_id, model in [
        (org.system_hub_provider_id, org.system_hub_model),
        (org.cerebellum_default_provider_id, org.cerebellum_default_model),
    ]:
        if provider_id is not None:
            provider = await db.get(OrganizationProvider, provider_id)
            return provider, validate_provider(provider, org.id, model)
    provider = await db.scalar(
        select(OrganizationProvider)
        .where(
            OrganizationProvider.organization_id == org.id,
            OrganizationProvider.enabled.is_(True),
            OrganizationProvider.deleted_at.is_(None),
        )
        .order_by(OrganizationProvider.created_at.asc(), OrganizationProvider.id.asc())
        .limit(1)
    )
    return (provider, validate_provider(provider, org.id)) if provider else (None, None)


async def resolve_pi_env_for_instance(db: AsyncSession, instance_id: str) -> dict[str, str]:
    provider, model = await resolve_provider_for_instance(db, instance_id)
    if provider is None:
        raise ValidationError(
            "llm.provider_unconfigured",
            "errors.llm.provider_unconfigured",
            "Configure an organization provider before deploying",
        )
    org = await db.get(Organization, provider.organization_id)
    return provider_to_pi_env(provider, model=model, organization=org)


async def build_instance_llm_client(db: AsyncSession, instance_id: str):
    provider, model = await resolve_provider_for_instance(db, instance_id)
    if provider is None:
        return None
    org = await db.get(Organization, provider.organization_id)
    return build_llm_client_from_org_provider(provider, model=model, organization=org)


def redact_env_for_snapshot(env):
    return redact(env)
