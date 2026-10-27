"""CentralHub API routes — collaborative surface, virtual filesystem, and vault.

> **15d-rename (2026-07-29)**: Renamed from `app/api/v1/central_hub.py`.
> Served at the new path `/central-hubs/{workspace_id}/...`. No back-compat
> alias — callers must update URLs. (No prod data yet.)

Endpoints (15d+ canonical path /central-hubs/...):
    GET    /{workspace_id}                            Lazy-get CentralHub
    PATCH  /{workspace_id}                            Update content/notes
    GET    /{workspace_id}/files                      List files (offset page)
    GET    /{workspace_id}/files/{file_id}            Get one file
    POST   /{workspace_id}/files                      Create file/directory
    PATCH  /{workspace_id}/files/{file_id}            Rename/move
    DELETE /{workspace_id}/files/{file_id}            Soft-delete (+ disk mirror)
    GET    /{workspace_id}/vault                      Lazy-get Vault
    GET    /{workspace_id}/vault/entries              List vault entries
    POST   /{workspace_id}/files/{file_id}/archive    Archive file to Vault
    POST   /{workspace_id}/vault/entries/{id}/restore Restore archived file
    GET/POST/PATCH/DELETE /{workspace_id}/frontal-lobe/kanbans
    GET/POST/PATCH/DELETE /{workspace_id}/brainstem/schedules
    GET/PATCH /{workspace_id}/cerebellum ; POST /{workspace_id}/cerebellum/restart
"""

from __future__ import annotations

import base64
import hashlib
import uuid
from datetime import datetime

from fastapi import APIRouter, Header, Query, status
from sqlalchemy import func, select

from app.api.deps import DB, CurrentUserDep, XOrgIdHeader
from app.core.brainstem_runner import compute_next_run_at
from app.core.errors import ConflictError, EyotError, InternalError, NotFoundError, ValidationError
from app.core.event_types import (
    FORNIX_FILE_ARCHIVED,
    FORNIX_FILE_CREATED,
    FORNIX_FILE_RESTORED,
    FORNIX_FILE_UPDATED,
    FORNIX_SYNC_FAILED,
    SCHEDULE_CANCELLED,
    SCHEDULE_CREATED,
)
from app.core.events import emit
from app.core.fornix_paths import normalize_parent, split_file_path, validate_component
from app.core.openapi import add_error_responses
from app.core.pagination import OffsetPage, paginate_offset
from app.core.permissions import require_workspace_permission
from app.models.central_hub import (
    BrainstemSchedule,
    CentralHub,
    FornixFile,
    FrontalLobeKanban,
    Vault,
    VaultEntry,
)
from app.models.entity import Entity
from app.models.instance import Instance
from app.schemas.brain_regions import (
    BrainstemScheduleCreate,
    BrainstemScheduleOut,
    BrainstemScheduleUpdate,
    CerebellumOut,
    CerebellumRestartOut,
    CerebellumUpdate,
    FrontalLobeKanbanCreate,
    FrontalLobeKanbanOut,
    FrontalLobeKanbanUpdate,
)
from app.schemas.central_hub import CentralHubOut, CentralHubUpdate
from app.schemas.fornix_file import (
    FornixFileCreate,
    FornixFileOut,
    FornixFileUpdate,
)
from app.schemas.vault import VaultEntryOut, VaultOut
from app.services import fornix_journal, fornix_sync
from app.services.instance_restart import restart_instance_runtime

# 15d+ canonical path — no back-compat alias
router = APIRouter(prefix="/central-hubs", tags=["CentralHub"])
add_error_responses(router)


async def _refresh_files(db, workspace_id, user_id, *, lock=False):
    try:
        result = await fornix_journal.refresh(db, workspace_id, user_id=user_id)
        if lock:
            await fornix_journal.lock_workspace(db, workspace_id)
        return result
    except Exception as exc:
        await db.rollback()
        if fornix_sync.is_path_error(exc):
            raise ValidationError("fornix.path_invalid", "errors.fornix.path_invalid",
                                  "Incomplete or unsafe scan") from exc
        raise


def _actual_content(file, expected=None):
    if file.is_directory:
        return
    content = fornix_sync.read_bytes(file.workspace_id, file.parent_path, file.name)
    digest = hashlib.sha256(content).hexdigest()
    if expected and expected.strip('"') != digest:
        raise ConflictError("fornix.file_changed", "errors.fornix.file_changed", "File changed since it was read")
    file.content_sha256 = digest
    file.file_size = len(content)
    try:
        file.content = content.decode() if len(content) <= 1048576 else None
    except UnicodeDecodeError:
        file.content = None
    return content


def _own_path(file: FornixFile) -> str:
    if file.parent_path:
        return f"{file.parent_path}/{file.name}"
    return file.name


def _split_parent_path(parent_path: str | None) -> tuple[str | None, str]:
    parent_path = normalize_parent(parent_path)
    if parent_path is None:
        return None, ""
    return split_file_path(parent_path.lstrip("/"))


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------


async def _get_or_create_central_hub(
    db: DB, workspace_id: str
) -> CentralHub:
    result = await db.execute(
        select(CentralHub).where(
            CentralHub.workspace_id == workspace_id,
            CentralHub.deleted_at.is_(None),
        )
    )
    central_hub = result.scalar_one_or_none()
    if central_hub is None:
        central_hub = CentralHub(workspace_id=workspace_id, content=None, manual_notes=None)
        db.add(central_hub)
        await db.flush()
    return central_hub


async def _get_or_create_vault(db: DB, workspace_id: str) -> Vault:
    result = await db.execute(
        select(Vault).where(
            Vault.workspace_id == workspace_id,
            Vault.deleted_at.is_(None),
        )
    )
    vault = result.scalar_one_or_none()
    if vault is None:
        vault = Vault(workspace_id=workspace_id)
        db.add(vault)
        await db.flush()
    return vault


async def _validate_parent_directory(
    db: DB, workspace_id: str, parent_path: str | None
) -> None:
    if parent_path is None:
        return
    parent_dir_path, parent_name = _split_parent_path(parent_path)
    result = await db.execute(
        select(FornixFile)
        .where(
            FornixFile.workspace_id == workspace_id,
            FornixFile.parent_path == parent_dir_path,
            FornixFile.name == parent_name,
            FornixFile.is_directory,
            FornixFile.deleted_at.is_(None),
        )
        .with_for_update()
    )
    if result.scalar_one_or_none() is None:
        raise NotFoundError(
            "central_hub.parent_directory_not_found",
            "errors.central_hub.parent_directory_not_found",
            f"Parent directory '{parent_path}' not found in workspace '{workspace_id}'",
            details={"workspace_id": workspace_id, "parent_path": parent_path},
        )


async def _raise_sync_failed(
    db: DB,
    workspace_id: str,
    file_id: str,
    exc: Exception,
) -> None:
    """Roll back the DB change, persist ``fornix.sync_failed``, surface a 5xx.

    H3 contract: never leave a silent DB-only or file-only write. The failed
    sync exception is deliberately broad — any disk failure in the shared
    mount must fail the whole operation loudly.
    """
    await db.rollback()
    if isinstance(exc, EyotError):
        raise exc
    if fornix_sync.is_path_error(exc):
        raise ValidationError("fornix.path_invalid", "errors.fornix.path_invalid", "Unsafe file path") from exc
    await emit(
        FORNIX_SYNC_FAILED,
        actor_type="system",
        resource_type="fornix_file",
        resource_id=file_id,
        payload={
            "workspace_id": workspace_id,
            "file_id": file_id,
            "error": f"{type(exc).__name__}: {exc}",
        },
        session=db,
    )
    await db.commit()
    raise InternalError(
        "central_hub.fornix.sync_failed",
        "errors.central_hub.fornix.sync_failed",
        f"Failed to sync FornixFile '{file_id}' to the shared mount",
        details={
            "workspace_id": workspace_id,
            "file_id": file_id,
            "error": f"{type(exc).__name__}: {exc}",
        },
    ) from exc


# ---------------------------------------------------------------------------
# CentralHub
# ---------------------------------------------------------------------------


@router.get("/{workspace_id}", response_model=CentralHubOut)
async def read_central_hub(
    workspace_id: str,
    db: DB,
    current_user: CurrentUserDep,
    x_organization_id: XOrgIdHeader = None,
) -> CentralHub:
    await require_workspace_permission(
        db,
        current_user.user_id,
        workspace_id,
        "can_view_workspace",
        x_organization_id=x_organization_id,
    )
    central_hub = await _get_or_create_central_hub(db, workspace_id)
    await _get_or_create_vault(db, workspace_id)
    await db.commit()
    await db.refresh(central_hub)
    return central_hub


@router.patch("/{workspace_id}", response_model=CentralHubOut)
async def update_central_hub(
    workspace_id: str,
    body: CentralHubUpdate,
    db: DB,
    current_user: CurrentUserDep,
    x_organization_id: XOrgIdHeader = None,
) -> CentralHub:
    await require_workspace_permission(
        db,
        current_user.user_id,
        workspace_id,
        "can_edit_workspace",
        x_organization_id=x_organization_id,
    )
    central_hub = await _get_or_create_central_hub(db, workspace_id)
    patch_data = body.model_dump(exclude_unset=True)
    for field, value in patch_data.items():
        setattr(central_hub, field, value)
    await db.commit()
    await db.refresh(central_hub)
    return central_hub


# ---------------------------------------------------------------------------
# FornixFile — read
# ---------------------------------------------------------------------------


@router.get("/{workspace_id}/files", response_model=OffsetPage[FornixFileOut])
async def list_files(
    workspace_id: str,
    db: DB,
    current_user: CurrentUserDep,
    x_organization_id: XOrgIdHeader = None,
    parent_path: str | None = Query(None),
    limit: int = Query(50, ge=1, le=200),
    offset: int = Query(0, ge=0),
) -> OffsetPage:
    await require_workspace_permission(
        db,
        current_user.user_id,
        workspace_id,
        "can_view_workspace",
        x_organization_id=x_organization_id,
    )
    await _refresh_files(db, workspace_id, current_user.user_id, lock=False)
    stmt = (
        select(FornixFile)
        .where(
            FornixFile.workspace_id == workspace_id,
            FornixFile.deleted_at.is_(None),
        )
        .order_by(FornixFile.name)
    )
    if parent_path is not None:
        stmt = stmt.where(FornixFile.parent_path == parent_path)
    page = await paginate_offset(db, stmt, offset, limit)
    for file in page.items:
        _actual_content(file)
    return page


@router.get("/{workspace_id}/files/{file_id}", response_model=FornixFileOut)
async def get_file(
    workspace_id: str,
    file_id: str,
    db: DB,
    current_user: CurrentUserDep,
    x_organization_id: XOrgIdHeader = None,
) -> FornixFile:
    await require_workspace_permission(
        db,
        current_user.user_id,
        workspace_id,
        "can_view_workspace",
        x_organization_id=x_organization_id,
    )
    await _refresh_files(db, workspace_id, current_user.user_id, lock=False)
    result = await db.execute(
        select(FornixFile).where(
            FornixFile.id == file_id,
            FornixFile.workspace_id == workspace_id,
            FornixFile.deleted_at.is_(None),
        )
    )
    file = result.scalar_one_or_none()
    if file is None:
        raise NotFoundError(
            "central_hub.fornix.file_not_found",
            "errors.central_hub.file_not_found",
            f"FornixFile '{file_id}' not found",
            details={"file_id": file_id, "workspace_id": workspace_id},
        )
    _actual_content(file)

    return file


# ---------------------------------------------------------------------------
# FornixFile — write
# ---------------------------------------------------------------------------


@router.post(
    "/{workspace_id}/files",
    response_model=FornixFileOut,
    status_code=status.HTTP_201_CREATED,
)
@fornix_journal.guard
async def create_file(
    workspace_id: str,
    body: FornixFileCreate,
    db: DB,
    current_user: CurrentUserDep,
    x_organization_id: XOrgIdHeader = None,
) -> FornixFile:
    await require_workspace_permission(
        db,
        current_user.user_id,
        workspace_id,
        "can_edit_workspace",
        x_organization_id=x_organization_id,
    )
    await _refresh_files(db, workspace_id, current_user.user_id, lock=True)
    await _validate_parent_directory(db, workspace_id, body.parent_path)

    if body.is_directory and (body.content_type is not None or body.file_size is not None):
        raise ConflictError(
            "central_hub.directory_cannot_have_content",
            "errors.central_hub.directory_cannot_have_content",
            "Directory entries cannot have content_type or file_size",
        )

    # Pre-check for duplicate path at the same level
    existing = await db.execute(
        select(FornixFile).where(
            FornixFile.workspace_id == workspace_id,
            FornixFile.parent_path == body.parent_path,
            FornixFile.name == body.name,
            FornixFile.deleted_at.is_(None),
        )
    )
    if existing.scalar_one_or_none() is not None:
        raise ConflictError(
            "central_hub.fornix.duplicate_path",
            "errors.central_hub.fornix.duplicate_path",
            f"A file or directory named '{body.name}' already exists at '{body.parent_path or '/'}'",
            details={"workspace_id": workspace_id, "parent_path": body.parent_path, "name": body.name},
        )

    storage_key = body.storage_key if body.storage_key else str(uuid.uuid4())

    hub = (
        await db.execute(
            select(CentralHub).where(
                CentralHub.workspace_id == workspace_id,
                CentralHub.deleted_at.is_(None),
            )
        )
    ).scalar_one_or_none()
    if hub is None:
        hub = CentralHub(workspace_id=workspace_id)
        db.add(hub)
        await db.flush()

    file = FornixFile(
        workspace_id=workspace_id,
        central_hub_id=hub.id,
        name=body.name,
        parent_path=body.parent_path,
        storage_key=storage_key,
        content_type=body.content_type,
        file_size=body.file_size,
        content=body.content,
        is_directory=body.is_directory,
        uploader_user_id=current_user.user_id,
    )
    db.add(file)
    await db.flush()

    try:
        record = fornix_journal.begin(workspace_id, 'write', file=file, db=db,
            destination=[body.parent_path, body.name], content=body.content)
        fornix_journal.apply(record)
    except Exception as exc:
        await _raise_sync_failed(db, workspace_id, file.id, exc)

    await emit(
        FORNIX_FILE_CREATED,
        actor_type="user",
        actor_id=current_user.user_id,
        resource_type="fornix_file",  # 15d+ canonical (was "fornix_file" pre-rename)
        resource_id=file.id,
        payload={
            "workspace_id": workspace_id,
            "name": body.name,
            "parent_path": body.parent_path,
            "is_directory": body.is_directory,
        },
        session=db,
    )

    pending = await fornix_journal.commit_mutation(db, record)
    if pending is not None:
        return pending
    await db.refresh(file)
    _actual_content(file)
    return file


@router.patch("/{workspace_id}/files/{file_id}", response_model=FornixFileOut)
@fornix_journal.guard
async def update_file(
    workspace_id: str,
    file_id: str,
    body: FornixFileUpdate,
    db: DB,
    current_user: CurrentUserDep,
    x_organization_id: XOrgIdHeader = None,
    if_match: str | None = Header(default=None),
) -> FornixFile:
    await require_workspace_permission(
        db,
        current_user.user_id,
        workspace_id,
        "can_edit_workspace",
        x_organization_id=x_organization_id,
    )
    await _refresh_files(db, workspace_id, current_user.user_id, lock=True)

    result = await db.execute(
        select(FornixFile).where(
            FornixFile.id == file_id,
            FornixFile.workspace_id == workspace_id,
            FornixFile.deleted_at.is_(None),
        )
    )
    file = result.scalar_one_or_none()
    if file is None:
        raise NotFoundError(
            "central_hub.fornix.file_not_found",
            "errors.central_hub.file_not_found",
            f"FornixFile '{file_id}' not found",
            details={"file_id": file_id, "workspace_id": workspace_id},
        )

    _actual_content(file, if_match)

    old_parent_path = file.parent_path
    old_name = file.name

    if body.parent_path is not None and body.parent_path != file.parent_path:
        await _validate_parent_directory(db, workspace_id, body.parent_path)

    changed_path = ((body.parent_path is not None and body.parent_path != file.parent_path)
                    or (body.name is not None and body.name != file.name))
    if changed_path and 'content' in body.model_fields_set:
        raise ConflictError('fornix.mixed_mutation', 'errors.fornix.mixed_mutation',
                            'Move and content edits require separate operations')
    if file.is_directory and 'content' in body.model_fields_set:
        raise ConflictError('fornix.directory_content', 'errors.fornix.directory_content',
                            'Directories cannot have content')
    record = None
    patch_data = body.model_dump(exclude_unset=True)
    for field, value in patch_data.items():
        setattr(file, field, value)

    if file.parent_path != old_parent_path or file.name != old_name:
        try:
            record = fornix_journal.begin(workspace_id, 'move', file=file, db=db,
                source=[old_parent_path, old_name], destination=[file.parent_path, file.name])
            fornix_journal.apply(record)
            await fornix_journal.move_descendants(db, record)
        except Exception as exc:
            await _raise_sync_failed(db, workspace_id, file.id, exc)

    elif 'content' in body.model_fields_set:
        record = fornix_journal.begin(workspace_id, 'write', file=file, db=db,
            destination=[file.parent_path, file.name], content=file.content)
        fornix_journal.apply(record)

    await emit(
        FORNIX_FILE_UPDATED,
        actor_type="user",
        actor_id=current_user.user_id,
        resource_type="fornix_file",  # 15d+ canonical (was "fornix_file" pre-rename)
        resource_id=file.id,
        payload={"workspace_id": workspace_id, "file_id": file_id},
        session=db,
    )

    if record:
        pending = await fornix_journal.commit_mutation(db, record)
        if pending is not None:
            return pending
    else:
        await db.commit()
    await db.refresh(file)
    _actual_content(file)
    return file


@router.delete("/{workspace_id}/files/{file_id}", status_code=status.HTTP_204_NO_CONTENT)
@fornix_journal.guard
async def delete_file(
    workspace_id: str,
    file_id: str,
    db: DB,
    current_user: CurrentUserDep,
    x_organization_id: XOrgIdHeader = None,
    if_match: str | None = Header(default=None),
) -> None:
    await require_workspace_permission(
        db,
        current_user.user_id,
        workspace_id,
        "can_edit_workspace",
        x_organization_id=x_organization_id,
    )
    await _refresh_files(db, workspace_id, current_user.user_id, lock=True)

    result = await db.execute(
        select(FornixFile).where(
            FornixFile.id == file_id,
            FornixFile.workspace_id == workspace_id,
            FornixFile.deleted_at.is_(None),
        )
    )
    file = result.scalar_one_or_none()
    if file is None:
        raise NotFoundError(
            "central_hub.fornix.file_not_found",
            "errors.central_hub.file_not_found",
            f"FornixFile '{file_id}' not found",
            details={"file_id": file_id, "workspace_id": workspace_id},
        )

    _actual_content(file, if_match)

    if file.is_directory:
        if file.parent_path:
            target_path = f"{file.parent_path}/{file.name}"
        else:
            target_path = f"/{file.name}"
        count_result = await db.execute(
            select(func.count()).select_from(FornixFile).where(
                FornixFile.workspace_id == workspace_id,
                FornixFile.parent_path == target_path,
                FornixFile.deleted_at.is_(None),
            )
        )
        if count_result.scalar_one() > 0:
            raise ConflictError(
                "central_hub.directory_not_empty",
                "errors.central_hub.directory_not_empty",
                f"Cannot delete directory '{target_path}' — it still contains files",
                details={"file_id": file_id, "path": target_path},
            )

    file.soft_delete()

    try:
        record = fornix_journal.begin(workspace_id, 'remove', file=file, db=db,
            source=[file.parent_path, file.name])
        fornix_journal.apply(record)
    except Exception as exc:
        await _raise_sync_failed(db, workspace_id, file.id, exc)

    pending = await fornix_journal.commit_mutation(db, record)
    if pending is not None:
        return pending


# ---------------------------------------------------------------------------
# Vault
# ---------------------------------------------------------------------------


@router.get("/{workspace_id}/vault", response_model=VaultOut)
async def read_vault(
    workspace_id: str,
    db: DB,
    current_user: CurrentUserDep,
    x_organization_id: XOrgIdHeader = None,
) -> Vault:
    await require_workspace_permission(
        db,
        current_user.user_id,
        workspace_id,
        "can_view_workspace",
        x_organization_id=x_organization_id,
    )
    vault = await _get_or_create_vault(db, workspace_id)
    await db.commit()
    await db.refresh(vault)
    return vault


@router.get("/{workspace_id}/vault/entries", response_model=OffsetPage[VaultEntryOut])
async def list_vault_entries(
    workspace_id: str,
    db: DB,
    current_user: CurrentUserDep,
    x_organization_id: XOrgIdHeader = None,
    source_type: str | None = Query(None),
    archived_key: str | None = Query(None),
    limit: int = Query(50, ge=1, le=200),
    offset: int = Query(0, ge=0),
) -> OffsetPage:
    await require_workspace_permission(
        db,
        current_user.user_id,
        workspace_id,
        "can_view_workspace",
        x_organization_id=x_organization_id,
    )
    vault = await _get_or_create_vault(db, workspace_id)
    stmt = (
        select(VaultEntry)
        .where(
            VaultEntry.vault_id == vault.id,
            VaultEntry.deleted_at.is_(None),
        )
        .order_by(VaultEntry.archived_at.desc())
    )
    if source_type is not None:
        stmt = stmt.where(VaultEntry.source_type == source_type)
    if archived_key is not None:
        stmt = stmt.where(VaultEntry.archived_key.ilike(f"%{archived_key}%"))
    return await paginate_offset(db, stmt, offset, limit)


@router.post(
    "/{workspace_id}/files/{file_id}/archive",
    response_model=VaultEntryOut,
    status_code=status.HTTP_201_CREATED,
)
@fornix_journal.guard
async def archive_file_to_vault(
    workspace_id: str,
    file_id: str,
    db: DB,
    current_user: CurrentUserDep,
    x_organization_id: XOrgIdHeader = None,
    if_match: str | None = Header(default=None),
) -> VaultEntry:
    await require_workspace_permission(
        db,
        current_user.user_id,
        workspace_id,
        "can_edit_workspace",
        x_organization_id=x_organization_id,
    )
    await _refresh_files(db, workspace_id, current_user.user_id, lock=True)

    result = await db.execute(
        select(FornixFile)
        .where(
            FornixFile.id == file_id,
            FornixFile.workspace_id == workspace_id,
            FornixFile.deleted_at.is_(None),
        )
        .with_for_update()
    )
    file = result.scalar_one_or_none()
    if file is None:
        raise NotFoundError(
            "central_hub.fornix.file_not_found",
            "errors.central_hub.file_not_found",
            f"FornixFile '{file_id}' not found",
            details={"file_id": file_id, "workspace_id": workspace_id},
        )
    actual_bytes = _actual_content(file, if_match)

    if file.is_directory:
        raise ConflictError(
            "central_hub.fornix.cannot_archive_directory",
            "errors.central_hub.fornix.cannot_archive_directory",
            f"Cannot archive directory '{file_id}'",
            details={"file_id": file_id},
        )

    vault_result = await db.execute(
        select(Vault).where(
            Vault.workspace_id == workspace_id,
            Vault.deleted_at.is_(None),
        )
    )
    vault = vault_result.scalar_one_or_none()
    if vault is None:
        vault = Vault(workspace_id=workspace_id)
        db.add(vault)
        await db.flush()

    entry = VaultEntry(
        vault_id=vault.id,
        source_type="fornix_file",  # 15d+ canonical (was "fornix_file" pre-rename)
        source_ref=file_id,
        archived_key=file.storage_key,
        archived_at=func.now(),
        value={
            "name": file.name,
            "parent_path": file.parent_path,
            "is_directory": file.is_directory,
            "content": file.content,
            "content_bytes": base64.b64encode(actual_bytes).decode() if file.content is None else None,
        },
    )
    db.add(entry)

    file.soft_delete()
    await db.flush()
    await db.refresh(entry)

    try:
        record = fornix_journal.begin(workspace_id, 'remove', file=file, vault=entry, db=db,
            source=[file.parent_path, file.name])
        fornix_journal.apply(record)
    except Exception as exc:
        await _raise_sync_failed(db, workspace_id, file.id, exc)

    await emit(
        FORNIX_FILE_ARCHIVED,
        actor_type="user",
        actor_id=current_user.user_id,
        resource_type="fornix_file",  # 15d+ canonical (was "fornix_file" pre-rename)
        resource_id=file_id,
        payload={
            "workspace_id": workspace_id,
            "vault_entry_id": entry.id,
            "storage_key": file.storage_key,
        },
        session=db,
    )

    pending = await fornix_journal.commit_mutation(db, record)
    if pending is not None:
        return pending
    await db.refresh(entry)
    return entry


@router.post(
    "/{workspace_id}/vault/entries/{entry_id}/restore",
    response_model=FornixFileOut,
)
@fornix_journal.guard
async def restore_vault_entry(
    workspace_id: str,
    entry_id: str,
    db: DB,
    current_user: CurrentUserDep,
    x_organization_id: XOrgIdHeader = None,
) -> FornixFile:
    await require_workspace_permission(
        db,
        current_user.user_id,
        workspace_id,
        "can_edit_workspace",
        x_organization_id=x_organization_id,
    )
    await _refresh_files(db, workspace_id, current_user.user_id, lock=True)
    vault = await _get_or_create_vault(db, workspace_id)
    result = await db.execute(
        select(VaultEntry).where(
            VaultEntry.id == entry_id,
            VaultEntry.vault_id == vault.id,
            VaultEntry.deleted_at.is_(None),
        )
    )
    entry = result.scalar_one_or_none()
    if entry is None:
        raise NotFoundError(
            "central_hub.vault.entry_not_found",
            "errors.central_hub.vault.entry_not_found",
            f"VaultEntry '{entry_id}' not found",
            details={"entry_id": entry_id, "workspace_id": workspace_id},
        )

    archived_value = entry.value if isinstance(entry.value, dict) else {}
    restored_name: str | None = archived_value.get("name")
    restored_parent: str | None = archived_value.get("parent_path")
    restored_content: str | None = archived_value.get("content")
    restored_is_dir: bool = bool(archived_value.get("is_directory", False))

    source_file = None
    if entry.source_ref:
        source_result = await db.execute(
            select(FornixFile).where(
                FornixFile.id == entry.source_ref,
                FornixFile.workspace_id == workspace_id,
            )  # Deliberately includes the archived, soft-deleted source for restore.
        )
        source_file = source_result.scalar_one_or_none()

    if source_file is not None:
        target_name = source_file.name
        target_parent = source_file.parent_path
    else:
        target_name = restored_name or entry.archived_key or "restored.txt"
        target_parent = restored_parent

    try:
        validate_component(target_name)
        target_parent = normalize_parent(target_parent)
    except ValueError as exc:
        raise ValidationError("fornix.path_invalid", "errors.fornix.path_invalid", "Unsafe file path") from exc

    conflict_stmt = select(FornixFile).where(
        FornixFile.workspace_id == workspace_id,
        FornixFile.parent_path == target_parent,
        FornixFile.name == target_name,
        FornixFile.deleted_at.is_(None),
    )
    if source_file is not None:
        conflict_stmt = conflict_stmt.where(FornixFile.id != source_file.id)
    conflict = await db.execute(conflict_stmt)
    if conflict.scalar_one_or_none() is not None:
        raise ConflictError(
            "central_hub.fornix.duplicate_path",
            "errors.central_hub.fornix.duplicate_path",
            f"A file or directory named '{target_name}' already exists at '{target_parent or '/'}'",
            details={
                "workspace_id": workspace_id,
                "parent_path": target_parent,
                "name": target_name,
            },
        )

    if source_file is None:
        hub_result = await db.execute(
            select(CentralHub).where(
                CentralHub.workspace_id == workspace_id,
                CentralHub.deleted_at.is_(None),
            )
        )
        hub = hub_result.scalar_one_or_none()
        if hub is None:
            hub = CentralHub(workspace_id=workspace_id)
            db.add(hub)
            await db.flush()
        source_file = FornixFile(
            workspace_id=workspace_id,
            central_hub_id=hub.id,
            name=target_name,
            parent_path=target_parent,
            storage_key=entry.archived_key or str(uuid.uuid4()),
            content=restored_content,
            is_directory=restored_is_dir,
            uploader_user_id=current_user.user_id,
        )
        db.add(source_file)
        await db.flush()
    else:
        if restored_content is not None:
            source_file.content = restored_content
        source_file.deleted_at = None

    entry.soft_delete()
    await db.flush()
    try:
        restored_bytes = (base64.b64decode(archived_value['content_bytes'])
                          if archived_value.get('content_bytes') else source_file.content)
        record = fornix_journal.begin(workspace_id, 'write', file=source_file, vault=entry, db=db,
            destination=[source_file.parent_path, source_file.name], content=restored_bytes)
        fornix_journal.apply(record)
    except Exception as exc:
        await _raise_sync_failed(db, workspace_id, source_file.id, exc)

    await emit(
        FORNIX_FILE_RESTORED,
        actor_type="user",
        actor_id=current_user.user_id,
        resource_type="fornix_file",  # 15d+ canonical (was "fornix_file" pre-rename)
        resource_id=source_file.id,
        payload={
            "workspace_id": workspace_id,
            "vault_entry_id": entry_id,
            "storage_key": source_file.storage_key,
        },
        session=db,
    )

    pending = await fornix_journal.commit_mutation(db, record)
    if pending is not None:
        return pending
    await db.refresh(source_file)
    _actual_content(source_file)
    return source_file


# ---------------------------------------------------------------------------
# Frontal lobe (Kanban)
# ---------------------------------------------------------------------------


async def _get_cerebellum_pair(
    db: DB, workspace_id: str
) -> tuple[Entity, Instance]:
    """Return the workspace's cerebellum Entity + Instance (lazily created).

    v4.3 D7: the cerebellum is no longer a ``CerebellumAgent`` row — it is an
    ``Entity(is_cerebellum=True)`` in the workspace's Namespace materialized as
    an ``Instance`` in the workspace.
    """
    from app.core.cerebellum_migration import ensure_cerebellum_entity_and_instance

    return await ensure_cerebellum_entity_and_instance(db, workspace_id)


@router.get(
    "/{workspace_id}/frontal-lobe/kanbans",
    response_model=OffsetPage[FrontalLobeKanbanOut],
)
async def list_frontal_kanbans(
    workspace_id: str,
    db: DB,
    current_user: CurrentUserDep,
    x_organization_id: XOrgIdHeader = None,
    limit: int = Query(50, ge=1, le=200),
    offset: int = Query(0, ge=0),
) -> OffsetPage:
    await require_workspace_permission(
        db,
        current_user.user_id,
        workspace_id,
        "can_view_workspace",
        x_organization_id=x_organization_id,
    )
    hub = await _get_or_create_central_hub(db, workspace_id)
    stmt = (
        select(FrontalLobeKanban)
        .where(
            FrontalLobeKanban.central_hub_id == hub.id,
            FrontalLobeKanban.deleted_at.is_(None),
        )
        .order_by(FrontalLobeKanban.position)
    )
    return await paginate_offset(db, stmt, offset, limit)


@router.post(
    "/{workspace_id}/frontal-lobe/kanbans",
    response_model=FrontalLobeKanbanOut,
    status_code=status.HTTP_201_CREATED,
)
async def create_frontal_kanban(
    workspace_id: str,
    body: FrontalLobeKanbanCreate,
    db: DB,
    current_user: CurrentUserDep,
    x_organization_id: XOrgIdHeader = None,
) -> FrontalLobeKanban:
    await require_workspace_permission(
        db,
        current_user.user_id,
        workspace_id,
        "can_edit_workspace",
        x_organization_id=x_organization_id,
    )
    hub = await _get_or_create_central_hub(db, workspace_id)
    card = FrontalLobeKanban(central_hub_id=hub.id, **body.model_dump())
    db.add(card)
    await db.commit()
    await db.refresh(card)
    return card


@router.patch(
    "/{workspace_id}/frontal-lobe/kanbans/{kanban_id}",
    response_model=FrontalLobeKanbanOut,
)
async def update_frontal_kanban(
    workspace_id: str,
    kanban_id: str,
    body: FrontalLobeKanbanUpdate,
    db: DB,
    current_user: CurrentUserDep,
    x_organization_id: XOrgIdHeader = None,
) -> FrontalLobeKanban:
    await require_workspace_permission(
        db,
        current_user.user_id,
        workspace_id,
        "can_edit_workspace",
        x_organization_id=x_organization_id,
    )
    hub = await _get_or_create_central_hub(db, workspace_id)
    result = await db.execute(
        select(FrontalLobeKanban).where(
            FrontalLobeKanban.id == kanban_id,
            FrontalLobeKanban.central_hub_id == hub.id,
            FrontalLobeKanban.deleted_at.is_(None),
        )
    )
    card = result.scalar_one_or_none()
    if card is None:
        raise NotFoundError(
            "central_hub.frontal_kanban_not_found",
            "errors.central_hub.frontal_kanban_not_found",
            f"Kanban card '{kanban_id}' not found",
        )
    for field, value in body.model_dump(exclude_unset=True).items():
        setattr(card, field, value)
    await db.commit()
    await db.refresh(card)
    return card


@router.delete(
    "/{workspace_id}/frontal-lobe/kanbans/{kanban_id}",
    status_code=status.HTTP_204_NO_CONTENT,
)
async def delete_frontal_kanban(
    workspace_id: str,
    kanban_id: str,
    db: DB,
    current_user: CurrentUserDep,
    x_organization_id: XOrgIdHeader = None,
) -> None:
    await require_workspace_permission(
        db,
        current_user.user_id,
        workspace_id,
        "can_edit_workspace",
        x_organization_id=x_organization_id,
    )
    hub = await _get_or_create_central_hub(db, workspace_id)
    result = await db.execute(
        select(FrontalLobeKanban).where(
            FrontalLobeKanban.id == kanban_id,
            FrontalLobeKanban.central_hub_id == hub.id,
            FrontalLobeKanban.deleted_at.is_(None),
        )
    )
    card = result.scalar_one_or_none()
    if card is None:
        raise NotFoundError(
            "central_hub.frontal_kanban_not_found",
            "errors.central_hub.frontal_kanban_not_found",
            f"Kanban card '{kanban_id}' not found",
        )
    card.soft_delete()
    await db.commit()


# ---------------------------------------------------------------------------
# Brainstem (schedules)
# ---------------------------------------------------------------------------


@router.get(
    "/{workspace_id}/brainstem/schedules",
    response_model=OffsetPage[BrainstemScheduleOut],
)
async def list_brainstem_schedules(
    workspace_id: str,
    db: DB,
    current_user: CurrentUserDep,
    x_organization_id: XOrgIdHeader = None,
    limit: int = Query(50, ge=1, le=200),
    offset: int = Query(0, ge=0),
) -> OffsetPage:
    await require_workspace_permission(
        db,
        current_user.user_id,
        workspace_id,
        "can_view_workspace",
        x_organization_id=x_organization_id,
    )
    hub = await _get_or_create_central_hub(db, workspace_id)
    stmt = (
        select(BrainstemSchedule)
        .where(
            BrainstemSchedule.central_hub_id == hub.id,
            BrainstemSchedule.deleted_at.is_(None),
        )
        .order_by(BrainstemSchedule.name)
    )
    return await paginate_offset(db, stmt, offset, limit)


@router.post(
    "/{workspace_id}/brainstem/schedules",
    response_model=BrainstemScheduleOut,
    status_code=status.HTTP_201_CREATED,
)
async def create_brainstem_schedule(
    workspace_id: str,
    body: BrainstemScheduleCreate,
    db: DB,
    current_user: CurrentUserDep,
    x_organization_id: XOrgIdHeader = None,
) -> BrainstemSchedule:
    await require_workspace_permission(
        db,
        current_user.user_id,
        workspace_id,
        "can_edit_workspace",
        x_organization_id=x_organization_id,
    )
    hub = await _get_or_create_central_hub(db, workspace_id)
    data = body.model_dump()
    # v4.8: prime next_run_at from cron_expr so the runner can schedule
    # immediately (never left NULL after create).
    from app.services.schedule_definitions import normalize_action, user_source

    data["target_entity_id"], data["action_payload"] = await normalize_action(
        db, workspace_id, body.target_entity_id, body.action_payload)
    data["source_membership_id"] = await user_source(db, workspace_id, current_user.user_id)
    data["next_run_at"] = compute_next_run_at(body.cron_expr, zone=body.timezone)
    schedule = BrainstemSchedule(central_hub_id=hub.id, **data)
    db.add(schedule)
    await emit(
        SCHEDULE_CREATED,
        actor_type="user",
        actor_id=current_user.user_id,
        resource_type="brainstem_schedule",
        resource_id=schedule.id,
        payload={"cron_expr": schedule.cron_expr},
        session=db,
    )
    await db.commit()
    await db.refresh(schedule)
    return schedule


@router.patch(
    "/{workspace_id}/brainstem/schedules/{schedule_id}",
    response_model=BrainstemScheduleOut,
)
async def update_brainstem_schedule(
    workspace_id: str,
    schedule_id: str,
    body: BrainstemScheduleUpdate,
    db: DB,
    current_user: CurrentUserDep,
    x_organization_id: XOrgIdHeader = None,
) -> BrainstemSchedule:
    await require_workspace_permission(
        db,
        current_user.user_id,
        workspace_id,
        "can_edit_workspace",
        x_organization_id=x_organization_id,
    )
    hub = await _get_or_create_central_hub(db, workspace_id)
    result = await db.execute(
        select(BrainstemSchedule).where(
            BrainstemSchedule.id == schedule_id,
            BrainstemSchedule.central_hub_id == hub.id,
            BrainstemSchedule.deleted_at.is_(None),
        ).with_for_update()
    )
    schedule = result.scalar_one_or_none()
    if schedule is None:
        raise NotFoundError(
            "central_hub.brainstem_schedule_not_found",
            "errors.central_hub.brainstem_schedule_not_found",
            f"Brainstem schedule '{schedule_id}' not found",
        )
    from app.schemas.collaboration import validate_cron, validate_timezone
    from app.services.collaboration_runs import cancel_due
    from app.services.schedule_definitions import invalid, normalize_action, user_source

    changes = body.model_dump(exclude_unset=True)
    if any(value is None for value in changes.values()):
        raise invalid("definition_invalid", "Schedule fields cannot be null")
    if changes == {"enabled": False}:
        await cancel_due(db, schedule_id=schedule.id)
        schedule.enabled, schedule.next_run_at = False, None
        await db.commit()
        await db.refresh(schedule)
        return schedule
    for field in ("cron_expr", "timezone"):
        if field in changes:
            try:
                (validate_cron if field == "cron_expr" else validate_timezone)(changes[field])
            except ValueError as exc:
                raise invalid("definition_invalid", str(exc)) from exc
    target, action = await normalize_action(
        db, workspace_id, changes.get("target_entity_id", schedule.target_entity_id),
        changes.get("action_payload", schedule.action_payload))
    await cancel_due(db, schedule_id=schedule.id, code="collaboration.schedule_changed")
    for field, value in changes.items():
        setattr(schedule, field, value)
    schedule.target_entity_id, schedule.action_payload = target, action
    schedule.source_membership_id = await user_source(db, workspace_id, current_user.user_id)
    schedule.last_error_code = None
    schedule.next_run_at = compute_next_run_at(schedule.cron_expr, zone=schedule.timezone) if schedule.enabled else None
    await db.commit()
    await db.refresh(schedule)
    return schedule


@router.delete(
    "/{workspace_id}/brainstem/schedules/{schedule_id}",
    status_code=status.HTTP_204_NO_CONTENT,
)
async def delete_brainstem_schedule(
    workspace_id: str,
    schedule_id: str,
    db: DB,
    current_user: CurrentUserDep,
    x_organization_id: XOrgIdHeader = None,
) -> None:
    await require_workspace_permission(
        db,
        current_user.user_id,
        workspace_id,
        "can_edit_workspace",
        x_organization_id=x_organization_id,
    )
    hub = await _get_or_create_central_hub(db, workspace_id)
    result = await db.execute(
        select(BrainstemSchedule).where(
            BrainstemSchedule.id == schedule_id,
            BrainstemSchedule.central_hub_id == hub.id,
            BrainstemSchedule.deleted_at.is_(None),
        ).with_for_update()
    )
    schedule = result.scalar_one_or_none()
    if schedule is None:
        raise NotFoundError(
            "central_hub.brainstem_schedule_not_found",
            "errors.central_hub.brainstem_schedule_not_found",
            f"Brainstem schedule '{schedule_id}' not found",
        )
    schedule.soft_delete()
    from app.services.collaboration_runs import cancel_due

    await cancel_due(db, schedule_id=schedule.id)
    await emit(
        SCHEDULE_CANCELLED,
        actor_type="user",
        actor_id=current_user.user_id,
        resource_type="brainstem_schedule",
        resource_id=schedule.id,
        payload={"enabled": False},
        session=db,
    )
    await db.commit()


# ---------------------------------------------------------------------------
# Cerebellum (1:1 central agent)
# ---------------------------------------------------------------------------


@router.get("/{workspace_id}/cerebellum", response_model=CerebellumOut)
async def read_cerebellum(
    workspace_id: str,
    db: DB,
    current_user: CurrentUserDep,
    x_organization_id: XOrgIdHeader = None,
) -> CerebellumOut:
    await require_workspace_permission(
        db,
        current_user.user_id,
        workspace_id,
        "can_view_workspace",
        x_organization_id=x_organization_id,
    )
    entity, instance = await _get_cerebellum_pair(db, workspace_id)
    await db.commit()
    await db.refresh(entity)
    await db.refresh(instance)
    return _cerebellum_out(entity, instance, workspace_id)


@router.patch("/{workspace_id}/cerebellum", response_model=CerebellumOut)
async def update_cerebellum(
    workspace_id: str,
    body: CerebellumUpdate,
    db: DB,
    current_user: CurrentUserDep,
    x_organization_id: XOrgIdHeader = None,
) -> CerebellumOut:
    await require_workspace_permission(
        db,
        current_user.user_id,
        workspace_id,
        "can_edit_workspace",
        x_organization_id=x_organization_id,
    )
    entity, instance = await _get_cerebellum_pair(db, workspace_id)
    for field, value in body.model_dump(exclude_unset=True).items():
        setattr(entity, field, value)
    await db.commit()
    await db.refresh(entity)
    await db.refresh(instance)
    return _cerebellum_out(entity, instance, workspace_id)


@router.post("/{workspace_id}/cerebellum/restart", response_model=CerebellumRestartOut)
async def restart_cerebellum(
    workspace_id: str,
    db: DB,
    current_user: CurrentUserDep,
    x_organization_id: XOrgIdHeader = None,
) -> CerebellumRestartOut:
    """Restart the cerebellum loop: re-deploy the workspace Instance.

    Drives the same pipeline as ``POST /instances/{id}/restart``
    (:func:`app.services.instance_restart.restart_instance_runtime`):
    scale-to-zero -> ``active_hash`` sync to ``entity.migration_hash`` ->
    ``instance.restarted`` audit event -> real deploy pipeline kick-off.
    """
    await require_workspace_permission(
        db,
        current_user.user_id,
        workspace_id,
        "can_operate_workspace",
        x_organization_id=x_organization_id,
    )
    entity, instance = await _get_cerebellum_pair(db, workspace_id)
    outcome = await restart_instance_runtime(
        db,
        instance=instance,
        entity=entity,
        triggered_by=current_user.user_id,
    )
    return CerebellumRestartOut(
        entity_id=entity.id,
        instance_id=instance.id,
        status=outcome.status_after,
        restarted_at=datetime.fromisoformat(outcome.restarted_at),
        old_hash=outcome.old_hash,
        new_hash=outcome.new_hash,
    )


def _cerebellum_out(
    entity: Entity, instance: Instance, workspace_id: str
) -> CerebellumOut:
    return CerebellumOut(
        entity_id=entity.id,
        instance_id=instance.id,
        workspace_id=workspace_id,
        name=entity.name,
        slug=entity.slug,
        preset_slug=entity.preset_slug,
        system_prompt=entity.system_prompt,
        status=instance.status,
        created_at=entity.created_at,
        updated_at=entity.updated_at,
    )


@router.post('/{workspace_id}/files/refresh')
async def refresh_files(workspace_id: str, db: DB, current_user: CurrentUserDep,
                        x_organization_id: XOrgIdHeader = None):
    await require_workspace_permission(db, current_user.user_id, workspace_id, 'can_edit_workspace',
                                       x_organization_id=x_organization_id)
    return await _refresh_files(db, workspace_id, current_user.user_id)


@router.get('/{workspace_id}/file-mutations/{mutation_id}')
async def file_mutation(workspace_id: str, mutation_id: str, db: DB, current_user: CurrentUserDep,
                         x_organization_id: XOrgIdHeader = None):
    await require_workspace_permission(db, current_user.user_id, workspace_id, 'can_view_workspace',
                                       x_organization_id=x_organization_id)
    try:
        uuid.UUID(mutation_id)
    except ValueError as exc:
        raise ValidationError('fornix.mutation_invalid', 'errors.fornix.mutation_invalid',
                              'Invalid mutation ID') from exc
    found = fornix_journal.records(workspace_id, mutation_id)
    if not found:
        raise NotFoundError('fornix.mutation_missing', 'errors.fornix.mutation_missing', 'Mutation not found')
    record = found[0]
    return {'mutation_id': record['id'], 'status': record['status'], 'error_code': record['error'],
            'file_id': record['file']['id']}
