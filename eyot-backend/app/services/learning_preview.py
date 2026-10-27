"""Stateless signed distillation previews; never persist a second LLM generation."""
import hashlib
import hmac
from dataclasses import asdict
from datetime import datetime, timedelta, timezone

from fastapi.encoders import jsonable_encoder
from jose import JWTError, jwt
from sqlalchemy import select

from app.core.config import settings
from app.core.distillation import CapabilityCandidate, DistillResult
from app.core.gene_versions import content_hash
from app.models.memory import Memory
from app.schemas.learning import AggregatedMemoryCount
from app.services.config_upgrades import reject


def key():
    # Domain-separated key: a preview receipt cannot be used as an access token.
    return hmac.new(settings.JWT_SECRET.encode(), b"eyot-distillation-preview-v1", hashlib.sha256).hexdigest()


async def source(db, body, actor, entity_id):
    rows = await db.scalars(select(Memory).where(
        Memory.entity_id == entity_id, Memory.deleted_at.is_(None)).order_by(Memory.id))
    return {
        "actor": actor, "entity": entity_id,
        "request": content_hash(body.model_dump(mode="json", exclude={
            "request_key", "expected_hash", "snapshot_only", "preview_token"})),
        "source": content_hash({"configuration": db.info["learning_operation"]["source_hash"],
            "memory": [{"id": m.id, "kind": m.kind, "key": m.key, "content": m.content} for m in rows]}),
    }


def issue(context, result, engine, warnings):
    return jwt.encode({**context, "exp": datetime.now(timezone.utc) + timedelta(minutes=15),
        "result": jsonable_encoder(asdict(result)), "engine": engine, "warnings": warnings}, key(), algorithm="HS256")


def restore(token, context):
    try:
        value = jwt.decode(token, key(), algorithms=["HS256"])
    except JWTError as exc:
        raise reject("preview_stale", "Preview expired or was modified; preview again") from exc
    if any(value.get(k) != v for k, v in context.items()):
        raise reject("preview_stale", "Learning source or request changed; preview again")
    payload = value["result"]
    payload["capability_candidates"] = [CapabilityCandidate(**c) for c in payload["capability_candidates"]]
    payload["aggregated_memory"] = AggregatedMemoryCount(**payload["aggregated_memory"])
    return DistillResult(**payload), value["engine"], value["warnings"]
