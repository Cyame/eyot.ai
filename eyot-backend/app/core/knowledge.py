"""Knowledge resolve + system seed ensure (v4.2 D16/H1 + M9).

Resolve semantics for an instance:

1. **Scope chain**: instance → ``entity_id`` → ``Namespace.org_id`` (mirrors
   ``app.services.llm.instance_pi_env._load_org_for_instance``).
2. **Visibility**: ``system`` rows (all ownership NULL) are always visible;
   org / namespace / workspace rows are visible only when they belong to the
   instance's org / namespace / workspace.
3. **Binding filter**: rows bound to a *different* ``entity_id`` /
   ``instance_id`` are excluded; unbound (NULL) rows and rows bound to the
   instance's own entity / instance are included.
4. **Override priority** (D16): for a key present at several scopes,
   ``workspace > namespace > org > system``.
5. **Same-scope tie** (H1): most recent ``updated_at`` wins, then ``id``
   (uuid, deterministic) — the query is ordered ``updated_at DESC, id DESC``
   and the first candidate at the winning scope is picked.

The system seeds (:data:`SYSTEM_SEEDS`) are **standing conventions**, not
live topology dumps. ``eyot.collab.passage`` states the neighbor-only
messaging rule; ``eyot.hub.shared_work`` states Hub path prefixes. Moving
nodes or files does not rewrite these rows. They are ensured
idempotently at app startup (title/body refreshed for system scope).
"""

from __future__ import annotations

import logging
import re
from typing import Any

from sqlalchemy import and_, or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.entity import Entity
from app.models.instance import Instance
from app.models.knowledge import KnowledgeEntry
from app.models.organization import Namespace

logger = logging.getLogger(__name__)

#: Override priority — workspace wins over namespace over org over system (D16).
SCOPE_PRIORITY: dict[str, int] = {
    "workspace": 0,
    "namespace": 1,
    "org": 2,
    "system": 3,
}

#: System seed rows (scope=system, all ownership NULL) — plan §Seed.
SYSTEM_SEEDS: tuple[dict[str, str], ...] = (
    {
        "key": "eyot.collab.passage",
        "title": "近邻通道协作约束",
        "body": (
            "【公约，非拓扑快照】这条知识不会随兽道增删而改写。"
            "它只声明协作规则：化身只通过近邻兽道与直接相连的邻居交换情报；"
            "跨兽道的情报须经信号塔流转，禁止向非邻居直达。"
            "实际邻居集合以当前生境的 Passage 行准，不写在本条文里。"
        ),
    },
    {
        "key": "eyot.hub.shared_work",
        "title": "Hub 工作区约定",
        "body": (
            "【公约，非目录快照】这条知识不会随粮仓文件移动而改写。"
            "它只声明路径约定：信号塔里 shared 前缀是协作面（共享只读约定与产物）；"
            "work 前缀是当前后裔的私有临时区，跨后裔投递须显式复制到 shared。"
            "实际文件树以粮仓为准，不写在本条文里。"
        ),
    },
)


async def _scope_chain(db: AsyncSession, entity_id: str) -> tuple[str | None, str | None]:
    """Resolve ``(org_id, namespace_id)`` following entity → namespace."""
    entity = await db.get(Entity, entity_id)
    if entity is None or entity.deleted_at is not None:
        return None, None
    namespace = await db.get(Namespace, entity.namespace_id)
    if namespace is None or namespace.deleted_at is not None:
        return None, entity.namespace_id
    return namespace.org_id, entity.namespace_id


def _visibility_clause(
    org_id: str | None,
    ns_id: str | None,
    ws_id: str | None,
):
    """Rows visible to the instance's org / namespace / workspace chain."""
    if org_id is None:
        return KnowledgeEntry.scope == "system"
    return or_(
        KnowledgeEntry.scope == "system",
        and_(
            KnowledgeEntry.scope == "org",
            KnowledgeEntry.organization_id == org_id,
        ),
        and_(
            KnowledgeEntry.scope == "namespace",
            KnowledgeEntry.organization_id == org_id,
            KnowledgeEntry.namespace_id == ns_id,
        ),
        and_(
            KnowledgeEntry.scope == "workspace",
            KnowledgeEntry.organization_id == org_id,
            KnowledgeEntry.namespace_id == ns_id,
            KnowledgeEntry.workspace_id == ws_id,
        ),
    )


def entry_to_dict(entry: KnowledgeEntry) -> dict[str, Any]:
    """Serialize a resolved entry for the API response."""
    return {
        "id": entry.id,
        "key": entry.key,
        "title": entry.title,
        "body": entry.body,
        "scope": entry.scope,
        "dimension_id": entry.dimension_id,
        "organization_id": entry.organization_id,
        "namespace_id": entry.namespace_id,
        "workspace_id": entry.workspace_id,
        "updated_at": entry.updated_at.isoformat() if entry.updated_at else None,
    }


async def resolve_knowledge_winners(
    db: AsyncSession,
    *,
    entity_id: str,
    workspace_id: str | None,
    instance_id: str | None = None,
    keys: set[str] | None = None,
) -> list[KnowledgeEntry]:
    """Resolve the winning knowledge rows for one ``(entity, workspace)``.

    Shared core behind :func:`resolve_knowledge_for_instance` (existing
    instances) and the v4.9.3 spawn-time injection (pre-persist instances:
    *instance_id* is ``None`` so only unbound rows match the binding filter).
    Returns at most one row per key — the override winner (highest-priority
    scope, then most recent ``updated_at``, then ``id``).
    """
    org_id, ns_id = await _scope_chain(db, entity_id)

    stmt = (
        select(KnowledgeEntry)
        .where(
            KnowledgeEntry.deleted_at.is_(None),
            _visibility_clause(org_id, ns_id, workspace_id),
            or_(
                KnowledgeEntry.entity_id.is_(None),
                KnowledgeEntry.entity_id == entity_id,
            ),
            or_(
                KnowledgeEntry.instance_id.is_(None),
                KnowledgeEntry.instance_id == instance_id,
            ),
        )
        .order_by(
            KnowledgeEntry.updated_at.desc(),
            KnowledgeEntry.id.desc(),
        )
    )
    if keys:
        stmt = stmt.where(KnowledgeEntry.key.in_(sorted(keys)))
    result = await db.execute(stmt)
    rows = list(result.scalars().all())

    # Group per key; the query order (updated_at DESC, id DESC) makes the first
    # candidate at the winning scope the deterministic tie-break winner.
    groups: dict[str, list[KnowledgeEntry]] = {}
    for row in rows:
        groups.setdefault(row.key, []).append(row)

    winners: list[KnowledgeEntry] = []
    for candidates in groups.values():
        best_rank = min(SCOPE_PRIORITY.get(c.scope, 99) for c in candidates)
        for candidate in candidates:
            if SCOPE_PRIORITY.get(candidate.scope, 99) == best_rank:
                winners.append(candidate)
                break
    return winners


async def resolve_knowledge_for_instance(db: AsyncSession, instance: Instance | str) -> list[KnowledgeEntry]:
    """Resolve the visible knowledge rows for an instance (D16/H1).

    Accepts either an :class:`Instance` ORM object or an instance id string.
    Returns at most one row per key — the override winner (highest-priority
    scope, then most recent ``updated_at``, then ``id``).
    """
    if isinstance(instance, str):
        inst = await db.get(Instance, instance)
        if inst is None or inst.deleted_at is not None:
            return []
    else:
        inst = instance

    return await resolve_knowledge_winners(
        db,
        entity_id=inst.entity_id,
        workspace_id=inst.workspace_id,
        instance_id=inst.id,
    )


def knowledge_slug_to_env_key(slug: str) -> str:
    """Pod env var name for a knowledge slug (canonical ``KNOWLEDGE_<SLUG>``).

    Uppercased; every non-alphanumeric character (kebab/dot separators)
    collapses to ``_`` so ``docs-runbook`` → ``KNOWLEDGE_DOCS_RUNBOOK`` and
    ``eyot.collab.passage`` → ``KNOWLEDGE_EYOT_COLLAB_PASSAGE``.
    """
    return "KNOWLEDGE_" + re.sub(r"[^A-Za-z0-9]", "_", slug).upper()


async def ensure_knowledge_seeds(db: AsyncSession) -> dict[str, KnowledgeEntry]:
    """Idempotently ensure the system seed knowledge rows exist.

    Mirrors ``app.core.gene_atoms.ensure_atom_genes`` — safe to run at every
    startup; a seed already present (active, scope=system) is left untouched.
    """
    out: dict[str, KnowledgeEntry] = {}
    for seed in SYSTEM_SEEDS:
        existing = (
            await db.execute(
                select(KnowledgeEntry).where(
                    KnowledgeEntry.key == seed["key"],
                    KnowledgeEntry.scope == "system",
                    KnowledgeEntry.deleted_at.is_(None),
                )
            )
        ).scalar_one_or_none()
        if existing is None:
            entry = KnowledgeEntry(
                key=seed["key"],
                title=seed["title"],
                body=seed["body"],
                scope="system",
                content_kind="content",
            )
            db.add(entry)
            await db.flush()
            out[seed["key"]] = entry
        else:
            # System rows are operator-readonly. Refresh the standing-convention
            # text so a definition change ships without a data migration.
            existing.title = seed["title"]
            existing.body = seed["body"]
            existing.content_kind = "content"
            out[seed["key"]] = existing
    return out
