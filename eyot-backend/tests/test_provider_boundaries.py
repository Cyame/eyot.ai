"""Organization provider selection, write-only secrets and real HTTP egress."""

from __future__ import annotations

import json
import uuid
from types import SimpleNamespace

import pytest
from sqlalchemy import select

from app.core.config import settings
from app.core.gene_atoms import ORG_OWNER_ATOMS, ensure_atom_genes
from app.core.org_contract import ensure_org_contract, grant_atoms
from app.core.security import create_access_token
from app.models.base_class import BaseClass
from app.models.organization import Namespace, Organization
from app.models.organization_provider import OrganizationProvider
from app.models.user import User
from app.services.llm.egress import ProxyPolicy
from app.services.llm.instance_pi_env import provider_to_pi_env, resolve_provider_for_instance
from app.services.llm.llm_client import LLMError
from app.services.llm.org_provider import resolve_api_key


@pytest.fixture
async def provider_tenants(session, workspace_factory, instance_factory):
    await ensure_atom_genes(session)
    result = []
    base = await session.scalar(select(BaseClass).where(BaseClass.slug == "fox", BaseClass.deleted_at.is_(None)))
    for label in ("a", "b"):
        org = Organization(slug=f"provider-{label}-{uuid.uuid4().hex[:6]}", name=label)
        session.add(org)
        await session.flush()
        namespace = Namespace(org_id=org.id, slug="region", name=label)
        user = User(
            username=f"provider-{uuid.uuid4().hex[:8]}",
            email=f"{uuid.uuid4().hex}@test.invalid",
            password_hash="unused",
            is_super_admin=False,
        )
        session.add_all([namespace, user])
        await session.flush()
        contract = await ensure_org_contract(session, organization_id=org.id, user_id=user.id)
        await grant_atoms(session, contract.id, ORG_OWNER_ATOMS)
        workspace = await workspace_factory(namespace_id=namespace.id)
        instance = await instance_factory(workspace_id=workspace.id, status="running")
        from app.models.entity import Entity

        entity = await session.get(Entity, instance.entity_id)
        entity.preset_slug = base.slug
        provider = OrganizationProvider(
            organization_id=org.id,
            origin="custom",
            name=label,
            slug=label,
            api_key_ref=f"synthetic-key-{label}",
            request_format="completion",
            base_url="http://provider.invalid/v1",
            default_model=f"model-{label}",
            enabled=True,
            verify_ssl=True,
        )
        session.add(provider)
        await session.flush()
        headers = {
            "Authorization": "Bearer " + create_access_token(user.id, False, settings.JWT_SECRET),
            "X-Organization-Id": org.id,
        }
        result.append(SimpleNamespace(org=org, instance=instance, provider=provider, headers=headers, base=base))
    await session.commit()
    return result


async def test_two_orgs_can_bind_the_same_system_base_class_independently(client, provider_tenants, session):
    first, second = provider_tenants
    path = f"/api/v1/base-classes/by-id/{first.base.id}/provider-default"
    for tenant in provider_tenants:
        response = client.patch(
            path,
            headers=tenant.headers,
            json={"provider_id": tenant.provider.id, "model": tenant.provider.default_model},
        )
        assert response.status_code == 200, response.text
        assert response.json()["organization_id"] == tenant.org.id
    for tenant in provider_tenants:
        response = client.get(path, headers=tenant.headers)
        assert response.status_code == 200, response.text
        assert response.json()["provider_id"] == tenant.provider.id
        provider, model = await resolve_provider_for_instance(session, tenant.instance.id)
        assert provider.id == tenant.provider.id
        assert model == tenant.provider.default_model
    response = client.patch(
        path, headers=first.headers, json={"provider_id": second.provider.id, "model": second.provider.default_model}
    )
    assert response.status_code == 403, response.text


@pytest.mark.parametrize("invalid", ["disabled", "deleted", "foreign", "empty_key", "invalid_model"])
async def test_explicit_invalid_binding_does_not_fall_through(provider_tenants, session, invalid):
    first, second = provider_tenants
    provider = first.provider
    first.org.system_hub_provider_id = second.provider.id if invalid == "foreign" else provider.id
    first.org.cerebellum_default_provider_id = provider.id
    if invalid == "disabled":
        provider.enabled = False
    elif invalid == "deleted":
        provider.soft_delete()
    elif invalid == "empty_key":
        provider.api_key_ref = ""
    elif invalid == "invalid_model":
        provider.models_allowlist = [provider.default_model]
        first.org.system_hub_model = "missing-model"
    await session.commit()
    with pytest.raises(LLMError):
        await resolve_provider_for_instance(session, first.instance.id)


async def test_missing_layers_only_fall_through_within_the_same_org(provider_tenants, session):
    first, second = provider_tenants
    provider, model = await resolve_provider_for_instance(session, first.instance.id)
    assert provider.id == first.provider.id
    assert model == "model-a"
    first.provider.soft_delete()
    await session.commit()
    assert await resolve_provider_for_instance(session, first.instance.id) == (None, None)
    assert second.provider.enabled


async def test_credential_reference_cannot_read_unregistered_process_secrets(provider_tenants, monkeypatch):
    first, second = provider_tenants
    monkeypatch.setenv("JWT_SECRET", "unrelated-platform-secret")
    assert resolve_api_key("JWT_SECRET", organization_id=first.org.id) == "JWT_SECRET"
    with pytest.raises(LLMError):
        resolve_api_key("env:JWT_SECRET", organization_id=first.org.id)
    monkeypatch.setattr(settings, "PROVIDER_CREDENTIAL_REFS", {first.org.id: {"model-key": "FIXTURE_REGISTERED_KEY"}})
    monkeypatch.setenv("FIXTURE_REGISTERED_KEY", "registered-organization-key")
    assert resolve_api_key("env:model-key", organization_id=first.org.id) == "registered-organization-key"
    with pytest.raises(LLMError):
        resolve_api_key("env:model-key", organization_id=second.org.id)


async def test_provider_patch_preserves_omitted_key_and_model_and_output_is_write_only(
    client, provider_tenants, session
):
    tenant = provider_tenants[0]
    path = f"/api/v1/organizations/{tenant.org.id}/providers/{tenant.provider.id}"
    response = client.patch(path, headers=tenant.headers, json={"name": "renamed"})
    assert response.status_code == 200, response.text
    data = response.json()
    assert data["api_key_ref"] is None and data["has_api_key"] is True
    assert data["default_model"] == tenant.provider.default_model
    assert tenant.provider.api_key_ref not in response.text
    await session.refresh(tenant.provider)
    assert tenant.provider.api_key_ref == "synthetic-key-a"
    response = client.patch(path, headers=tenant.headers, json={"api_key_ref": None})
    assert response.status_code == 422, response.text


async def test_proxy_write_only_round_trip_omission_and_explicit_clear(client, provider_tenants, session):
    tenant = provider_tenants[0]
    path = f"/api/v1/organizations/{tenant.org.id}"
    proxy = "http://private-user:private-password@proxy.invalid:8080"
    response = client.patch(path, headers=tenant.headers, json={"http_proxy": proxy, "no_proxy": "localhost,.internal"})
    assert response.status_code == 200, response.text
    assert response.json()["http_proxy"] == "http://proxy.invalid:8080"
    assert response.json()["has_http_proxy_credentials"] is True
    assert "private-password" not in response.text and "private-user" not in response.text
    response = client.patch(path, headers=tenant.headers, json={"description": "unchanged proxy"})
    assert response.status_code == 200, response.text
    await session.refresh(tenant.org)
    assert tenant.org.http_proxy == proxy
    response = client.patch(path, headers=tenant.headers, json={"http_proxy": None})
    assert response.status_code == 200, response.text
    await session.refresh(tenant.org)
    assert tenant.org.http_proxy is None
    assert not response.json()["has_http_proxy_credentials"]
    for payload in [
        {"http_proxy": "socks5://proxy.invalid:1080"},
        {"http_proxy": "http://proxy.invalid:9", "proxy_host": "legacy.invalid"},
    ]:
        response = client.patch(path, headers=tenant.headers, json=payload)
        assert response.status_code == 422, response.text


def test_proxy_selection_and_no_proxy_are_explicit():
    policy = ProxyPolicy(
        http_proxy="http://http.invalid:1",
        https_proxy="https://https.invalid:2",
        all_proxy="http://all.invalid:3",
        no_proxy="localhost,.internal,example.org:443",
    )
    assert policy.for_url("http://public.invalid") == "http://http.invalid:1"
    assert policy.for_url("https://public.invalid") == "https://https.invalid:2"
    for url in ("http://localhost:9", "https://host.internal", "https://example.org"):
        assert policy.for_url(url) is None
    assert policy.for_url("http://example.org") == "http://http.invalid:1"
    assert ProxyPolicy(all_proxy="http://all.invalid:3").for_url("https://public.invalid") == "http://all.invalid:3"


async def test_native_pi_configuration_contains_only_selected_provider_and_env_reference(provider_tenants):
    tenant = provider_tenants[0]
    environment = provider_to_pi_env(tenant.provider, organization=tenant.org)
    configuration = json.loads(environment["EYOT_PI_MODELS_JSON"])
    selected = configuration["providers"][environment["PI_PROVIDER"]]
    assert selected["api"] == "openai-completions"
    assert selected["apiKey"] == "$EYOT_PROVIDER_API_KEY"
    assert tenant.provider.api_key_ref not in environment["EYOT_PI_MODELS_JSON"]
    assert "OPENAI_API_KEY" not in environment
    assert environment["PI_MODEL"] == tenant.provider.default_model
    assert set(configuration["providers"]) == {environment["PI_PROVIDER"]}


async def test_composer_and_python_loop_never_inherit_a_global_provider(provider_tenants, session, monkeypatch):
    from contextlib import asynccontextmanager

    from app.agent_runtime.loop import _tenant_loop_client
    from app.core.composer_turns import _iter_tokens
    from app.services.llm.llm_client import TokenChunk

    tenant = provider_tenants[0]
    monkeypatch.setenv("OPENAI_API_KEY", "unrelated-global-billing-key")
    captured = []

    class SelectedClient:
        def __init__(self, **kwargs):
            captured.append(kwargs)

        async def stream(self, messages):
            yield TokenChunk(token="organization reply", finish_reason="stop")

    @asynccontextmanager
    async def context():
        yield session

    monkeypatch.setattr("app.core.db.get_session_factory", lambda: context)
    monkeypatch.setattr("app.agent_runtime.loop.get_session_factory", lambda: context)
    monkeypatch.setattr("app.services.llm.org_provider.LLMClient", SelectedClient)
    result = [chunk.token async for chunk in _iter_tokens("synthetic", instance_id=tenant.instance.id)]
    assert result == ["organization reply"]
    assert captured[-1]["api_key"] == tenant.provider.api_key_ref
    assert await _tenant_loop_client(tenant.instance.id, k8s_mode=False) is not None
    assert captured[-1]["api_key"] == tenant.provider.api_key_ref
    tenant.provider.soft_delete()
    await session.commit()
    count = len(captured)
    result = [chunk.token async for chunk in _iter_tokens("synthetic", instance_id=tenant.instance.id)]
    assert "".join(result) == "[stub] synthetic"
    assert await _tenant_loop_client(tenant.instance.id, k8s_mode=False) is None
    assert len(captured) == count


async def test_clone_cannot_rehome_a_foreign_provider_secret(client, provider_tenants, session):
    first, second = provider_tenants
    first.org.system_hub_provider_id = second.provider.id
    await session.commit()
    response = client.post(
        f"/api/v1/organizations/{first.org.id}/clone",
        headers=first.headers,
        json={"slug": "clone-with-foreign-provider"},
    )
    assert response.status_code == 422, response.text
    assert response.json()["error_code"] == "clone.provider_unavailable"
    assert (
        await session.scalar(select(Organization.id).where(Organization.slug == "clone-with-foreign-provider")) is None
    )
