"""Restart recovery and periodic refresh of the filesystem index."""
import asyncio
import logging

from sqlalchemy import select

from app.core.db import get_session_factory
from app.models.workspace import Workspace
from app.services.fornix_journal import refresh

logger = logging.getLogger(__name__)


async def run_reconciler():
    while True:
        try:
            async with get_session_factory()() as db:
                workspaces = list(await db.scalars(select(Workspace.id).where(Workspace.deleted_at.is_(None))))
            for workspace_id in workspaces:
                try:
                    async with get_session_factory()() as db:
                        await refresh(db, workspace_id)
                except Exception:
                    logger.exception("Fornix reconciliation incomplete workspace_id=%s", workspace_id)
        except asyncio.CancelledError:
            raise
        except Exception:
            logger.exception("Fornix reconciliation will retry")
        await asyncio.sleep(60)
