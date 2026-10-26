"""Fsync intents and recoverable content; the database is only an index."""
import base64
import hashlib
import inspect
import json
import os
import stat
from datetime import datetime
from functools import wraps
from uuid import uuid4

from fastapi.responses import JSONResponse
from sqlalchemy import select
from sqlalchemy.exc import SQLAlchemyError

from app.core.errors import EyotError
from app.models.central_hub import CentralHub, FornixFile, Vault, VaultEntry
from app.models.instance import Instance
from app.models.workspace import Membership, Workspace
from app.services import fornix_sync as fs
from app.services.execution_store import conflict, utcnow


def _atomic(directory: int, name: str, data: bytes) -> None:
    temporary = str(uuid4()) + '.tmp'
    fd = os.open(temporary, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW, 0o600, dir_fd=directory)
    try:
        with os.fdopen(fd, 'wb') as file:
            file.write(data)
            file.flush()
            os.fsync(file.fileno())
        os.rename(temporary, name, src_dir_fd=directory, dst_dir_fd=directory)
        os.fsync(directory)
    finally:
        try:
            os.unlink(temporary, dir_fd=directory)
        except FileNotFoundError:
            pass


def save(workspace_id, record):
    with fs.state_fd(workspace_id, 'journal') as directory:
        _atomic(directory, record['id'] + '.json', json.dumps(record).encode())


def records(workspace_id, mutation_id=None):
    with fs.state_fd(workspace_id, 'journal') as directory:
        result = []
        for name in sorted(os.listdir(directory)):
            if not name.endswith('.json'):
                continue
            if mutation_id and name != mutation_id + '.json':
                continue
            fd = os.open(name, os.O_RDONLY | os.O_NOFOLLOW, dir_fd=directory)
            with os.fdopen(fd, 'r') as file:
                result.append(json.load(file))
        return sorted(result, key=lambda r: (r['created_at'], r['id']))


def fingerprint(workspace_id, parent, name):
    try:
        with fs._parent_fd(workspace_id, parent, create=False) as directory:
            metadata = fs._entry_stat(directory, name)
        return {'inode': metadata.st_ino, 'device': metadata.st_dev,
                'sha256': None if stat.S_ISDIR(metadata.st_mode)
                else hashlib.sha256(fs.read_bytes(workspace_id, parent, name)).hexdigest()}
    except FileNotFoundError:
        return None


def row_data(row):
    if row is None:
        return None
    result = {}
    for column in row.__table__.columns:
        value = getattr(row, column.name)
        result[column.name] = value.isoformat() if isinstance(value, datetime) else value
    return result


def begin(workspace_id, action, *, file, source=None, destination=None, content=None,
          vault=None, mutation_id=None, db=None):
    mutation_id = mutation_id or str(uuid4())
    current = records(workspace_id, mutation_id)
    if current:
        return current[0]
    record = {'id': mutation_id, 'created_at': utcnow().isoformat(), 'action': action, 'status': 'prepared',
              'workspace_id': workspace_id, 'file': row_data(file), 'vault': row_data(vault),
              'source': source, 'destination': destination,
              'content': base64.b64encode(content.encode() if isinstance(content, str) else content or b'').decode(),
              'before': fingerprint(workspace_id, *(source or destination)), 'error': None}
    save(workspace_id, record)
    if db is not None:
        db.info['fornix_mutation'] = record
    return record


def apply(record):
    try:
        return _apply(record)
    except EyotError:
        record['status'] = 'conflict'
        record['error'] = 'fornix.file_changed'
        save(record['workspace_id'], record)
        raise
    except OSError as exc:
        # Atomic mutations have only an old or a new state. Retain intent
        # after an uncertain/fsync failure; a proven no-effect failure must
        # never spring back to life after a 500 response.
        current = fingerprint(record['workspace_id'], *(record['source'] or record['destination']))
        if current == record['before']:
            record['status'] = 'failed'
        elif record['action'] == 'write' and current and current['sha256'] == hashlib.sha256(
                base64.b64decode(record['content'])).hexdigest():
            record['status'] = 'fs_applied'
        record['error'] = type(exc).__name__
        save(record['workspace_id'], record)
        raise


def _apply(record):
    """Safe to repeat after a crash; changed content becomes an explicit conflict."""
    if record['status'] in {'fs_applied', 'indexed'}:
        return
    workspace_id = record['workspace_id']
    action = record['action']
    source, destination = record['source'], record['destination']
    before = record['before']
    if action == 'write':
        content = base64.b64decode(record['content'])
        current = fingerprint(workspace_id, *destination)
        desired = hashlib.sha256(content).hexdigest()
        is_directory = record['file']['is_directory']
        if current and (current['sha256'] == desired or (is_directory and current['sha256'] is None)):
            pass
        else:
            if current != before:
                raise conflict('file_changed', 'File changed after the mutation was prepared')
            if current and not is_directory:
                with fs.state_fd(workspace_id, 'trash') as trash:
                    _atomic(trash, record['id'] + '-before', fs.read_bytes(workspace_id, *destination))
            fs.sync_write(workspace_id, *destination, content=content, is_directory=is_directory)
    elif action == 'move':
        current = fingerprint(workspace_id, *source)
        target = fingerprint(workspace_id, *destination)
        if current is None and target and before and target['inode'] == before['inode']:
            pass
        else:
            if current != before or target is not None:
                raise conflict('file_changed', 'Move source or destination changed')
            fs.sync_move(workspace_id, *source, *destination)
    elif action == 'remove':
        current = fingerprint(workspace_id, *source)
        if current and current != before:
            raise conflict('file_changed', 'Removal source changed')
        fs.sync_remove(workspace_id, *source, trash_key=record['id'])
    else:
        raise ValueError('Unknown file mutation')
    record['status'] = 'fs_applied'
    save(workspace_id, record)


def indexed(record):
    record['status'] = 'indexed'
    save(record['workspace_id'], record)


async def commit_mutation(db, record):
    try:
        await db.commit()
    except SQLAlchemyError:
        await db.rollback()
        return JSONResponse({'mutation_id': record['id'], 'status': 'pending_index', 'recoverable': True},
                            status_code=202)
    try:
        indexed(record)
    except OSError:
        return JSONResponse({'mutation_id': record['id'], 'status': 'pending_index', 'recoverable': True},
                            status_code=202)
    return None


async def _restore_index(db, record, hub):
    data = dict(record['file'])
    file = await db.get(FornixFile, data['id'])
    if file is None:
        file = FornixFile(id=data['id'], workspace_id=record['workspace_id'], central_hub_id=hub.id,
                          storage_key=data['storage_key'], name=data['name'])
        db.add(file)
    for key in ('name','parent_path','is_directory','content_type','file_size','content',
                'uploader_user_id','uploader_instance_id'):
        setattr(file, key, data[key])
    file.deleted_at = datetime.fromisoformat(data['deleted_at']) if data['deleted_at'] else None
    await move_descendants(db, record)
    if record['vault']:
        data = dict(record['vault'])
        vault = await db.scalar(select(Vault).where(
            Vault.workspace_id == record['workspace_id'], Vault.deleted_at.is_(None)))
        if vault is None:
            vault = Vault(id=data['vault_id'], workspace_id=record['workspace_id'])
            db.add(vault)
            await db.flush()
        entry = await db.get(VaultEntry, data['id'])
        if entry is None:
            entry = VaultEntry(id=data['id'], vault_id=vault.id, source_type=data['source_type'])
            db.add(entry)
        for key in ('source_type','source_ref','archived_key','value'):
            setattr(entry, key, data[key])
        entry.archived_at = datetime.fromisoformat(data['archived_at']) if data['archived_at'] else utcnow()
        entry.deleted_at = datetime.fromisoformat(data['deleted_at']) if data['deleted_at'] else None
    await db.flush()


async def move_descendants(db, record):
    if record['action'] != 'move' or not record['file']['is_directory']:
        return
    source, target = record['source'], record['destination']
    old = f"{source[0] or ''}/{source[1]}"
    new = f"{target[0] or ''}/{target[1]}"
    for row in await db.scalars(select(FornixFile).where(
        FornixFile.workspace_id == record['workspace_id'], FornixFile.deleted_at.is_(None),
    )):
        if row.parent_path == old or (row.parent_path or '').startswith(old + '/'):
            row.parent_path = new + row.parent_path[len(old):]


async def lock_workspace(db, workspace_id):
    return await db.scalar(select(Workspace).where(Workspace.id == workspace_id,
                           Workspace.deleted_at.is_(None)).with_for_update())


async def refresh(db, workspace_id, *, user_id=None, instance_id=None):
    """Reconcile intents and scan completely before changing any index rows."""
    if await lock_workspace(db, workspace_id) is None:
        raise conflict('workspace_missing', 'Workspace is unavailable')
    has_index = await db.scalar(select(FornixFile.id).where(
        FornixFile.workspace_id == workspace_id, FornixFile.deleted_at.is_(None),
    ).limit(1))
    try:
        with fs._parent_fd(workspace_id, None, create=False):
            pass
    except FileNotFoundError as exc:
        if has_index:
            raise EyotError('fornix.mount_unavailable', 'errors.fornix.mount_unavailable',
                            'Indexed filesystem is unavailable; index retained', status_code=503) from exc
    pending = [r for r in records(workspace_id) if r['status'] in {'prepared', 'fs_applied'}]
    for record in pending:
        apply(record)
    actual = fs.scan(workspace_id)  # Raises on partial scans: never soft-delete from partial evidence.
    hub = await db.scalar(select(CentralHub).where(CentralHub.workspace_id == workspace_id,
                                                  CentralHub.deleted_at.is_(None)))
    if hub is None:
        hub = CentralHub(workspace_id=workspace_id)
        db.add(hub)
        await db.flush()
    for record in pending:
        await _restore_index(db, record, hub)
    if not user_id and not instance_id:
        instance_id = await db.scalar(select(Instance.id).where(Instance.workspace_id == workspace_id,
                                                                Instance.deleted_at.is_(None)).limit(1))
        if not instance_id:
            user_id = await db.scalar(select(Membership.user_id).where(Membership.workspace_id == workspace_id,
                            Membership.user_id.is_not(None), Membership.deleted_at.is_(None)).limit(1))
    indexed_rows = list(await db.scalars(select(FornixFile).where(FornixFile.workspace_id == workspace_id,
                                                                FornixFile.deleted_at.is_(None))))
    by_path = {(row.parent_path, row.name): row for row in indexed_rows}
    seen = set()
    for metadata in actual:
        key = (metadata['parent_path'], metadata['name'])
        seen.add(key)
        row = by_path.get(key)
        if row is None:
            if not user_id and not instance_id:
                raise conflict('index_actor_missing', 'No authenticated index actor is available')
            row = FornixFile(workspace_id=workspace_id, central_hub_id=hub.id, storage_key=str(uuid4()),
                name=metadata['name'], parent_path=metadata['parent_path'], uploader_user_id=user_id,
                uploader_instance_id=instance_id if not user_id else None)
            db.add(row)
        row.content, row.file_size = metadata['content'], metadata['file_size']
        row.is_directory = metadata['is_directory']
    for key, row in by_path.items():
        if key not in seen:
            row.soft_delete()
    await db.commit()
    for record in pending:
        indexed(record)
    return {'status': 'indexed', 'files': len(actual), 'recovered_mutations': len(pending)}


def guard(function):
    signature = inspect.signature(function, eval_str=True)
    @wraps(function)
    async def wrapped(*args, **kwargs):
        db = signature.bind(*args, **kwargs).arguments['db']
        db.info.pop('fornix_mutation', None)
        try:
            return await function(*args, **kwargs)
        except Exception as exc:
            record = db.info.get('fornix_mutation')
            if record is None or (not isinstance(exc, SQLAlchemyError) and record['status'] != 'fs_applied'):
                raise
            await db.rollback()
            return JSONResponse({'mutation_id': record['id'], 'status': 'pending_index', 'recoverable': True},
                                status_code=202)
        finally:
            db.info.pop('fornix_mutation', None)
    wrapped.__signature__ = signature
    return wrapped
