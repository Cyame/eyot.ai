"""DeployService — K8s-native deploy pipeline for Eyot Instances.

P11c replaces P7's in-process ``Instance.deploy`` DB transition with a
9-step K8s pipeline driven by ``kubernetes_asyncio``:

    1. ensure_namespace  2. configmap  3. env secret  4. pvc
    5. deployment  6. service  7. network policy  8. healthz watch
    9. update DeployRecord.status

The DB-side :class:`DeployRecord` row is created synchronously by
:func:`deploy_instance` so the caller can poll its state via the SSE
``/deploy-progress/{record_id}`` endpoint (P11c follow-up). The async
K8s pipeline runs as a fire-and-forget task via
``asyncio.create_task(execute_deploy_pipeline(ctx))``.
"""

from __future__ import annotations

import asyncio
import json
import logging
import os
from contextlib import asynccontextmanager
from dataclasses import asdict, dataclass, field
from typing import Final

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.db import get_session_factory
from app.models.deploy_record import DeployAction, DeployRecord, DeployStatus
from app.models.instance import Instance
from app.services.k8s.client_manager import k8s_manager
from app.services.k8s.event_bus import event_bus
from app.services.k8s.k8s_client import K8sClient
from app.services.k8s.resource_builder import (
    LABEL_INSTANCE_ID,
    build_configmap,
    build_deployment,
    build_env_secret,
    build_labels,
    build_network_policy,
    build_pvc,
    build_service,
)

logger = logging.getLogger(__name__)

DEPLOY_PIPELINE_TIMEOUT_SECONDS = 300  # healthz watch window (image start + ready)
DEPLOY_HEALTHZ_PATH = "/healthz"  # reserved; pipeline only checks ready_replicas
GATEWAY_CLUSTER_ID = "_gateway"  # sentinel; gateway client is the single API surface
_IMAGE_PULL_FAIL_REASONS: Final[frozenset[str]] = frozenset(
    {"ImagePullBackOff", "ErrImagePull"}
)

# v5.1 N2: pi engine pin — MUST stay in sync with
# `eyot-instance-host/package.json` `@earendil-works/pi-coding-agent` version.
ENGINE_VERSION: Final[str] = "0.83.0"

# v5.1 N2: the 5 builtin ancestors (镜像 1+5). Matches the 5 始祖 presets in
# `builtin_presets.py`; anything else falls back to `eyot-instance-base` (G9).
_INSTANCE_ANCESTOR_SLUGS: frozenset[str] = frozenset(
    {"fox", "beaver", "sparrow", "coyote", "lion"}
)

_TASK_REGISTRY: dict[str, asyncio.Task[None]] = {}


def _resolve_instance_image(
    preset_slug: str | None,
    image_version: str | None,
) -> str:
    """Resolve the full instance image reference (G9 / G10).

    - ``preset_slug ∈ 5 大始祖`` → ``{registry}/eyot-instance-{slug}:{version}``
    - 其余（自定义 preset）→ ``{registry}/eyot-instance-base:{version}``（G9 回退，
      不动态 build 薄层）
    - ``image_version`` 缺省/None → ``ENGINE_VERSION``（G10：弃用 ``"latest"``
      作为隐式默认；显式值优先）
    - registry 前缀取 env ``EYOT_INSTANCE_REGISTRY``（默认 ``localhost:5000``）；
      registry 为空串时不加前缀（兼容本地无 registry 构建）
    """
    version = image_version or ENGINE_VERSION
    slug = preset_slug if preset_slug in _INSTANCE_ANCESTOR_SLUGS else None
    image_name = f"eyot-instance-{slug}" if slug else "eyot-instance-base"
    registry = os.environ.get("EYOT_INSTANCE_REGISTRY", "localhost:5000").strip()
    if not registry:
        return f"{image_name}:{version}"
    return f"{registry}/{image_name}:{version}"


def register_deploy_task(deploy_id: str, task: asyncio.Task[None]) -> None:
    """Register a background deploy pipeline task for cancellation tracking."""
    _TASK_REGISTRY[deploy_id] = task


def _unregister_deploy_task(deploy_id: str) -> None:
    """Remove a deploy pipeline task from the cancellation registry."""
    _TASK_REGISTRY.pop(deploy_id, None)


def cancel_deploy_task(deploy_id: str) -> bool:
    """Cancel and remove a registered task. Returns True if cancelled."""
    task = _TASK_REGISTRY.pop(deploy_id, None)
    if task and not task.done():
        task.cancel()
        return True
    return False


def _load_deploy_config_snapshot(record: DeployRecord) -> dict[str, str | int | dict[str, str]]:
    """Parse config_snapshot JSONB column into a dictionary."""
    if not record.config_snapshot:
        return {}
    if isinstance(record.config_snapshot, dict):
        return record.config_snapshot
    return json.loads(record.config_snapshot)


def _dump_deploy_config_snapshot(snapshot: dict[str, object]) -> str:
    """Serialize a deploy context snapshot deterministically (redact secrets)."""
    from app.core.redaction import redact

    return json.dumps(redact(snapshot), default=str, sort_keys=True)


PROGRESS_STEP_NAMES: Final[list[str]] = [
    "ensure_namespace",
    "configmap",
    "secret",
    "pvc",
    "deployment",
    "service",
    "network_policy",
    "healthz_watch",
    "status_update",
]


def _extract_progress_step_names(record: DeployRecord) -> list[str] | None:
    """Parse step names from the JSON-encoded message field."""
    if not record.message:
        return None
    try:
        data = json.loads(record.message)
    except (json.JSONDecodeError, ValueError):
        return None
    return data.get("steps") if isinstance(data, dict) else None


def _set_progress_step_names(record: DeployRecord, step_names: list[str]) -> None:
    """Encode step names into the JSON-encoded message field."""
    current: dict[str, object] = {}
    if record.message:
        try:
            decoded = json.loads(record.message)
            if isinstance(decoded, dict):
                current = decoded
        except (json.JSONDecodeError, ValueError):
            pass
    current["steps"] = step_names
    record.message = json.dumps(current, default=str)


async def _run_post_ready_instance_steps(
    ctx: _DeployContext,
    deploy_record: DeployRecord,
) -> None:
    """Mark Instance running after the pod becomes ready."""
    del deploy_record
    from app.models.instance import InstanceStatus

    async with _locked_deploy(ctx) as (_, instance, _):
        instance.status = InstanceStatus.running.value
    logger.info(
        "deploy ready",
        extra={"deploy_id": ctx.record_id, "instance_id": ctx.instance_id},
    )


async def _build_agent_bundle(db: AsyncSession, instance_id: str) -> dict[str, str]:
    """Compose pi project files for ConfigMap → Host copies into ``/data/.pi``."""
    from app.core.overlay import resolve_instance_agent_config
    from app.core.prompt_compose import (
        compose_system_prompt_with_world_hub,
        pi_global_settings_json,
        pi_project_settings_json,
    )
    from app.models.entity import Entity
    from app.models.instance import Instance

    instance = await db.get(Instance, instance_id)
    if instance is None or instance.deleted_at is not None:
        return {}
    entity = await db.get(Entity, instance.entity_id)
    if entity is None or entity.deleted_at is not None:
        return {}

    frozen = (instance.runtime_config or {}).get("upgrade_snapshot")
    agent_config = frozen["agent_config"] if frozen else await resolve_instance_agent_config(db, entity)
    if not frozen and (instance.runtime_config or {}).get("gene_version_overrides"):
        from app.core.effective_config import apply_instance_gene_overrides
        agent_config = await apply_instance_gene_overrides(
            db, agent_config, instance.runtime_config["gene_version_overrides"])
    # Persist latest resolve onto instance for API consumers.
    runtime_config = dict(instance.runtime_config or {})
    runtime_config["agent_config"] = agent_config
    from app.core.config import settings

    if settings.EYOT_GENE_VERSIONS_ENABLED:
        from app.core.knowledge_spawn import build_knowledge_snapshot

        runtime_config["knowledge"] = (
            frozen["knowledge"] if frozen else await build_knowledge_snapshot(
                db, instance, entity, required=agent_config.get("required_knowledge", [])))
    instance.runtime_config = runtime_config

    system_md = await compose_system_prompt_with_world_hub(
        db, instance_id=instance_id, agent_config=agent_config
    )
    entity_name = agent_config.get("entity_name") or entity.slug
    agents_md = (
        f"# {entity_name}\n\n"
        f"眷族身份。能力与基因以眷族配置为准；神职仅为静态运行形式模板。\n"
    )
    asset_files = {}
    if settings.EYOT_GENE_VERSIONS_ENABLED:
        import json

        from app.core.asset_contract import validate_assets
        from app.core.gene_versions import content_hash

        bundle = validate_assets(agent_config.get("default_capabilities", []))
        snapshot_hash = content_hash({"agent_config": agent_config, "knowledge": runtime_config["knowledge"],
                                     "assets": bundle["content_hash"]})
        bundle["configuration_hash"] = snapshot_hash
        # Prompt composition can autoflush the first snapshot assignment above.
        # Replace the JSON value instead of mutating that already-persisted dict.
        runtime_config = dict(runtime_config)
        runtime_config["desired_hash"] = snapshot_hash
        runtime_config["asset_hash"] = bundle["content_hash"]
        runtime_config["configuration_status"] = "pending"
        instance.runtime_config = runtime_config
        asset_files["assets.json"] = json.dumps(bundle, ensure_ascii=False)
        asset_files["knowledge.json"] = json.dumps(runtime_config["knowledge"]["documents"], ensure_ascii=False)
    return {
        **asset_files,
        "SYSTEM.md": system_md,
        "AGENTS.md": agents_md,
        "settings.json": pi_project_settings_json(),
        "global-settings.json": pi_global_settings_json(),
    }


async def _restore_agent_bundle_with_retry(
    ctx: _DeployContext,
    max_retries: int = 3,
) -> bool:
    """Agent bundle is delivered via ConfigMap; Host materializes on boot."""
    del max_retries
    ok = bool(ctx.agent_bundle.get("SYSTEM.md"))
    if not ok:
        logger.warning(
            "agent bundle empty instance_id=%s",
            ctx.instance_id,
        )
    return ok


async def _detect_image_pull_failure(client: K8sClient, ctx: _DeployContext) -> str | None:
    """Return a fail message if any instance pod is stuck pulling its image."""
    pods = await client.list_pods(
        ctx.namespace,
        label_selector=f"{LABEL_INSTANCE_ID}={ctx.instance_id}",
    )
    for pod in pods:
        for container in pod.get("containers") or []:
            reason = container.get("waiting_reason")
            if reason in _IMAGE_PULL_FAIL_REASONS:
                pod_name = pod.get("name") or "unknown"
                container_name = container.get("name") or "container"
                return f"image pull failed ({reason}) on pod {pod_name}/{container_name}"
    return None


def _k8s_resource_name(instance_id: str) -> str:
    """DNS-1123 name for Deployment/Service (not workspace_path — that has dots/slashes)."""
    compact = instance_id.replace("-", "").lower()
    return f"inst-{compact[:20]}"


def _namespace_for(instance_id: str) -> str:
    """Per-instance namespace: ``eyot-inst-{idprefix}``."""
    compact = instance_id.replace("-", "").lower()
    return f"eyot-inst-{compact[:20]}"


def _instance_pod_env(instance_id: str, proxy_token: str, extra: dict[str, str]) -> dict[str, str]:
    """Env injected into every instance pod (API reachability + identity + pi)."""
    api_url = os.environ.get(
        "EYOT_API_URL",
        "http://eyot-backend.eyot.svc.cluster.local:4510",
    )
    from app.core.errors import ValidationError

    reserved = {"HTTP_PROXY", "HTTPS_PROXY", "ALL_PROXY", "NO_PROXY", "NODE_TLS_REJECT_UNAUTHORIZED"}
    provider_keys = {"OPENAI_API_KEY", "OPENAI_BASE_URL", "ANTHROPIC_API_KEY", "ANTHROPIC_BASE_URL",
                     "GOOGLE_API_KEY", "GEMINI_API_KEY", "DEEPSEEK_API_KEY"}
    if any(k.upper().startswith(("EYOT_", "PI_")) or k.upper() in reserved | provider_keys for k in extra):
        raise ValidationError(
            "instance.env_reserved", "errors.instance.env_reserved",
            "Runtime identity and provider environment is managed by the platform",
        )
    tunnel_url = os.environ.get("EYOT_TUNNEL_URL", "")
    env = {
        **extra,
        "EYOT_PROXY_TOKEN": proxy_token,
        "EYOT_INSTANCE_ID": instance_id,
        "EYOT_POD_MODE": "true",
        "EYOT_API_URL": api_url,
        "EYOT_WORKSPACE_PATH": "/data",
    }
    if tunnel_url:
        env["EYOT_TUNNEL_URL"] = tunnel_url
    return env


async def _knowledge_env_for_instance(
    db: AsyncSession, instance_id: str
) -> dict[str, str]:
    """Splice ``runtime_config["knowledge"]["env"]`` as ``KNOWLEDGE_<SLUG>`` vars."""
    from app.core.knowledge import knowledge_slug_to_env_key

    instance = await db.get(Instance, instance_id)
    if instance is None or not isinstance(instance.runtime_config, dict):
        return {}
    knowledge = instance.runtime_config.get("knowledge")
    if not isinstance(knowledge, dict):
        return {}
    env = knowledge.get("env")
    if not isinstance(env, dict):
        return {}
    return {
        knowledge_slug_to_env_key(slug): value
        for slug, value in env.items()
        if isinstance(value, str)
    }


async def _instance_pod_env_async(
    db: AsyncSession,
    instance_id: str,
    proxy_token: str,
    extra: dict[str, str] | None = None,
) -> dict[str, str]:
    """Like ``_instance_pod_env`` plus resolved pi env + knowledge env vars."""
    from app.services.llm.instance_pi_env import resolve_pi_env_for_instance

    base = _instance_pod_env(instance_id, proxy_token, extra or {})
    pi_env = await resolve_pi_env_for_instance(db, instance_id)
    knowledge_env = await _knowledge_env_for_instance(db, instance_id)
    from app.core.config import settings

    if settings.EYOT_GENE_VERSIONS_ENABLED:
        import json

        from app.core.knowledge_credentials import decrypt_knowledge

        instance = await db.get(Instance, instance_id)
        payload = (instance.runtime_config or {}).get("knowledge", {}).get("credential_payload", {})
        credentials = {key: decrypt_knowledge(value) for key, value in payload.items()}
        base["EYOT_CAPABILITY_CREDENTIALS"] = json.dumps(credentials)
    # Platform identity and effective provider configuration cannot be overridden.
    return {**knowledge_env, **base, **pi_env}


# ---------------------------------------------------------------------------
# Data classes
# ---------------------------------------------------------------------------


@dataclass
class _DeployContext:
    """Bundle of values threaded through the deploy pipeline."""

    record_id: str
    instance_id: str
    cluster_id: str
    name: str
    namespace: str
    image_version: str
    replicas: int
    cpu_request: str
    cpu_limit: str
    mem_request: str
    mem_limit: str
    storage_size: str
    env_vars: dict[str, str] = field(repr=False)
    proxy_token: str = field(repr=False)
    workspace_id: str = ""
    agent_bundle: dict[str, str] = field(default_factory=dict)
    preset_slug: str | None = None


@dataclass
class PrecheckResult:
    """Outcome of a pre-deploy invariant check."""

    ok: bool
    reason: str | None = None


# ---------------------------------------------------------------------------
# Pre-deploy check
# ---------------------------------------------------------------------------


async def _next_deploy_revision(db: AsyncSession, instance_id: str) -> int:
    """Next monotonic revision for an instance among active DeployRecords."""
    result = await db.execute(
        select(DeployRecord.revision)
        .where(
            DeployRecord.instance_id == instance_id,
            DeployRecord.deleted_at.is_(None),
        )
        .order_by(DeployRecord.revision.desc())
        .limit(1)
    )
    current = result.scalar_one_or_none()
    return 1 if current is None else int(current) + 1


async def precheck(instance_name: str, db: AsyncSession) -> PrecheckResult:
    """Verify the instance ``name`` is unique among active rows.

    The Eyot :class:`Instance` table has no ``name`` column — the
    API-facing identifier is ``workspace_path`` (per P7). We treat
    ``instance_name`` as the requested ``workspace_path`` for precheck
    purposes; a real production deployment would key on the partial
    unique index ``uq_instances_workspace_path``.
    """
    result = await db.execute(
        select(Instance).where(
            Instance.workspace_path == instance_name,
            Instance.deleted_at.is_(None),
        )
    )
    if result.scalars().first() is not None:
        return PrecheckResult(ok=False, reason="instance name already exists")
    return PrecheckResult(ok=True)


# ---------------------------------------------------------------------------
# Synchronous record creation
# ---------------------------------------------------------------------------


async def deploy_instance(
    name: str,
    image_version: str,
    *,
    workspace_id: str,
    entity_id: str,
    cpu_request: str = "100m",
    cpu_limit: str = "500m",
    mem_request: str = "256Mi",
    mem_limit: str = "1Gi",
    storage_size: str = "1Gi",
    replicas: int = 1,
    env_vars: dict[str, str] | None = None,
    proxy_token: str = "",
    triggered_by: str | None = None,
    preset_slug: str | None = None,
    db: AsyncSession | None = None,
) -> tuple[str, _DeployContext]:
    """Create Instance + DeployRecord synchronously; return ``(record_id, ctx)``.

    Caller should follow up with::

        asyncio.create_task(execute_deploy_pipeline(ctx))

    so the actual K8s resource creation runs in the background.
    """
    env_vars = env_vars or {}

    if db is None:
        async with get_session_factory()() as session:
            return await deploy_instance(
                name, image_version,
                workspace_id=workspace_id, entity_id=entity_id,
                cpu_request=cpu_request, cpu_limit=cpu_limit,
                mem_request=mem_request, mem_limit=mem_limit,
                storage_size=storage_size, replicas=replicas,
                env_vars=env_vars, proxy_token=proxy_token,
                triggered_by=triggered_by, preset_slug=preset_slug,
                db=session,
            )

    from app.core.resource_scope import load_resource_scope
    from app.services.lifecycle import mutation_mutex
    scope = await load_resource_scope(db, "workspace", workspace_id)
    await mutation_mutex(db, scope.organization_id)
    await db.flush()
    db.expire_all()
    await load_resource_scope(db, "workspace", workspace_id)
    await load_resource_scope(db, "entity", entity_id)

    if preset_slug is None:
        from app.models.entity import Entity

        entity = await db.get(Entity, entity_id)
        preset_slug = entity.preset_slug if entity is not None else None

    from app.core.instance_identity import new_instance_token

    proxy_token = new_instance_token()
    instance = Instance(
        workspace_path=name,
        workspace_id=workspace_id,
        entity_id=entity_id,
        proxy_token=proxy_token,
    )
    db.add(instance)
    await db.flush()
    instance_id = instance.id

    record = DeployRecord(
        instance_id=instance_id,
        revision=1,
        action=DeployAction.deploy.value,
        status=DeployStatus.running.value,
        image_version=image_version,
        triggered_by=triggered_by,
    )
    db.add(record)
    await db.flush()
    record_id = record.id
    agent_bundle = await _build_agent_bundle(db, instance_id)
    ctx = _DeployContext(
        record_id=record_id,
        instance_id=instance_id,
        cluster_id=GATEWAY_CLUSTER_ID,
        name=_k8s_resource_name(instance_id),
        namespace=_namespace_for(instance_id),
        image_version=image_version,
        replicas=replicas,
        cpu_request=cpu_request,
        cpu_limit=cpu_limit,
        mem_request=mem_request,
        mem_limit=mem_limit,
        storage_size=storage_size,
        env_vars=await _instance_pod_env_async(db, instance_id, proxy_token, env_vars),
        proxy_token=proxy_token,
        workspace_id=workspace_id,
        agent_bundle=agent_bundle,
        preset_slug=preset_slug,
    )
    record.config_snapshot = _dump_deploy_config_snapshot(asdict(ctx))
    _set_progress_step_names(record, PROGRESS_STEP_NAMES)
    await db.commit()
    return record_id, ctx


async def deploy_existing_instance(
    instance_id: str,
    *,
    upgrade_id: str | None = None,
    image_version: str | None = None,
    cpu_request: str = "100m",
    cpu_limit: str = "500m",
    mem_request: str = "256Mi",
    mem_limit: str = "1Gi",
    storage_size: str = "1Gi",
    replicas: int = 1,
    env_vars: dict[str, str] | None = None,
    triggered_by: str | None = None,
    db: AsyncSession,
) -> tuple[str, _DeployContext]:
    """Create a DeployRecord for an *existing* Instance (PRD-v3.4.1).

    Unlike :func:`deploy_instance`, this does **not** INSERT another Instance row.
    """
    env_vars = env_vars or {}
    from app.services.lifecycle import assert_instance_live, assert_no_cleanup
    instance = await assert_instance_live(db, instance_id)
    await assert_no_cleanup(db, instance_id)

    from app.services.config_upgrades import consumer_gate, reject
    gate = await consumer_gate(db, instance_id)
    if gate and gate.upgrade_id != upgrade_id:
        raise reject("consumer_busy", "This deployment is reserved by a coordinated upgrade")
    image_version = image_version or ENGINE_VERSION
    from app.models.entity import Entity

    entity = await db.get(Entity, instance.entity_id)
    preset_slug = entity.preset_slug if entity is not None else None
    name = _k8s_resource_name(instance_id)
    from app.core.instance_identity import new_instance_token

    proxy_token = new_instance_token()
    instance.proxy_token = proxy_token
    revision = await _next_deploy_revision(db, instance_id)

    record = DeployRecord(
        instance_id=instance_id,
        revision=revision,
        action=DeployAction.deploy.value,
        status=DeployStatus.running.value,
        image_version=image_version,
        triggered_by=triggered_by,
    )
    db.add(record)
    await db.flush()
    record_id = record.id
    if upgrade_id:
        instance.runtime_config = {**(instance.runtime_config or {}), "upgrade_deploy_record": record_id,
                                   "upgrade_id": upgrade_id}
    agent_bundle = await _build_agent_bundle(db, instance_id)
    ctx = _DeployContext(
        record_id=record_id,
        instance_id=instance_id,
        cluster_id=GATEWAY_CLUSTER_ID,
        name=name,
        namespace=_namespace_for(instance_id),
        image_version=image_version,
        replicas=replicas,
        cpu_request=cpu_request,
        cpu_limit=cpu_limit,
        mem_request=mem_request,
        mem_limit=mem_limit,
        storage_size=storage_size,
        env_vars=await _instance_pod_env_async(db, instance_id, proxy_token, env_vars),
        proxy_token=proxy_token,
        workspace_id=instance.workspace_id or "",
        agent_bundle=agent_bundle,
        preset_slug=preset_slug,
    )
    record.config_snapshot = _dump_deploy_config_snapshot(asdict(ctx))
    _set_progress_step_names(record, PROGRESS_STEP_NAMES)
    await db.commit()
    from app.core.instance_identity import disconnect_instance

    await disconnect_instance(instance_id)
    return record_id, ctx


# ---------------------------------------------------------------------------
# Async K8s pipeline
# ---------------------------------------------------------------------------


class StaleDeployment(Exception):
    """The durable identity or deploy intent no longer authorizes effects."""


@asynccontextmanager
async def _locked_deploy(ctx):
    from app.models.lifecycle import RuntimeCleanup
    from app.services.lifecycle import ACTIVE_CLEANUPS
    async with get_session_factory()() as db:
        instance = await db.scalar(select(Instance).where(Instance.id == ctx.instance_id)
            .with_for_update().execution_options(populate_existing=True))
        record = await db.get(DeployRecord, ctx.record_id, populate_existing=True)
        cleanup = await db.scalar(select(RuntimeCleanup.id).where(RuntimeCleanup.instance_id == ctx.instance_id,
            RuntimeCleanup.status.in_(ACTIVE_CLEANUPS), RuntimeCleanup.deleted_at.is_(None)))
        if (instance is None or instance.deleted_at is not None or instance.status == "deleting"
                or instance.proxy_token != ctx.proxy_token or record is None or record.deleted_at is not None
                or record.status not in {"pending", "running"} or cleanup):
            raise StaleDeployment()
        yield db, instance, record
        await db.commit()


async def _guarded_deploy_call(ctx, effect, *args, **kwargs):
    # Hold the same Instance mutex used by deletion across every K8s mutation.
    # Deletion cannot snapshot resources until an in-flight creation finishes.
    async with _locked_deploy(ctx):
        return await effect(*args, **kwargs)


async def execute_deploy_pipeline(ctx: _DeployContext) -> None:
    """Run the 9-step K8s deploy pipeline; update DeployRecord on completion.

    Emits SSE ``deploy_progress`` events for each step.
    """
    register_deploy_task(ctx.record_id, asyncio.current_task())
    try:
        await _execute_deploy_pipeline(ctx)
    finally:
        _unregister_deploy_task(ctx.record_id)


async def _execute_deploy_pipeline(ctx: _DeployContext) -> None:
    """Run the implementation of the deploy pipeline."""
    api_client = await k8s_manager.get_gateway_client()
    client = K8sClient(api_client)
    labels = build_labels(ctx.instance_id, ctx.image_version)
    labels["app.kubernetes.io/name"] = ctx.name

    async def _publish(step: int, status: str, message: str = "") -> None:
        event_bus.publish(
            "deploy_progress",
            {
                "record_id": ctx.record_id,
                "instance_id": ctx.instance_id,
                "step": step,
                "status": status,
                "message": message,
            },
        )

    try:
        # 1. namespace
        await _publish(1, "running")
        await _guarded_deploy_call(ctx, client.ensure_namespace, ctx.namespace, extra_labels=labels)
        await _publish(1, "done")

        # 2. configmap (identity + agent bundle for Host → /data/.pi)
        await _publish(2, "running")
        cm_data = {
            "INSTANCE_ID": ctx.instance_id,
            "IMAGE_VERSION": ctx.image_version,
            **ctx.agent_bundle,
        }
        cm = build_configmap(
            f"{ctx.name}-config", ctx.namespace,
            data=cm_data,
            labels=labels,
        )
        await _guarded_deploy_call(ctx, client.apply,
            client.core.create_namespaced_config_map,
            client.core.patch_namespaced_config_map,
            ctx.namespace,
            f"{ctx.name}-config",
            cm,
        )
        await _publish(2, "done")

        # 3. per-instance environment Secret (fresh identity on each revision)
        await _publish(3, "running")
        secret = build_env_secret(
            f"{ctx.name}-env", ctx.namespace, env_vars=ctx.env_vars, labels=labels,
        )
        await _guarded_deploy_call(ctx, client.apply,
            client.core.create_namespaced_secret,
            client.core.patch_namespaced_secret,
            ctx.namespace,
            f"{ctx.name}-env",
            secret,
        )
        await _publish(3, "done")

        # 4. pvc
        await _publish(4, "running")
        pvc = build_pvc(f"{ctx.name}-data", ctx.namespace, storage_size=ctx.storage_size, labels=labels)
        await _guarded_deploy_call(ctx, client.create_or_skip,
                                  client.core.create_namespaced_persistent_volume_claim, ctx.namespace, pvc)
        await _publish(4, "done")

        # 5. deployment (create-or-patch so restart after stop restores replicas)
        await _publish(5, "running")
        shared_path = None
        if ctx.workspace_id:
            from app.core.dirs import shared_host_path

            shared_path = shared_host_path(ctx.workspace_id)
        dep = build_deployment(
            ctx.name, ctx.namespace,
            image=_resolve_instance_image(ctx.preset_slug, ctx.image_version),
            replicas=ctx.replicas, labels=labels,
            configmap_name=f"{ctx.name}-config", secret_name=f"{ctx.name}-env",
            pvc_name=f"{ctx.name}-data",
            shared_host_path=shared_path,
            cpu_request=ctx.cpu_request, cpu_limit=ctx.cpu_limit,
            mem_request=ctx.mem_request, mem_limit=ctx.mem_limit, port=8080,
        )
        await _guarded_deploy_call(ctx, client.apply,
            client.apps.create_namespaced_deployment,
            client.apps.patch_namespaced_deployment,
            ctx.namespace,
            ctx.name,
            dep,
        )
        # Belt-and-suspenders: stop→redeploy must leave desired replicas intact
        # even if an older Deployment object was only partially patched.
        await _guarded_deploy_call(ctx, client.scale_deployment, ctx.namespace, ctx.name, ctx.replicas)
        await _publish(5, "done")

        # 6. service
        await _publish(6, "running")
        svc = build_service(
            ctx.name, ctx.namespace, port=80, target_port=8080, labels=labels
        )
        await _guarded_deploy_call(ctx, client.create_or_skip,
            client.core.create_namespaced_service, ctx.namespace, svc
        )
        await _publish(6, "done")

        # 7. network policy
        await _publish(7, "running")
        np = build_network_policy(
            f"{ctx.name}-np",
            ctx.namespace,
            pod_labels=labels,
            ingress_from_pod_labels={"app.kubernetes.io/managed-by": "eyot"},
        )
        await _guarded_deploy_call(ctx, client.create_or_skip,
            client.networking.create_namespaced_network_policy, ctx.namespace, np
        )
        await _publish(7, "done")

        # 8. healthz watch — poll ready_replicas until replicas are ready
        await _publish(8, "running")
        ready = False
        for _ in range(DEPLOY_PIPELINE_TIMEOUT_SECONDS):
            status = await client.get_deployment_status(ctx.namespace, ctx.name)
            if status["ready_replicas"] >= ctx.replicas:
                ready = True
                break
            pull_error = await _detect_image_pull_failure(client, ctx)
            if pull_error is not None:
                raise RuntimeError(pull_error)
            await asyncio.sleep(1)
        if not ready:
            raise RuntimeError(
                f"deployment did not become ready within "
                f"{DEPLOY_PIPELINE_TIMEOUT_SECONDS}s"
            )
        await _publish(8, "done")
        async with get_session_factory()() as db:
            record = await db.get(DeployRecord, ctx.record_id)
            if record is not None:
                await _run_post_ready_instance_steps(ctx, record)

        # 9. mark success
        await _publish(9, "running")
        async with _locked_deploy(ctx) as (_, _, record):
            record.status = DeployStatus.success.value
            _set_progress_step_names(record, PROGRESS_STEP_NAMES)
        await _publish(9, "done")

    except StaleDeployment:
        await _publish(0, "cancelled", "Deployment identity was revoked")
    except Exception as exc:  # noqa: BLE001
        logger.exception("Deploy pipeline failed record_id=%s", ctx.record_id)
        async with get_session_factory()() as db:
            instance = await db.scalar(select(Instance).where(Instance.id == ctx.instance_id)
                .with_for_update().execution_options(populate_existing=True))
            record = await db.get(DeployRecord, ctx.record_id, populate_existing=True)
            if (instance is not None and instance.deleted_at is None and instance.proxy_token == ctx.proxy_token
                    and record is not None and record.status in {"pending", "running"}):
                from app.services.lifecycle import request_cleanup
                instance.status = "failed"
                record.status, record.message = "failed", str(exc)[:500]
                # Coordinated upgrades retain failed migration evidence. Every
                # ordinary deploy failure uses the same durable storage policy.
                if not (instance.runtime_config or {}).get("upgrade_id"):
                    instance.proxy_token = None
                    await request_cleanup(db, instance, actor=record.triggered_by,
                        source_kind="deploy_failure", source_id=record.id,
                        operation_key=f"deploy-failed:{record.id}")
                await db.commit()
        await _publish(0, "failed", message=str(exc)[:500])
    finally:
        await _restore_agent_bundle_with_retry(ctx)


# ---------------------------------------------------------------------------
# Cancel / teardown
# ---------------------------------------------------------------------------


async def cancel_deploy(record_id: str) -> str:
    """Persist cancellation and revocation before any runtime removal."""
    from app.services.lifecycle import finish_revocation, request_cleanup
    async with get_session_factory()() as db:
        record = await db.get(DeployRecord, record_id)
        if record is None:
            return ""
        instance = await db.scalar(select(Instance).where(Instance.id == record.instance_id)
            .with_for_update().execution_options(populate_existing=True))
        await db.refresh(record)
        if instance is None or record.status not in {"pending", "running"}:
            return _namespace_for(record.instance_id)
        record.status, record.finished_at = "cancelled", record.updated_at
        instance.proxy_token = None
        if instance.deleted_at is None:
            instance.status = "failed"
        cleanup = await request_cleanup(db, instance, actor=record.triggered_by, source_kind="deploy_cancel",
            source_id=record.id, operation_key=f"deploy-cancel:{record.id}")
        await finish_revocation(db, [cleanup])
        return _namespace_for(instance.id)


async def scale_instance_runtime(instance_id: str, replicas: int) -> None:
    """Scale only a live Instance under the same mutex used by deletion."""
    from app.services.lifecycle import assert_instance_live, assert_no_cleanup
    async with get_session_factory()() as db:
        await assert_instance_live(db, instance_id)
        await assert_no_cleanup(db, instance_id)
        client = K8sClient(await k8s_manager.get_gateway_client())
        await client.scale_deployment(_namespace_for(instance_id), _k8s_resource_name(instance_id), replicas)


async def teardown_instance_namespace(instance_id: str) -> None:
    """Compatibility call name: enqueue runtime cleanup, retaining namespace/PVC."""
    from app.services.lifecycle import finish_revocation, request_cleanup
    async with get_session_factory()() as db:
        instance = await db.scalar(select(Instance).where(Instance.id == instance_id)
            .with_for_update().execution_options(populate_existing=True))
        if instance is None:
            return
        instance.proxy_token = None
        cleanup = await request_cleanup(db, instance)
        await finish_revocation(db, [cleanup])
