"""HTTP, Tunnel and persistence boundaries for instance credentials."""

import json
from datetime import datetime, timedelta, timezone
from unittest.mock import AsyncMock, MagicMock

import pytest
from sqlalchemy import select
from starlette.testclient import WebSocketDisconnect
from starlette.websockets import WebSocketState

from app.core.errors import UnauthorizedError, ValidationError
from app.core.instance_identity import authenticate_instance
from app.models.event import Event
from app.models.inject_queue import InstanceInjectQueue
from app.models.organization import Namespace, Organization
from app.schemas.instance import InstanceOut
from app.services.deploy_service import _dump_deploy_config_snapshot, _instance_pod_env, deploy_existing_instance
from app.services.tunnel.protocol import TunnelMessage
from app.services.tunnel.tunnel_hub import ingest_host_frame, tunnel_hub
from tests.instance_auth import instance_headers


@pytest.fixture
async def identities(session, instance_factory, workspace_factory):
    instances = []
    for label in ("a", "b"):
        org = Organization(slug=f"identity-{label}", name=label)
        session.add(org)
        await session.flush()
        ns = Namespace(org_id=org.id, slug="region", name=label)
        session.add(ns)
        await session.flush()
        ws = await workspace_factory(namespace_id=ns.id)
        instances.append(await instance_factory(workspace_id=ws.id, status="running"))
    await session.commit()
    return instances


async def test_shared_token_and_other_instance_id_are_rejected(client, identities, monkeypatch):
    first, second = identities
    monkeypatch.setenv("EYOT_API_TOKEN", "obsolete-shared-secret")
    path = f"/api/v1/internal/control/poll?instance_id={first.id}"
    for headers in [
        {"Authorization": "Bearer obsolete-shared-secret"},
        {"Authorization": "Bearer obsolete-shared-secret", "X-Eyot-Instance-Id": first.id},
        {**instance_headers(first), "X-Eyot-Instance-Id": second.id},
    ]:
        response = client.get(path, headers=headers)
        assert response.status_code == 401, response.text
    response = client.get(path, headers=instance_headers(first))
    assert response.status_code == 200, response.text
    response = client.get(f"/api/v1/internal/control/poll?instance_id={second.id}", headers=instance_headers(first))
    assert response.status_code == 403


async def test_hub_and_report_cannot_target_other_workspace(client, identities):
    first, second = identities
    headers = instance_headers(first)
    cases = [
        ("/hub/read", {"workspace_id": second.workspace_id, "refs": [{"scope": "hub", "path": "a.md"}]}),
        ("/hub/write", {"workspace_id": second.workspace_id, "instance_id": first.id,
                        "scope": "shared", "path": "a.md", "content": "synthetic"}),
        ("/report", {"workspace_id": first.workspace_id, "instance_id": second.id, "outcome": "ok"}),
    ]
    for path, body in cases:
        response = client.post("/api/v1/internal" + path, headers=headers, json=body)
        assert response.status_code == 403, response.text


async def test_mixed_ack_fails_without_changing_either_row(client, identities, session):
    first, second = identities
    rows = [InstanceInjectQueue(
        instance_id=inst.id, kind="collab_inject", delivery_mode="wake", payload={},
        status="delivered", expires_at=datetime.now(timezone.utc) + timedelta(hours=1),
    ) for inst in identities]
    session.add_all(rows)
    await session.commit()
    response = client.post("/api/v1/internal/control/ack", headers=instance_headers(first),
                           json={"queue_ids": [row.id for row in rows]})
    assert response.status_code == 403, response.text
    for row in rows:
        await session.refresh(row)
        assert row.status == "delivered"
    assert not await session.scalar(select(Event.id).where(Event.type == "harness.inject_applied"))


async def test_agent_event_actor_type_and_event_family_are_constrained(client, identities, session):
    first, second = identities
    body = {"type": "harness.checkpoint", "actor_type": "instance", "actor_id": first.id,
            "resource_type": "instance", "resource_id": first.id, "payload": {"token_estimate": 3}}
    for patch in [{"type": "harness.control_sent"}, {"actor_type": "system"},
                  {"actor_id": second.id}, {"resource_id": second.id}, {"actor_id": None}]:
        response = client.post("/api/v1/internal/events/emit", headers=instance_headers(first), json={**body, **patch})
        assert response.status_code == 403, response.text
    body["payload"]["proxy_token"] = first.proxy_token
    response = client.post("/api/v1/internal/events/emit", headers=instance_headers(first), json=body)
    assert response.status_code == 201, response.text
    event = await session.get(Event, response.json()["event_id"])
    from app.models.workspace import Workspace

    workspace = await session.get(Workspace, first.workspace_id)
    namespace = await session.get(Namespace, workspace.namespace_id)
    assert event.organization_id == namespace.org_id
    assert event.workspace_id == first.workspace_id
    assert first.proxy_token not in str(event.payload)


@pytest.mark.parametrize("parent", ["instance", "entity", "workspace", "namespace", "organization"])
async def test_deleted_identity_ancestor_revokes_http(client, identities, session, parent):
    from app.models.entity import Entity
    from app.models.workspace import Workspace

    inst = identities[0]
    headers = instance_headers(inst)
    workspace = await session.get(Workspace, inst.workspace_id)
    ns = await session.get(Namespace, workspace.namespace_id)
    row = {"instance": inst, "entity": await session.get(Entity, inst.entity_id), "workspace": workspace,
           "namespace": ns, "organization": await session.get(Organization, ns.org_id)}[parent]
    row.soft_delete()
    await session.commit()
    response = client.get(f"/api/v1/internal/control/poll?instance_id={inst.id}", headers=headers)
    assert response.status_code == 401, response.text


async def test_redeploy_rotates_token_and_closes_old_tunnel(identities, session, monkeypatch):
    monkeypatch.setattr("app.services.llm.instance_pi_env.resolve_pi_env_for_instance", AsyncMock(return_value={}))
    inst = identities[0]
    old = inst.proxy_token
    websocket = MagicMock(client_state=WebSocketState.CONNECTED, close=AsyncMock())
    await tunnel_hub.register(inst.id, websocket)
    record_id, context = await deploy_existing_instance(inst.id, db=session)
    assert record_id
    assert inst.proxy_token and inst.proxy_token != old
    assert context.env_vars["EYOT_PROXY_TOKEN"] == inst.proxy_token
    websocket.close.assert_awaited_once()
    assert not tunnel_hub.is_connected(inst.id)
    with pytest.raises(UnauthorizedError):
        await authenticate_instance(session, inst.id, old)
    await authenticate_instance(session, inst.id, inst.proxy_token)


async def test_tunnel_rechecks_credential_on_each_frame(client, identities, session):
    inst = identities[0]
    token = inst.proxy_token
    with client.websocket_connect("/api/v1/tunnel/connect") as ws:
        ws.send_json({"type": "auth", "payload": {"instance_id": inst.id, "proxy_token": token}})
        assert ws.receive_json()["type"] == "auth.ok"
        inst.proxy_token = "replacement-identity"
        await session.commit()
        ws.send_json({"type": "pong", "payload": {}})
        with pytest.raises(WebSocketDisconnect):
            ws.receive_json()


async def test_tunnel_cannot_answer_another_instances_turn(monkeypatch):
    from app.core import composer_turns as ct
    state = ct.ComposerTurnState(turn_id="owned-turn", instance_id="second", workspace_id="ws",
                                 target_entity="synthetic", via_tunnel=True)
    ct._TURNS[state.turn_id] = state
    try:
        await ingest_host_frame("first", TunnelMessage(type="chat.response.chunk", turn_id=state.turn_id,
                                                       payload={"token": "forged"}))
        assert state.queue.empty()
        assert not state.reply_text
    finally:
        ct._TURNS.pop(state.turn_id, None)


def test_runtime_environment_and_snapshots_protect_credentials():
    for key in ("EYOT_INSTANCE_ID", "EYOT_API_URL", "PI_MODEL", "OPENAI_API_KEY", "http_proxy"):
        with pytest.raises(ValidationError):
            _instance_pod_env("instance", "per-instance", {key: "forged"})
    snapshot = _dump_deploy_config_snapshot({"proxy_token": "unique-secret", "env_vars": {
        "CUSTOM_VALUE": "hidden", "EYOT_PROXY_TOKEN": "unique-secret", "PI_MODEL": "model",
    }, "proxy_url": "http://user:password@proxy.invalid"})
    assert "unique-secret" not in snapshot and "hidden" not in snapshot and "password" not in snapshot
    assert json.loads(snapshot)["env_vars"]["PI_MODEL"] == "model"


async def test_instance_api_serialization_never_exposes_credentials(identities):
    inst = identities[0]
    inst.runtime_config = {"api_key": "provider-key", "env": {"UNCLASSIFIED_NAME": "sensitive-value"}}
    result = InstanceOut.model_validate(inst).model_dump_json()
    assert inst.proxy_token not in result
    assert "provider-key" not in result and "sensitive-value" not in result


def test_chat_text_tokens_survive_credential_redaction():
    from app.core.redaction import redact

    assert redact({"token": "reply text", "proxy_token": "secret"}, keep_text_token=True) == {
        "token": "reply text", "proxy_token": "***",
    }


async def test_python_adapter_uses_instance_headers_and_ignores_process_proxies(monkeypatch):
    import httpx

    from app.agent_runtime import k8s_adapter

    monkeypatch.setenv("EYOT_INSTANCE_ID", "instance-a")
    monkeypatch.setenv("EYOT_PROXY_TOKEN", "instance-only")
    monkeypatch.setenv("EYOT_API_TOKEN", "obsolete-shared-token")
    monkeypatch.setenv("HTTPS_PROXY", "http://unrelated-proxy.invalid:9")
    async with k8s_adapter.get_httpx_client() as client:
        assert client._trust_env is False

    def respond(request):
        assert request.headers["Authorization"] == "Bearer instance-only"
        assert request.headers["X-Eyot-Instance-Id"] == "instance-a"
        assert "obsolete-shared-token" not in str(request.headers)
        return httpx.Response(200, json={"acked": 1})

    monkeypatch.setattr(k8s_adapter, "get_httpx_client", lambda: httpx.AsyncClient(
        transport=httpx.MockTransport(respond), trust_env=False,
    ))
    assert await k8s_adapter.ack_injects(["queue-a"]) == 1
