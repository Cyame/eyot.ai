"""Short-lived authorization sessions for long-lived response streams."""

from app.core.db import get_session_factory
from app.core.errors import EyotError
from app.core.permissions import require_workspace_permission


async def stream_access_allowed(user_id: str, workspace_id: str, organization_id: str | None = None,
                                 token: str | None = None) -> bool:
    try:
        if token:
            from app.core.config import settings
            from app.core.security import decode_token

            try:
                if decode_token(token, settings.JWT_SECRET).get("sub") != user_id:
                    return False
            except Exception:
                return False
        async with get_session_factory()() as db:
            await require_workspace_permission(
                db, user_id, workspace_id, "can_view_workspace", x_organization_id=organization_id
            )
        return True
    except EyotError:
        return False
