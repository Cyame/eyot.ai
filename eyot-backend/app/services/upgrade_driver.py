"""Idempotent Kubernetes upgrade effects; all old Pods stop before filesystem jobs."""
from copy import deepcopy

from kubernetes_asyncio import client as k8s
from sqlalchemy import select

from app.models.config_upgrade import ConfigUpgrade
from app.models.instance import Instance
from app.services.config_upgrades import advance, reject
from app.services.deploy_service import _k8s_resource_name, _namespace_for, k8s_manager
from app.services.k8s.k8s_client import K8sClient


class UpgradeDriver:
    def __init__(self, db, api):
        self.db, self.api = db, api
        self.client = K8sClient(api)
        self.batch = k8s.BatchV1Api(api)

    async def stop(self, iid):
        ns, name = _namespace_for(iid), _k8s_resource_name(iid)
        try:
            await self.client.scale_deployment(ns, name, 0)
            pods = await self.client.core.list_namespaced_pod(ns, label_selector=f"app.kubernetes.io/name={name}")
            # A terminating pod may still have processes; wait for actual disappearance.
            if pods.items:
                return False
        except k8s.ApiException as exc:
            if exc.status != 404:
                raise
        from app.core.instance_identity import disconnect_instance
        from app.services.execution_store import lock_state, utcnow
        state = await lock_state(self.db, iid)
        state.runtime_ready = False
        state.owner_expires_at = utcnow()
        state.runtime_support = {**(state.runtime_support or {}), "stopped": True}
        await disconnect_instance(iid)
        return True

    async def job(self, row, iid, scope, steps, action):
        from app.core.gene_versions import content_hash
        ns, deployment_name = _namespace_for(iid), _k8s_resource_name(iid)
        deployment = await self.client.apps.read_namespaced_deployment(deployment_name, ns)
        volume_name = "shared" if scope == "shared" else "data"
        volume = next((v for v in deployment.spec.template.spec.volumes if v.name == volume_name), None)
        if volume is None:
            raise reject("volume_missing", "Declared migration volume is not mounted")
        key = content_hash({"instance": iid, "scope": scope})[:12]
        name = f"upgrade-{row.id[:8]}-{key}-{action}-{row.attempt}"
        from app.services.k8s.resource_builder import build_labels
        labels = {**build_labels(iid), "eyot-upgrade": name, "eyot-upgrade-id": row.id}
        try:
            job = await self.batch.read_namespaced_job(name, ns)
        except k8s.ApiException as exc:
            if exc.status != 404:
                raise
            import json
            previous = await self.client.core.list_namespaced_pod(ns, label_selector=f"eyot-upgrade-id={row.id}")
            if any(p.status.phase not in {"Succeeded", "Failed"} for p in previous.items):
                return False
            spec = {"id": f"{row.id}-{key}", "steps": steps, "action": action, "attempt": row.attempt}
            cm = k8s.V1ConfigMap(metadata=k8s.V1ObjectMeta(name=name, labels=labels),
                                 data={"spec.json": json.dumps(spec)})
            try:
                await self.client.core.create_namespaced_config_map(ns, cm)
            except k8s.ApiException as conflict:
                if conflict.status != 409:
                    raise
            policy = k8s.V1NetworkPolicy(metadata=k8s.V1ObjectMeta(name=name, labels=labels),
                spec=k8s.V1NetworkPolicySpec(
                pod_selector=k8s.V1LabelSelector(match_labels={"eyot-upgrade": name, "eyot-upgrade-id": row.id}),
                policy_types=["Ingress", "Egress"], ingress=[], egress=[]))
            try:
                await self.client.networking.create_namespaced_network_policy(ns, policy)
            except k8s.ApiException as conflict:
                if conflict.status != 409:
                    raise
            container = k8s.V1Container(name="migrate", image=deployment.spec.template.spec.containers[0].image,
                command=["node", "/app/dist/migration-runner.mjs"],
                image_pull_policy="Always",
                volume_mounts=[k8s.V1VolumeMount(name=volume_name, mount_path="/volume"),
                               k8s.V1VolumeMount(name="spec", mount_path="/migration", read_only=True)],
                resources=k8s.V1ResourceRequirements(requests={"cpu": "100m", "memory": "128Mi"},
                                                     limits={"cpu": "1", "memory": "512Mi"}),
                security_context=k8s.V1SecurityContext(allow_privilege_escalation=False,
                    capabilities=k8s.V1Capabilities(drop=["ALL"])))
            body = k8s.V1Job(metadata=k8s.V1ObjectMeta(name=name, labels=labels), spec=k8s.V1JobSpec(
                backoff_limit=0, active_deadline_seconds=600,
                template=k8s.V1PodTemplateSpec(
                    metadata=k8s.V1ObjectMeta(labels=labels),
                    spec=k8s.V1PodSpec(restart_policy="Never", automount_service_account_token=False,
                        containers=[container], volumes=[deepcopy(volume), k8s.V1Volume(name="spec",
                            config_map=k8s.V1ConfigMapVolumeSource(name=name))]))))
            await self.batch.create_namespaced_job(ns, body)
            return False
        if job.status.failed:
            raise reject("migration_failed", "Migration job failed; old data and job evidence are retained")
        return bool(job.status.succeeded)

    async def migrate(self, row):
        groups = {}
        seen_shared = set()
        for iid in row.plan["instances"]:
            instance = await self.db.get(Instance, iid)
            for scope in ("shared", "private"):
                if scope == "shared" and instance.workspace_id in seen_shared:
                    continue
                steps = [d for step in row.plan["steps"] for d in step.get("directories", []) if d["scope"] == scope]
                if steps:
                    groups[(iid, scope)] = steps
                if scope == "shared":
                    seen_shared.add(instance.workspace_id)
        # Never switch any directory before every volume has passed validation.
        for action in ("prepare", "commit"):
            for (iid, scope), steps in groups.items():
                if not await self.job(row, iid, scope, steps, action):
                    return False
        return True

    async def start(self, row):
        # Deployment pipeline is idempotent. Its accepted record is persisted so
        # coordinator restarts do not launch a competing pipeline.
        from app.models.deploy_record import DeployRecord
        from app.services.deploy_service import deploy_existing_instance, execute_deploy_pipeline
        for iid in row.plan["consumers"]:
            from app.services.lifecycle import assert_instance_live
            instance = await assert_instance_live(self.db, iid)
            progress = dict(row.progress)
            records = dict(progress.get("deployments", {}))
            runtime = instance.runtime_config or {}
            record_id = records.get(iid) or (
                runtime.get("upgrade_deploy_record") if runtime.get("upgrade_id") == row.id else None)
            if record_id:
                records[iid] = record_id
                record = await self.db.get(DeployRecord, record_id)
                if record and record.status == "failed":
                    # Retry is explicit; a new attempt may replace only this failed deployment.
                    if progress.get("attempt") == row.attempt:
                        raise reject("deployment_failed", "Upgrade deployment failed")
                elif record and record.status in {"pending", "running"}:
                    from app.services.deploy_service import (
                        _build_agent_bundle,
                        _DeployContext,
                        _instance_pod_env_async,
                        _load_deploy_config_snapshot,
                    )
                    values = _load_deploy_config_snapshot(record)
                    values["proxy_token"] = instance.proxy_token
                    values["env_vars"] = await _instance_pod_env_async(self.db, iid, instance.proxy_token, {})
                    values["agent_bundle"] = await _build_agent_bundle(self.db, iid)
                    await self.db.commit()
                    await execute_deploy_pipeline(_DeployContext(**values))
                    continue
                else:
                    continue
            instance = await self.db.get(Instance, iid)
            if iid in row.plan["snapshots"]:
                runtime = dict(instance.runtime_config or {})
                runtime["upgrade_snapshot"] = row.plan["snapshots"][iid]
                runtime["upgrade_id"] = row.id
                instance.runtime_config = runtime
            record_id, ctx = await deploy_existing_instance(
                iid, triggered_by=row.requested_by, db=self.db, upgrade_id=row.id)
            records[iid] = record_id
            row.progress = {**progress, "deployments": records, "attempt": row.attempt}
            await self.db.commit()
            # Pipeline itself stores step progress; it runs only after durable intent.
            await execute_deploy_pipeline(ctx)
        return True


async def reconcile_upgrades():
    from app.core.config import settings
    from app.core.db import get_session_factory
    if not settings.EYOT_GENE_VERSIONS_ENABLED:
        return
    api = await k8s_manager.get_gateway_client()
    async with get_session_factory()() as db:
        ids = list(await db.scalars(select(ConfigUpgrade.id).where(
            ConfigUpgrade.status == "running", ConfigUpgrade.deleted_at.is_(None))))
    for upgrade_id in ids:
        async with get_session_factory()() as db:
            # Advisory lock survives commits by the deployment service, and is
            # released with this dedicated connection; never held in a pool.
            from sqlalchemy import text
            async with db.bind.connect() as connection:
                key = int(upgrade_id.replace("-", "")[:15], 16)
                acquired = await connection.scalar(text("SELECT pg_try_advisory_lock(:key)"), {"key": key})
                if not acquired:
                    continue
                try:
                    row = await db.get(ConfigUpgrade, upgrade_id)
                    try:
                        await advance(db, row, UpgradeDriver(db, api))
                    except Exception as exc:
                        await db.rollback()
                        row = await db.get(ConfigUpgrade, upgrade_id)
                        row.status = "failed"
                        row.error_code = getattr(exc, "error_code", "upgrade.effect_failed")
                    await db.commit()
                finally:
                    await connection.execute(text("SELECT pg_advisory_unlock(:key)"), {"key": key})


async def run_upgrade_coordinator():
    import asyncio
    import logging
    while True:
        try:
            await reconcile_upgrades()
        except asyncio.CancelledError:
            raise
        except Exception:
            logging.getLogger(__name__).exception("Upgrade reconciliation will retry")
        await asyncio.sleep(2)
