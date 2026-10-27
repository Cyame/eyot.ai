from uuid import uuid4

import pytest

from app.core.asset_contract import validate_assets
from app.core.errors import ConflictError, ValidationError
from app.schemas.runtime import RuntimeEventIn
from app.services.execution_store import claim_owner
from app.services.runtime_events import ingest_event


def test_asset_contract_keeps_all_types_and_rejects_invalid_resources():
    configs = {"skill": {"body": "read guide"}, "command": {"template": "Review {{args}}"},
               "tool": {"command": "node", "input_schema": {"type": "object"}},
               "mcp": {"transport": "streamable-http", "url": "https://example.test/mcp"},
               "lsp": {"command": "language-server"}}
    assets = [{"name": "sample-" + kind, "type": kind, "config_template": config}
              for kind, config in configs.items()]
    assert len(validate_assets(assets)["assets"]) == 5
    assets[0]["config_template"]["files"] = {"../escape": "invalid"}
    with pytest.raises(ValidationError):
        validate_assets(assets)
    with pytest.raises(ValidationError):
        validate_assets([{"name": "cmd-resume", "type": "command", "config_template": {"template": "bad"}}])


@pytest.mark.asyncio
async def test_configuration_receipt_checks_owner_and_exact_snapshot(session, instance_factory):
    instance = await instance_factory()
    instance.active_hash = "old"
    instance.runtime_config = {"desired_hash": "new", "asset_hash": "assets"}
    state = await claim_owner(session, instance.id, str(uuid4()), [])
    await session.flush()
    async def receipt(epoch, config):
        return await ingest_event(session, instance.id, RuntimeEventIn(event_id=uuid4(), owner_epoch=epoch,
            kind="configuration.applied", data={"configuration_hash": config, "asset_hash": "assets"}))
    with pytest.raises(ConflictError):
        await receipt(state.owner_epoch, "wrong")
    assert instance.active_hash == "old"
    with pytest.raises(ConflictError):
        await receipt(state.owner_epoch + 1, "new")
    await receipt(state.owner_epoch, "new")
    assert instance.active_hash == "new"
    assert instance.runtime_config["configuration_status"] == "applied"


@pytest.mark.asyncio
async def test_bundle_hash_survives_prompt_autoflush(session, instance_factory, monkeypatch):
    import json

    from app.core.config import settings
    from app.services.deploy_service import _build_agent_bundle

    instance = await instance_factory()
    monkeypatch.setattr(settings, "EYOT_GENE_VERSIONS_ENABLED", True)

    async def config(*args, **kwargs):
        return {"default_capabilities": [], "required_knowledge": []}

    async def knowledge(*args, **kwargs):
        return {"documents": [], "env": {}, "credential_payload": {}}

    async def prompt(*args, **kwargs):
        await session.flush()
        return "Synthetic test prompt"

    monkeypatch.setattr("app.core.overlay.resolve_instance_agent_config", config)
    monkeypatch.setattr("app.core.knowledge_spawn.build_knowledge_snapshot", knowledge)
    monkeypatch.setattr("app.core.prompt_compose.compose_system_prompt_with_world_hub", prompt)
    bundle = await _build_agent_bundle(session, instance.id)
    expected = json.loads(bundle["assets.json"])
    await session.flush()
    await session.refresh(instance)
    assert instance.runtime_config["desired_hash"] == expected["configuration_hash"]
    assert instance.runtime_config["asset_hash"] == expected["content_hash"]
    assert instance.runtime_config["configuration_status"] == "pending"


def test_public_upgrade_target_hash_keeps_failed_target_without_exposing_snapshot():
    import json

    from app.api.v1.config_upgrades import public_plan
    from app.core.gene_versions import content_hash
    snapshot = {"agent_config": {"gene_versions": ["new"]},
                "knowledge": {"credential_payload": {"token": "private-value"}},
                "assets": {"content_hash": "asset-hash"}}
    plan = public_plan({"snapshots": {"instance": snapshot}, "steps": [{"script": "private script"}]})
    expected = content_hash({**snapshot, "assets": "asset-hash"})
    assert plan["configuration_hashes"] == {"instance": expected}
    assert "private-value" not in json.dumps(plan) and "snapshots" not in plan and "steps" not in plan
