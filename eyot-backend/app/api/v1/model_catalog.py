"""Model catalog for a world OrganizationProvider (PRD-v3).

GET /model-catalog?provider_id=… — prefer persisted models_allowlist;
otherwise catalog → models.dev / custom → remote /models.
"""

from __future__ import annotations

from fastapi import APIRouter, Query
from sqlalchemy import select

from app.api.deps import DB, CurrentUserDep, XOrgIdHeader
from app.api.v1.organizations import _get_default_org
from app.core.errors import NotFoundError
from app.core.openapi import add_error_responses
from app.core.org_scope import resolve_current_org_id
from app.models.organization import Organization
from app.models.organization_provider import OrganizationProvider
from app.schemas.organization import CatalogModelOut, CatalogModelsOut
from app.services.llm.model_catalog import model_catalog
from app.services.llm.org_provider import fetch_custom_models

router = APIRouter(tags=["ModelCatalog"])
add_error_responses(router)


@router.get("/model-catalog", response_model=CatalogModelsOut)
async def get_model_catalog(
    db: DB,
    current_user: CurrentUserDep,
    provider_id: str = Query(..., description="OrganizationProvider id"),
    q: str | None = Query(default=None),
    refresh: bool = Query(
        default=False,
        description="Bypass cached allowlist and re-fetch remote /models.dev",
    ),
    x_organization_id: XOrgIdHeader = None,
) -> CatalogModelsOut:
    # Org scope resolution (v5.2.1): honor the caller's org context so non-default
    # org providers resolve; fall back to the seeded default org when no header and
    # no sole active contract (legacy callers).
    org_id = await resolve_current_org_id(
        db, current_user.user_id, x_organization_id
    )
    if org_id is None:
        org = await _get_default_org(db)
    else:
        org = await db.get(Organization, org_id)
        if org is None or org.deleted_at is not None:
            raise NotFoundError(
                "organization.not_found",
                "errors.organization.not_found",
                f"Organization '{org_id}' not found",
            )
    result = await db.execute(
        select(OrganizationProvider).where(
            OrganizationProvider.id == provider_id,
            OrganizationProvider.organization_id == org.id,
            OrganizationProvider.deleted_at.is_(None),
        )
    )
    provider = result.scalar_one_or_none()
    if provider is None:
        raise NotFoundError(
            "organization_provider.not_found",
            "errors.organization_provider.not_found",
            f"OrganizationProvider '{provider_id}' not found",
        )

    allowlist = provider.models_allowlist
    has_allowlist = isinstance(allowlist, list) and len(allowlist) > 0

    # Persisted list from setup-time fetch is the selection source of truth.
    if has_allowlist and not refresh:
        # Enrich each allowlisted id with capability fields from the catalog
        # snapshot; ids absent from the snapshot keep id-only entries.
        models = await model_catalog.list_models()
        by_id = {m.id: m for m in models}
        items = []
        for mid in allowlist:
            mid = str(mid)
            found = by_id.get(mid)
            if found is None:
                items.append(
                    CatalogModelOut(
                        id=mid,
                        name=mid,
                        provider=provider.slug,
                    )
                )
                continue
            items.append(
                CatalogModelOut(
                    id=found.id,
                    name=found.name,
                    provider=found.provider,
                    context_length=found.context_length,
                    description=found.description,
                    reasoning=found.reasoning,
                    tool_call=found.tool_call,
                    attachment=found.attachment,
                    modalities=found.modalities,
                    limit_output=found.limit_output,
                    cost=found.cost,
                )
            )
        error = None
        degraded = False
    elif provider.origin == "catalog" and provider.catalog_provider_id:
        models, degraded = await model_catalog.list_models_for_catalog_provider(
            provider.catalog_provider_id
        )
        items = [
            CatalogModelOut(
                id=m.id,
                name=m.name,
                provider=m.provider,
                context_length=m.context_length,
            )
            for m in models
        ]
        error = None
        if has_allowlist:
            allow = {str(x) for x in allowlist}
            items = [i for i in items if i.id in allow]
    else:
        organization = await db.get(Organization, provider.organization_id)
        raw_items, error = await fetch_custom_models(provider, organization=organization)
        degraded = False
        items = [
            CatalogModelOut(
                id=i["id"],
                name=i["name"],
                provider=i["provider"],
                context_length=i.get("context_length"),
            )
            for i in raw_items
        ]
        if not any(i.id == provider.default_model for i in items):
            items.insert(
                0,
                CatalogModelOut(
                    id=provider.default_model,
                    name=provider.default_model,
                    provider=provider.slug,
                ),
            )

    if q:
        ql = q.lower()
        items = [i for i in items if ql in i.id.lower() or ql in i.name.lower()]

    return CatalogModelsOut(
        items=items,
        degraded=degraded if provider.origin == "catalog" else False,
        default_model=provider.default_model,
        error=error,
    )
