"""Authenticated shared writes use the same journal as user file mutations."""
from uuid import NAMESPACE_URL, uuid4, uuid5

from sqlalchemy import select

from app.core.errors import ConflictError, EyotError
from app.core.events import emit
from app.core.fornix_paths import split_file_path
from app.models.central_hub import CentralHub, FornixFile
from app.services import fornix_journal as journal
from app.services.execution_store import conflict


@journal.guard
async def write_shared(db, body, instance, *, allow_update=False, operation_id=None):
    try:
        parent, name = split_file_path(body.path)
    except ValueError as exc:
        raise EyotError('fornix.path_invalid', 'errors.fornix.path_invalid',
                        'Unsafe shared path', status_code=422) from exc
    mutation_id = str(uuid5(NAMESPACE_URL, f'hub_write:{instance.id}:{operation_id}')) if operation_id else str(uuid4())
    prior = journal.records(body.workspace_id, mutation_id)
    if prior:
        import base64
        record = prior[0]
        if record['destination'] != [parent, name] or base64.b64decode(record['content']).decode() != body.content:
            raise conflict('idempotency_conflict', 'Tool operation ID was reused with different content')
        if record['status'] == 'indexed':
            return {'file_id': record['file']['id'], 'path': body.path, 'scope': 'shared',
                    'mirrored': True, 'mutation_id': mutation_id, 'status': 'indexed'}
        raise conflict('index_pending', 'The prior operation must be reconciled before retrying')
    file = await db.scalar(select(FornixFile).where(FornixFile.workspace_id == body.workspace_id,
        FornixFile.parent_path == parent, FornixFile.name == name, FornixFile.deleted_at.is_(None)))
    if file and (not allow_update or file.is_directory):
        raise ConflictError('central_hub.fornix.duplicate_path', 'errors.central_hub.fornix.duplicate_path',
                            'Shared destination already exists')
    created = file is None
    hub = await db.scalar(select(CentralHub).where(CentralHub.workspace_id == body.workspace_id,
                                                  CentralHub.deleted_at.is_(None)))
    if hub is None:
        hub = CentralHub(workspace_id=body.workspace_id)
        db.add(hub)
        await db.flush()
    if file is None:
        file = FornixFile(workspace_id=body.workspace_id, central_hub_id=hub.id, name=name, parent_path=parent,
                          storage_key=str(uuid4()), is_directory=False, uploader_instance_id=instance.id)
        db.add(file)
    file.content, file.file_size = body.content, len(body.content.encode())
    await db.flush()
    record = journal.begin(body.workspace_id, 'write', file=file, db=db,
                           destination=[parent, name], content=body.content, mutation_id=mutation_id)
    journal.apply(record)
    await emit('fornix.file_created' if created else 'fornix.file_updated', actor_type='instance', actor_id=instance.id,
               resource_type='fornix_file', resource_id=file.id,
               payload={'workspace_id': body.workspace_id, 'path': body.path, 'mutation_id': record['id']}, session=db)
    pending = await journal.commit_mutation(db, record)
    if pending is not None:
        return pending
    return {'file_id': file.id, 'path': body.path, 'scope': 'shared', 'mirrored': True,
            'mutation_id': record['id'], 'status': 'indexed'}
