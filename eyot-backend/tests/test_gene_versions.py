"""C0 release identity, snapshot integrity, and tenant boundary regression."""

from types import SimpleNamespace

import pytest
from sqlalchemy import select

from app.core.capabilities import _gene_inline_to_dict, build_capabilities_manifest
from app.core.errors import ConflictError, ValidationError
from app.core.gene_versions import normalize_manifest, publish_version, require_version, version_tuple
from app.models.ai_gene import AiGene, BaseClassAiGene
from app.models.base_class import BaseClass


def test_packaging_preserves_execution_and_does_not_alias_source():
    config = {"body": "Read references/guide.md", "files": {"references/guide.md": "guide"}}
    source = SimpleNamespace(name="guide", type="skill", description="guide",
                             config_template=config, required_knowledge=["project"])
    packed = build_capabilities_manifest([source])[0]
    expanded = _gene_inline_to_dict(packed)
    config["files"]["references/guide.md"] = "changed"
    assert expanded["config_template"]["files"]["references/guide.md"] == "guide"
    assert expanded["required_knowledge"] == ["project"]


def test_release_normalization_conflict():
    with pytest.raises(ConflictError):
        normalize_manifest({"capabilities": [{"name": "x", "type": "skill"}, {"name": "x", "type": "tool"}]})
    assert normalize_manifest({"capabilities": [{"name": "x"}, {"name": "x"}]}) == {
        "capabilities": [{"name": "x"}],
    }


@pytest.mark.parametrize("version", ["0.1.0", "v01.0.0", "v0.1", "v0.1.0\n", "v-1.0.0"])
def test_invalid_version(version):
    with pytest.raises(ValidationError):
        version_tuple(version)


@pytest.mark.asyncio
async def test_publish_immutable_idempotent_and_does_not_upgrade_binding(session):
    gene = AiGene(slug="release-test", name="Release", scope="system")
    base = BaseClass(slug="release-base", name="Base", scope="system")
    session.add_all([gene, base])
    await session.flush()
    manifest = {"capabilities": [{"name": "guide", "type": "skill", "config_template": {"body": "old"}}]}
    first = await publish_version(session, gene, manifest=manifest)
    link = BaseClassAiGene(base_class_id=base.id, ai_gene_id=gene.id, gene_version_id=first.id)
    session.add(link)
    await session.flush()
    assert first.version == "v0.1.0"
    assert (await publish_version(session, gene, manifest=manifest)).id == first.id
    manifest["capabilities"][0]["config_template"]["body"] = "new"
    second = await publish_version(session, gene, manifest=manifest)
    assert second.version == "v0.1.1"
    assert second.content_hash != first.content_hash
    assert link.gene_version_id == first.id
    assert first.manifest["capabilities"][0]["config_template"]["body"] == "old"
    with pytest.raises(ConflictError, match="Version content is immutable"):
        await publish_version(session, gene, manifest=manifest, version="v0.1.0")
    with pytest.raises(ConflictError, match="Version must increase"):
        await publish_version(session, gene, manifest=manifest, version="v0.0.9")
    assert (await require_version(session, gene.id, first.id)).id == first.id


@pytest.mark.asyncio
async def test_versions_respect_tenant_access(client, session, create_org_bundle):
    from tests.test_v4_1_ai_gene_cross_org import _register

    _register(client, "release-admin", "release-admin@example.com")
    token, user_id = _register(client, "release-member", "release-member@example.com")
    other_token, other_id = _register(client, "release-other", "release-other@example.com")
    bundle = await create_org_bundle(user_id, atoms=("can_manage_ai_genes",))
    from app.models.organization import Organization
    other_org = Organization(slug="other-release-org", name="Other")
    session.add(other_org)
    await session.flush()
    await create_org_bundle(other_id, organization=other_org, atoms=("can_manage_ai_genes",))
    gene = AiGene(slug="private-release", name="Private", scope="org", organization_id=bundle.org.id)
    session.add(gene)
    await session.commit()
    headers = {"Authorization": f"Bearer {token}", "X-Organization-Id": bundle.org.id}
    url = f"/api/v1/ai-genes/{gene.id}/versions"
    body = {"manifest": {"capabilities": []}}
    result = client.post(url, headers=headers, json=body)
    assert result.status_code == 201, result.text
    assert result.json()["display_version"].startswith("v0.1.0 + ")
    assert client.get(url, headers=headers).status_code == 200
    alien = {"Authorization": f"Bearer {other_token}"}
    assert client.get(url, headers=alien).status_code in (403, 404)
    assert client.post(url, headers=alien, json=body).status_code in (403, 404)
    from app.models.gene_version import GeneVersion
    assert len((await session.scalars(select(GeneVersion).where(GeneVersion.ai_gene_id == gene.id))).all()) == 1
