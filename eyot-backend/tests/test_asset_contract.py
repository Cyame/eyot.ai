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
