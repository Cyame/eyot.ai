"""Durable cleanup reconciliation; row locks survive no process restart."""

import asyncio
import logging
import os
from datetime import datetime, timedelta, timezone
from uuid import uuid4

from sqlalchemy import select, update
from sqlalchemy.dialects.postgresql import insert

from app.core.db import get_session_factory
from app.models.instance import Instance
from app.models.lifecycle import RuntimeCleanup, RuntimeOrphan
from app.services.k8s.client_manager import k8s_manager
from app.services.runtime_reclaimer import CleanupBlocked, RuntimeReclaimer

logger = logging.getLogger(__name__)


def now():
    return datetime.now(timezone.utc)


async def reconcile_cleanup(identifier, reclaimer=None, factory=None):
    factory = factory or get_session_factory()
    # Persist attempt and deadline before touching the cluster. A process
    # restart releases the row lock; another coordinator continues this intent.
    async with factory() as db:
        row = await db.scalar(select(RuntimeCleanup).where(RuntimeCleanup.id == identifier,
            RuntimeCleanup.status.in_(["pending", "running"]), RuntimeCleanup.deleted_at.is_(None))
            .with_for_update(skip_locked=True))
        if row is None:
            return
        if row.status == "pending":
            row.status, row.attempt = "running", row.attempt + 1
            row.lease_owner, row.lease_until = str(uuid4()), now() + timedelta(minutes=10)
            row.error_code = None
        await db.commit()
    async with factory() as db:
        row = await db.scalar(select(RuntimeCleanup).where(RuntimeCleanup.id == identifier,
            RuntimeCleanup.status == "running").with_for_update(skip_locked=True))
        if row is None:
            return
        try:
            reclaimer = reclaimer or RuntimeReclaimer(await k8s_manager.get_gateway_client())
            if row.resources is None:
                row.resources = await reclaimer.snapshot(row.instance_id)
                await db.commit()  # inventory must survive a crash during deletion
                row = await db.scalar(select(RuntimeCleanup).where(RuntimeCleanup.id == identifier,
                    RuntimeCleanup.status == "running").with_for_update(skip_locked=True)
                    .execution_options(populate_existing=True))
                if row is None:
                    return
            complete = await reclaimer.step(row.instance_id, row.resources)
            if complete:
                row.status, row.stopped_confirmed, row.completed_at = "completed", True, now()
                row.lease_until = None
                from app.models.execution import ACTIVE_EXECUTION_STATUSES, InstanceExecution
                from app.models.loop_state import InstanceLoopState
                # These are retained historical rows, including soft-deleted
                # executions. Actual cessation is recorded only after K8s proof.
                await db.execute(update(InstanceExecution).where(InstanceExecution.instance_id == row.instance_id,
                    InstanceExecution.status.in_(ACTIVE_EXECUTION_STATUSES)).values(
                        status="interrupted", error_code="lifecycle.runtime_removed", ended_at=now()))
                states = await db.scalars(select(InstanceLoopState).where(
                    InstanceLoopState.instance_id == row.instance_id))
                for state in states:
                    state.runtime_ready, state.owner_expires_at = False, now()
                    state.loop_status = "interrupted"
                    state.runtime_support = {**(state.runtime_support or {}), "stopped": True}
            elif row.lease_until and now() >= row.lease_until:
                row.status, row.error_code = "blocked", "cleanup.stop_unconfirmed"
        except CleanupBlocked as exc:
            row.status, row.error_code = "blocked", exc.code
        except Exception:
            logger.exception("Runtime cleanup failed id=%s", identifier)
            row.status, row.error_code = "failed", "cleanup.k8s_unavailable"
        await db.commit()


async def scan_orphans(factory=None, reclaimer=None):
    """Read-only cluster observation. Never adopts or deletes unknown resources."""
    factory = factory or get_session_factory()
    reclaimer = reclaimer or RuntimeReclaimer(await k8s_manager.get_gateway_client())
    namespaces = await reclaimer.core.list_namespace(_request_timeout=15)
    findings = []
    async with factory() as db:
        for namespace in namespaces.items:
            if not namespace.metadata.name.startswith("eyot-inst-"):
                continue
            iid = (namespace.metadata.labels or {}).get("eyot/instance-id")
            instance = await db.get(Instance, iid) if iid else None
            classification = None
            from app.services.deploy_service import _namespace_for
            if (not iid or not reclaimer.owned(namespace, iid)
                    or namespace.metadata.name != _namespace_for(iid)):
                classification = "ownership_conflict"
            elif instance is None:
                classification = "missing_identity"
            else:
                cleanup = await db.scalar(select(RuntimeCleanup).where(RuntimeCleanup.instance_id == iid,
                    RuntimeCleanup.deleted_at.is_(None)).order_by(RuntimeCleanup.created_at.desc()).limit(1))
                if instance.deleted_at and cleanup is None:
                    classification = "deleted_without_cleanup"
                elif instance.deleted_at and cleanup and cleanup.status == "completed":
                    try:
                        resources = await reclaimer.current(iid)
                        classification = "unexpected_runtime" if resources else "retained_storage"
                    except CleanupBlocked:
                        classification = "ownership_conflict"
            if classification:
                values = {"namespace_name": namespace.metadata.name, "namespace_uid": str(namespace.metadata.uid),
                          "instance_id": iid, "classification": classification, "observed_at": now(), "resolved": False}
                statement = insert(RuntimeOrphan).values(**values).on_conflict_do_update(
                    index_elements=[RuntimeOrphan.namespace_name, RuntimeOrphan.namespace_uid],
                    index_where=RuntimeOrphan.deleted_at.is_(None), set_=values)
                await db.execute(statement)
                findings.append((values["namespace_name"], values["namespace_uid"]))
        old = list(await db.scalars(select(RuntimeOrphan).where(RuntimeOrphan.deleted_at.is_(None))))
        for row in old:
            if (row.namespace_name, row.namespace_uid) not in findings:
                row.resolved, row.observed_at = True, now()
        await db.commit()
    return len(findings)


async def run_lifecycle_coordinator():
    scans = 0
    while True:
        try:
            async with get_session_factory()() as db:
                ids = list(await db.scalars(select(RuntimeCleanup.id).where(
                    RuntimeCleanup.status.in_(["pending", "running"]), RuntimeCleanup.deleted_at.is_(None))
                    .order_by(RuntimeCleanup.created_at).limit(50)))
            for identifier in ids:
                await reconcile_cleanup(identifier)
            if scans % 30 == 0 and os.environ.get("EYOT_K8S_DISABLED", "").lower() != "true":
                await scan_orphans()
        except asyncio.CancelledError:
            raise
        except Exception:
            logger.exception("Lifecycle reconciliation will retry")
        scans += 1
        await asyncio.sleep(2)
