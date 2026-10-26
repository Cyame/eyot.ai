"""Version negotiation, server-observed fencing and durable frame receipts."""

import logging
from uuid import UUID

from pydantic import ValidationError

from app.core.db import get_session_factory
from app.core.errors import EyotError
from app.schemas.runtime import OwnerClaim, RuntimeEventIn
from app.services.execution_store import claim_owner, conflict, lock_state
from app.services.runtime_events import ingest_event, ingest_output
from app.services.tunnel.protocol import TunnelMessage

logger = logging.getLogger(__name__)


async def pod_identity(instance_id: str, pod_name: str | None) -> dict:
    """Only API-server facts may prove that an old container has ended."""
    if not pod_name:
        return {}
    from app.services.deploy_service import _namespace_for
    from app.services.k8s.client_manager import k8s_manager
    from app.services.k8s.k8s_client import K8sClient

    try:
        client = K8sClient(await k8s_manager.get_gateway_client())
        pod = await client.core.read_namespaced_pod(pod_name, _namespace_for(instance_id))
        if (pod.metadata.labels or {}).get("eyot/instance-id") != instance_id:
            return {}
        containers = pod.status.container_statuses or []
        host = next((c for c in containers if c.name == "host"), containers[0] if containers else None)
        return {"pod_name": pod_name, "pod_uid": pod.metadata.uid,
                "container_id": host.container_id if host else None,
                "terminated": bool(host and host.state and host.state.terminated)}
    except Exception:
        logger.debug("Could not verify runtime container identity", exc_info=True)
        return {}


async def authenticate_runtime(db, instance_id: str, payload: dict) -> dict:
    claim = OwnerClaim.model_validate({k: payload[k] for k in
                                       ("owner_id", "contract_version", "support") if k in payload})
    state = await lock_state(db, instance_id)
    previous = dict(state.runtime_support or {})
    observed = await pod_identity(instance_id, payload.get("pod_name"))
    stopped = previous.get("stopped") is True
    if state.owner_id and state.owner_id != str(claim.owner_id) and previous.get("pod_name"):
        old = await pod_identity(instance_id, previous["pod_name"])
        stopped = stopped or bool(old and (old.get("terminated") or (
            old.get("container_id") and previous.get("container_id")
            and old["container_id"] != previous["container_id"])))
    state = await claim_owner(db, instance_id, str(claim.owner_id), claim.support, previous_owner_stopped=stopped)
    state.runtime_support = {**state.runtime_support, **observed}
    await db.commit()
    return {"instance_id": instance_id, "contract_version": 2, "owner_epoch": state.owner_epoch,
            "lease_expires_at": state.owner_expires_at.isoformat()}


async def receive_runtime(instance_id: str, message: TunnelMessage, epoch: int) -> dict:
    try:
        async with get_session_factory()() as db:
            if int(message.payload.get("owner_epoch", 0)) != epoch:
                raise conflict("owner_stale", "Frame does not belong to this connection")
            if message.type == "runtime.event":
                event = RuntimeEventIn.model_validate(message.payload)
                result = await ingest_event(db, instance_id, event)
            elif message.type in {"chat.response.chunk", "chat.response.activity"}:
                result = await ingest_output(db, instance_id, event_id=str(UUID(message.id)), owner_epoch=epoch,
                                             execution_id=str(UUID(message.payload["execution_id"])),
                                             kind=message.type, payload=message.payload)
            else:
                raise conflict("operation_unsupported", "Frame is unsupported by contract version 2")
            await db.commit()
            if result.get("terminal"):
                from app.models.instance import Instance
                from app.services.fornix_journal import refresh

                try:
                    instance = await db.get(Instance, instance_id)
                    await refresh(db, instance.workspace_id, instance_id=instance_id)
                except Exception:
                    await db.rollback()
                    logger.exception("Task-end file indexing will be reconciled instance_id=%s", instance_id)
            return {"ok": True, **result}
    except EyotError as exc:
        return {"ok": False, "event_id": message.payload.get("event_id", message.id),
                "error_code": exc.error_code, "message_key": exc.message_key, "message": exc.message}
    except (ValidationError, ValueError, KeyError, TypeError):
        return {"ok": False, "event_id": message.payload.get("event_id", message.id),
                "error_code": "runtime.frame_invalid", "message_key": "errors.runtime.frame_invalid"}
