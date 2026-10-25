"""Per-instance credentials shared by HTTP and Tunnel authentication."""

from dataclasses import dataclass
from secrets import compare_digest, token_urlsafe

from sqlalchemy.ext.asyncio import AsyncSession

from app.core.errors import EyotError, ForbiddenError, UnauthorizedError
from app.core.resource_scope import load_resource_scope
from app.models.instance import Instance


@dataclass(frozen=True)
class InstanceIdentity:
    instance_id: str
    workspace_id: str
    organization_id: str

    def require(self, *, instance_id: str | None = None, workspace_id: str | None = None) -> None:
        if (instance_id is not None and instance_id != self.instance_id) or (
            workspace_id is not None and workspace_id != self.workspace_id
        ):
            raise ForbiddenError(
                "internal.identity_mismatch", "errors.internal.identity_mismatch", "Instance identity mismatch"
            )


def new_instance_token() -> str:
    return token_urlsafe(32)


async def authenticate_instance(db: AsyncSession, instance_id: str, token: str) -> InstanceIdentity:
    invalid = UnauthorizedError(
        "internal.credentials_invalid", "errors.internal.credentials_invalid", "Invalid instance credentials"
    )
    if not instance_id or not token:
        raise invalid
    instance = await db.get(Instance, instance_id)
    if (
        instance is None or instance.deleted_at is not None
        or instance.status in {"deleting", "failed"} or not instance.proxy_token
        or not compare_digest(token.encode(), instance.proxy_token.encode())
    ):
        raise invalid
    try:
        scope = await load_resource_scope(db, "instance", instance_id)
    except EyotError:
        raise invalid from None
    return InstanceIdentity(instance_id, scope.workspace_id, scope.organization_id)


async def disconnect_instance(instance_id: str) -> None:
    from app.services.tunnel.tunnel_hub import tunnel_hub

    await tunnel_hub.disconnect(instance_id)
