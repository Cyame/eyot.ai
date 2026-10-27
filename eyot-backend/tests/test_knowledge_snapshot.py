"""Knowledge inheritance and credential exclusion from model/API surfaces."""

from types import SimpleNamespace

import pytest
from sqlalchemy import select

from app.core.config import settings
from app.core.knowledge_credentials import decrypt_knowledge, encrypt_knowledge
from app.core.knowledge_spawn import build_knowledge_snapshot, compute_has_knowledge
from app.core.prompt_compose import build_prompt_scaffold
from app.models.base_class import BaseClass
from app.models.entity import Entity
from app.models.instance import Instance
from app.models.knowledge import KnowledgeEntry
from app.models.organization import Namespace
from app.models.workspace import Workspace
from app.schemas.knowledge import KnowledgeEntryOut


def test_encrypted_credential_never_serializes_body(monkeypatch):
    from datetime import datetime, timezone

    monkeypatch.setattr(settings, "ENCRYPTION_KEY", "synthetic-test-key")
    encrypted = encrypt_knowledge("synthetic-password")
    assert "synthetic-password" not in encrypted
    assert decrypt_knowledge(encrypted) == "synthetic-password"
    item = SimpleNamespace(id="id", key="key", title="Title", body="synthetic-password",
                           content_kind="credential", binding_status="bound", scope="org",
                           created_at=datetime.now(timezone.utc))
    assert KnowledgeEntryOut.model_validate(item).model_dump()["body"] == ""


@pytest.mark.asyncio
async def test_three_states_and_one_snapshot(session, monkeypatch):
    monkeypatch.setattr(settings, "EYOT_GENE_VERSIONS_ENABLED", True)
    monkeypatch.setattr(settings, "ENCRYPTION_KEY", "synthetic-test-key")
    ns = await session.scalar(select(Namespace).where(Namespace.slug == "default", Namespace.deleted_at.is_(None)))
    base = BaseClass(slug="snapshot-base", name="Base", scope="system", has_knowledge=["doc", "auth"])
    entity = Entity(namespace_id=ns.id, name="Snapshot", slug="snapshot", preset_slug=base.slug)
    workspace = Workspace(namespace_id=ns.id, name="Snapshot", slug="snapshot")
    session.add_all([base, entity, workspace])
    await session.flush()
    instance = Instance(entity_id=entity.id, workspace_id=workspace.id)
    doc = KnowledgeEntry(key="doc", title="Doc", body="original", scope="org", organization_id=ns.org_id,
                         content_kind="content")
    secret = KnowledgeEntry(key="auth", title="Auth", body="", scope="org", organization_id=ns.org_id,
                            content_kind="credential", credential_encrypted=encrypt_knowledge("synthetic-password"))
    session.add_all([instance, doc, secret])
    await session.flush()
    assert await compute_has_knowledge(session, entity) == {"doc", "auth"}
    entity.has_knowledge = []
    assert await compute_has_knowledge(session, entity) == set()
    entity.has_knowledge = ["doc"]
    assert await compute_has_knowledge(session, entity) == {"doc"}
    entity.has_knowledge = None
    snapshot = await build_knowledge_snapshot(session, instance, entity)
    assert snapshot["env"] == {"doc": "original"}
    assert snapshot["documents"] == [{"key": "doc", "title": "Doc", "body": "original"}]
    prompt = build_prompt_scaffold({}, knowledge=snapshot["documents"])
    assert "original" in prompt and "synthetic-password" not in prompt
    assert "synthetic-password" not in str(snapshot)
    assert decrypt_knowledge(snapshot["credential_payload"]["auth"]) == "synthetic-password"
    doc.body = "changed"
    await session.flush()
    assert snapshot["env"]["doc"] == "original"
    refreshed = await build_knowledge_snapshot(session, instance, entity)
    assert refreshed["content_hash"] != snapshot["content_hash"]
    instance.runtime_config = {"has_knowledge": []}
    empty = await build_knowledge_snapshot(session, instance, entity)
    assert empty["env"] == {} and empty["credential_payload"] == {}


@pytest.mark.asyncio
async def test_credential_api_never_returns_plaintext_or_ciphertext(client, session, monkeypatch, create_org_bundle):
    from tests.test_v4_1_ai_gene_cross_org import _register

    monkeypatch.setattr(settings, "ENCRYPTION_KEY", "synthetic-test-key")
    token, user_id = _register(client, "knowledge-credentials", "knowledge-credentials@example.com")
    bundle = await create_org_bundle(user_id, atoms=("can_manage_knowledge",))
    headers = {"Authorization": f"Bearer {token}", "X-Organization-Id": bundle.org.id}
    response = client.post("/api/v1/knowledge", headers=headers, json={
        "key": "synthetic-auth", "title": "Authentication", "body": "synthetic-password",
        "content_kind": "credential", "scope": "org", "organization_id": bundle.org.id,
    })
    assert response.status_code == 201, response.text
    entry_id = response.json()["id"]
    entry = await session.get(KnowledgeEntry, entry_id)
    assert entry.body == ""
    assert decrypt_knowledge(entry.credential_encrypted) == "synthetic-password"
    for url in ("/api/v1/knowledge", f"/api/v1/knowledge/{entry_id}"):
        result = client.get(url, headers=headers)
        assert result.status_code == 200, result.text
        assert "synthetic-password" not in result.text
        assert entry.credential_encrypted not in result.text
    denied = client.patch(f"/api/v1/knowledge/{entry_id}", headers=headers, json={"content_kind": "content"})
    assert denied.status_code == 422


@pytest.mark.asyncio
async def test_system_convention_seeds_are_content_without_classifying_user_rows(session):
    from app.core.knowledge import ensure_knowledge_seeds
    rows = await ensure_knowledge_seeds(session)
    row = next(iter(rows.values()))
    row.content_kind = "unclassified"
    user_row = KnowledgeEntry(key="user-unclassified", title="User", body="Not inferred", scope="system")
    session.add(user_row)
    await session.flush()
    refreshed = await ensure_knowledge_seeds(session)
    assert all(entry.content_kind == "content" for entry in refreshed.values())
    assert user_row.content_kind == "unclassified"
