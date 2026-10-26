"""Fault injection across filesystem intent, application, index and restart."""
import os
from pathlib import Path
from uuid import uuid4

import pytest
from sqlalchemy import select
from sqlalchemy.exc import SQLAlchemyError

from app.core.config import settings
from app.models.central_hub import CentralHub, FornixFile, Vault, VaultEntry
from app.services import fornix_journal as journal
from app.services import fornix_sync as fs
from app.services.execution_store import utcnow


@pytest.fixture(autouse=True)
def private_files(tmp_path, monkeypatch):
    monkeypatch.setattr(settings, 'FORNIX_ROOT', str(tmp_path / 'shared-root'))


async def fixture(db, instance_factory):
    instance = await instance_factory()
    identity = instance.id, instance.workspace_id
    await db.commit()
    hub = CentralHub(workspace_id=identity[1])
    db.add(hub)
    await db.flush()
    file = FornixFile(workspace_id=identity[1], central_hub_id=hub.id, name='actual.md',
        storage_key=str(uuid4()), content='actual bytes', is_directory=False, uploader_instance_id=identity[0])
    db.add(file)
    await db.flush()
    return identity, file


@pytest.mark.asyncio
@pytest.mark.parametrize('applied', [False, True])
async def test_restart_recovers_prepared_or_applied_write_without_changing_identity(session, instance_factory, applied):
    (actor, workspace), file = await fixture(session, instance_factory)
    record = journal.begin(workspace, 'write', file=file, destination=[None,file.name], content=file.content)
    if applied:
        journal.apply(record)
    file_id = file.id
    await session.rollback()
    result = await journal.refresh(session, workspace, instance_id=actor)
    assert result['recovered_mutations'] == 1
    assert fs.sync_read(workspace, None, 'actual.md') == 'actual bytes'
    restored = await session.get(FornixFile, file_id)
    assert restored and restored.content == 'actual bytes'
    assert journal.records(workspace, record['id'])[0]['status'] == 'indexed'
    await journal.refresh(session, workspace, instance_id=actor)
    assert len(list(await session.scalars(select(FornixFile).where(FornixFile.deleted_at.is_(None))))) == 1


@pytest.mark.asyncio
async def test_commit_failure_returns_pending_then_rebuilds_index(session, instance_factory, monkeypatch):
    (actor, workspace), file = await fixture(session, instance_factory)
    record = journal.begin(workspace, 'write', file=file, destination=[None,file.name], content=file.content)
    journal.apply(record)
    original = session.commit
    async def failure():
        raise SQLAlchemyError('injected index commit failure')
    monkeypatch.setattr(session, 'commit', failure)
    response = await journal.commit_mutation(session, record)
    assert response.status_code == 202 and b'pending_index' in response.body
    assert fs.sync_read(workspace, None, 'actual.md') == 'actual bytes'
    monkeypatch.setattr(session, 'commit', original)
    await journal.refresh(session, workspace, instance_id=actor)
    assert (await session.get(FornixFile, record['file']['id'])).deleted_at is None


@pytest.mark.asyncio
async def test_native_changes_are_truth_and_partial_scan_does_not_delete_index(session, instance_factory, tmp_path):
    (actor, workspace), file = await fixture(session, instance_factory)
    fs.sync_write(workspace, None, file.name, content='native original', is_directory=False)
    await session.commit()
    fs.sync_write(workspace, None, file.name, content='native newer', is_directory=False)
    fs.sync_write(workspace, None, 'unindexed.md', content='new deliverable', is_directory=False)
    await journal.refresh(session, workspace, instance_id=actor)
    assert (await session.get(FornixFile, file.id)).content == 'native newer'
    active = list(await session.scalars(select(FornixFile).where(FornixFile.deleted_at.is_(None))))
    assert len(active) == 2
    # A symlink makes the scan incomplete. No subset may erase valid rows.
    outside = tmp_path / 'outside'
    outside.write_text('outside sentinel')
    os.symlink(outside, Path(fs.mirror_root(workspace)) / 'unsafe')
    with pytest.raises(ValueError):
        await journal.refresh(session, workspace, instance_id=actor)
    await session.rollback()
    assert len(list(await session.scalars(select(FornixFile).where(FornixFile.deleted_at.is_(None))))) == 2
    assert outside.read_text() == 'outside sentinel'


@pytest.mark.asyncio
async def test_delete_preserves_content_outside_shared_mount_and_recovers_soft_delete(session, instance_factory):
    (actor, workspace), file = await fixture(session, instance_factory)
    fs.sync_write(workspace, None, file.name, content=file.content, is_directory=False)
    await session.commit()
    name = file.name
    file.soft_delete()
    record = journal.begin(workspace, 'remove', file=file, source=[None,name])
    journal.apply(record)
    await session.rollback()
    assert not Path(fs.mirror_root(workspace), name).exists()
    with fs.state_fd(workspace, 'trash') as trash:
        fd = os.open(record['id'], os.O_RDONLY | os.O_NOFOLLOW, dir_fd=trash)
        with os.fdopen(fd) as source:
            assert source.read() == 'actual bytes'
    await journal.refresh(session, workspace, instance_id=actor)
    assert (await session.get(FornixFile, record['file']['id'])).deleted_at is not None


@pytest.mark.asyncio
async def test_failed_filesystem_write_is_not_replayed_after_error(session, instance_factory, monkeypatch):
    (actor, workspace), file = await fixture(session, instance_factory)
    record = journal.begin(workspace, 'write', file=file, destination=[None,file.name], content='must not appear')
    original = fs.sync_write
    def failure(*args, **kwargs):
        raise OSError('injected disk failure before effect')
    monkeypatch.setattr(fs, 'sync_write', failure)
    with pytest.raises(OSError):
        journal.apply(record)
    assert record['status'] == 'failed'
    await session.rollback()
    monkeypatch.setattr(fs, 'sync_write', original)
    await journal.refresh(session, workspace, instance_id=actor)
    assert not Path(fs.mirror_root(workspace), 'actual.md').exists()


@pytest.mark.asyncio
async def test_archive_database_failure_retains_bytes_and_recovers_vault(session, instance_factory):
    (actor, workspace), file = await fixture(session, instance_factory)
    fs.sync_write(workspace, None, file.name, content='source truth', is_directory=False)
    vault = Vault(workspace_id=workspace)
    session.add(vault)
    await session.flush()
    await session.commit()
    entry = VaultEntry(vault_id=vault.id, source_type='fornix_file', source_ref=file.id,
                       archived_key=file.storage_key, archived_at=utcnow(),
                       value={'name': file.name, 'parent_path': None,
                              'content': fs.sync_read(workspace,None,file.name)})
    session.add(entry)
    file.soft_delete()
    await session.flush()
    record = journal.begin(workspace, 'remove', file=file, vault=entry, source=[None,file.name])
    journal.apply(record)
    await session.rollback()
    await journal.refresh(session, workspace, instance_id=actor)
    restored_entry = await session.get(VaultEntry, record['vault']['id'])
    assert restored_entry.value['content'] == 'source truth'
    assert (await session.get(FornixFile, record['file']['id'])).deleted_at is not None
    # Restoring uses a fresh intent; losing its commit must not lose either source.
    source = await session.get(FornixFile, record['file']['id'])
    source.deleted_at = None
    restored_entry.soft_delete()
    restore = journal.begin(workspace, 'write', file=source, vault=restored_entry,
                            destination=[None,source.name], content=restored_entry.value['content'])
    journal.apply(restore)
    await session.rollback()
    await journal.refresh(session, workspace, instance_id=actor)
    assert fs.sync_read(workspace,None,'actual.md') == 'source truth'
    assert (await session.get(VaultEntry, restore['vault']['id'])).deleted_at is not None


@pytest.mark.asyncio
async def test_fsync_failure_after_effect_can_be_reconciled(session, instance_factory, monkeypatch):
    (actor, workspace), file = await fixture(session, instance_factory)
    record = journal.begin(workspace,'write',file=file,destination=[None,file.name],content=file.content)
    original = fs.sync_write
    def applied_then_error(*args, **kwargs):
        original(*args, **kwargs)
        raise OSError('injected lost fsync confirmation')
    monkeypatch.setattr(fs,'sync_write',applied_then_error)
    with pytest.raises(OSError):
        journal.apply(record)
    assert record['status'] == 'fs_applied'
    await session.rollback()
    monkeypatch.setattr(fs,'sync_write',original)
    await journal.refresh(session,workspace,instance_id=actor)
    assert fs.sync_read(workspace,None,'actual.md') == 'actual bytes'


@pytest.mark.asyncio
async def test_missing_mount_never_erases_existing_index(session, instance_factory):
    (actor, workspace), file = await fixture(session, instance_factory)
    await session.commit()
    with pytest.raises(Exception, match='filesystem is unavailable'):
        await journal.refresh(session, workspace, instance_id=actor)
    await session.rollback()
    assert len(list(await session.scalars(select(FornixFile).where(FornixFile.deleted_at.is_(None))))) == 1
