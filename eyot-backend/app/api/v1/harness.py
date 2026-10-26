"""P8 harness control command endpoints.

Hosts the 5 P8 action endpoints that drive the agent loop state machine:

- ``POST /instances/{id}/interrupt`` — kill signal + mark interrupted
- ``POST /instances/{id}/pause`` — mark paused
- ``POST /instances/{id}/resume`` — mark running + start runtime task
- ``GET /instances/{id}/status`` — merged DB + in-memory metrics
- ``POST /instances/{id}/snapshot`` — capture & validate boulder snapshot

URL prefix is ``/instances`` (same as :mod:`app.api.v1.instances`) so the
existing client paths stay stable. The router is registered separately
in :mod:`app.api.v1.router` so the endpoints live in a module under the
250 LOC ceiling.
"""

from __future__ import annotations

from fastapi import APIRouter, Header
from fastapi.encoders import jsonable_encoder
from fastapi.responses import JSONResponse

from app.agent_runtime import start_runtime_for
from app.api.deps import DB, CurrentUserDep, XOrgIdHeader
from app.core.config import settings
from app.core.errors import NotFoundError
from app.core.harness_supervisor import supervisor
from app.core.openapi import add_error_responses
from app.core.permissions import require_workspace_permission
from app.models.instance import Instance
from app.models.loop_state import InstanceLoopState
from app.schemas.loop_state import BoulderSnapshotOut, InstanceLoopStateOut

router = APIRouter(prefix="/instances", tags=["Instances"])
add_error_responses(router)


async def _request(db, instance_id, action, user_id, key):
    from app.services.runtime_controls import control_payload, request_control

    row = await request_control(db, instance_id, action, requested_by=user_id, idempotency_key=key)
    await db.commit()
    return JSONResponse(jsonable_encoder(control_payload(row)), status_code=202)


async def _get_instance_or_404(instance_id: str, db) -> Instance:
    """Fetch an active instance or raise the standard not-found error."""
    instance = await db.get(Instance, instance_id)
    if instance is None or instance.deleted_at is not None:
        raise NotFoundError(
            "instance.not_found",
            "errors.instance.not_found",
            f"Instance '{instance_id}' not found",
        )
    return instance


def _to_status_payload(state: InstanceLoopState) -> dict:
    """Merge DB loop state with in-memory supervisor metrics."""
    metrics = supervisor.get_loop_status(state.instance_id)
    return {
        "instance_id": state.instance_id,
        "loop_status": state.loop_status,
        "continuation_count": metrics["continuation_count"],
        "total_token_estimate": metrics["token_estimate"],
        "last_checkpoint_at": metrics["last_checkpoint_at"],
        "breaker_config": {
            "max_continuations": state.max_continuations,
            "max_wall_clock_seconds": state.max_wall_clock_seconds,
            "max_token_estimate": state.max_token_estimate,
            "idle_timeout_seconds": state.idle_timeout_seconds,
        },
    }


async def _ensure_loop_state(instance_id: str, db) -> InstanceLoopState:
    """Lazy-create an active loop state when an instance has no row."""
    from sqlalchemy import select  # local import keeps top-level tight

    result = await db.execute(
        select(InstanceLoopState).where(
            InstanceLoopState.instance_id == instance_id,
            InstanceLoopState.deleted_at.is_(None),
        )
    )
    state = result.scalars().first()
    if state is not None:
        return state
    state = InstanceLoopState(instance_id=instance_id)
    db.add(state)
    await db.flush()
    return state


@router.post("/{instance_id}/interrupt", response_model=InstanceLoopStateOut)
async def interrupt_instance(
    instance_id: str,
    db: DB,
    current_user: CurrentUserDep,
    x_organization_id: XOrgIdHeader = None,
    idempotency_key: str | None = Header(default=None, max_length=64),
) -> InstanceLoopStateOut:
    """Send a kill signal to the agent loop and mark it interrupted."""
    instance = await _get_instance_or_404(instance_id, db)
    await require_workspace_permission(
        db,
        current_user.user_id,
        instance.workspace_id,
        "can_edit_workspace",
        x_organization_id=x_organization_id,
    )
    if settings.EYOT_RUNTIME_V2_ENABLED:
        return await _request(db, instance_id, "interrupt", current_user.user_id, idempotency_key)
    state = await supervisor.handle_interrupt(instance_id, db)
    await db.commit()
    await db.refresh(state)
    return InstanceLoopStateOut.model_validate(_to_status_payload(state))


@router.post("/{instance_id}/pause", response_model=InstanceLoopStateOut)
async def pause_instance(
    instance_id: str,
    db: DB,
    current_user: CurrentUserDep,
    x_organization_id: XOrgIdHeader = None,
    idempotency_key: str | None = Header(default=None, max_length=64),
) -> InstanceLoopStateOut:
    """Pause the agent loop and mark its loop state paused."""
    instance = await _get_instance_or_404(instance_id, db)
    await require_workspace_permission(
        db,
        current_user.user_id,
        instance.workspace_id,
        "can_edit_workspace",
        x_organization_id=x_organization_id,
    )
    if settings.EYOT_RUNTIME_V2_ENABLED:
        return await _request(db, instance_id, "pause", current_user.user_id, idempotency_key)
    state = await supervisor.handle_pause(instance_id, db)
    await db.commit()
    await db.refresh(state)
    return InstanceLoopStateOut.model_validate(_to_status_payload(state))


@router.post("/{instance_id}/resume", response_model=InstanceLoopStateOut)
async def resume_instance(
    instance_id: str,
    db: DB,
    current_user: CurrentUserDep,
    x_organization_id: XOrgIdHeader = None,
    idempotency_key: str | None = Header(default=None, max_length=64),
) -> InstanceLoopStateOut:
    """Resume the agent loop and ensure its runtime task is started."""
    instance = await _get_instance_or_404(instance_id, db)
    await require_workspace_permission(
        db,
        current_user.user_id,
        instance.workspace_id,
        "can_edit_workspace",
        x_organization_id=x_organization_id,
    )
    if settings.EYOT_RUNTIME_V2_ENABLED:
        return await _request(db, instance_id, "resume", current_user.user_id, idempotency_key)
    state = await supervisor.handle_resume(instance_id, db)
    await db.commit()
    await db.refresh(state)
    await start_runtime_for(instance_id)
    return InstanceLoopStateOut.model_validate(_to_status_payload(state))


@router.get("/{instance_id}/status", response_model=InstanceLoopStateOut)
async def get_instance_status(
    instance_id: str,
    db: DB,
    current_user: CurrentUserDep,
    x_organization_id: XOrgIdHeader = None,
) -> InstanceLoopStateOut:
    """Return the persisted loop state merged with live supervisor metrics."""
    instance = await _get_instance_or_404(instance_id, db)
    await require_workspace_permission(
        db,
        current_user.user_id,
        instance.workspace_id,
        "can_edit_workspace",
        x_organization_id=x_organization_id,
    )
    state = await _ensure_loop_state(instance_id, db)
    if settings.EYOT_RUNTIME_V2_ENABLED:
        from app.services.execution_store import active_execution, utcnow
        from app.services.tunnel.tunnel_hub import tunnel_hub

        run = await active_execution(db, instance_id)
        stale = not state.observed_at or (utcnow() - state.observed_at).total_seconds() > 15
        payload = _to_status_payload(state)
        payload.update(continuation_count=run.continuation_count if run else state.continuation_count,
                       total_token_estimate=run.token_total if run else None,
                       last_checkpoint_at=state.last_checkpoint_at, host_connected=tunnel_hub.is_connected(instance_id),
                       runtime_ready=state.runtime_ready and not stale, observed_at=state.observed_at, stale=stale,
                       active_execution_id=run.id if run else None, execution_status=run.status if run else None,
                       usage_kind=run.usage_kind if run else "unknown", breaker_reason=state.breaker_reason)
        return InstanceLoopStateOut.model_validate(payload)
    return InstanceLoopStateOut.model_validate(_to_status_payload(state))


@router.post("/{instance_id}/snapshot", response_model=BoulderSnapshotOut)
async def snapshot_instance(
    instance_id: str,
    db: DB,
    current_user: CurrentUserDep,
    x_organization_id: XOrgIdHeader = None,
    idempotency_key: str | None = Header(default=None, max_length=64),
) -> BoulderSnapshotOut:
    """Capture and validate the current Boulder snapshot."""
    instance = await _get_instance_or_404(instance_id, db)
    await require_workspace_permission(
        db,
        current_user.user_id,
        instance.workspace_id,
        "can_edit_workspace",
        x_organization_id=x_organization_id,
    )
    if settings.EYOT_RUNTIME_V2_ENABLED:
        return await _request(db, instance_id, "snapshot", current_user.user_id, idempotency_key)
    snapshot, continuation_count, captured_at = await supervisor.capture_snapshot(
        instance_id, db
    )
    return BoulderSnapshotOut(
        boulder_snapshot=snapshot,
        continuation_count=continuation_count,
        captured_at=captured_at,
    )


@router.get("/{instance_id}/control-requests/{request_id}")
async def get_control_request(instance_id: str, request_id: str, db: DB, current_user: CurrentUserDep,
                              x_organization_id: XOrgIdHeader = None):
    from app.models.execution import RuntimeControlRequest
    from app.services.runtime_controls import control_payload

    instance = await _get_instance_or_404(instance_id, db)
    await require_workspace_permission(db, current_user.user_id, instance.workspace_id, "can_edit_workspace",
                                       x_organization_id=x_organization_id)
    row = await db.get(RuntimeControlRequest, request_id)
    if not row or row.deleted_at or row.instance_id != instance_id:
        raise NotFoundError("runtime.control_unknown", "errors.runtime.control_unknown", "Control not found")
    return control_payload(row)
