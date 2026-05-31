import uuid

from fastapi import Depends, Request
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from sqlalchemy.ext.asyncio import AsyncSession

from app.common.exceptions import AppException
from app.database.session import get_db_session
from app.models.models import User
from app.services.auth_service import AuthService, decode_access_token

security = HTTPBearer(auto_error=False)


async def get_current_user(
    credentials: HTTPAuthorizationCredentials | None = Depends(security),
    session: AsyncSession = Depends(get_db_session),
) -> User:
    """Extract and validate JWT from Authorization header. Returns the authenticated User."""
    if not credentials:
        raise AppException("Not authenticated", status_code=401)

    payload = decode_access_token(credentials.credentials)
    user_id = payload.get("sub")
    if not user_id:
        raise AppException("Invalid token payload", status_code=401)

    auth_service = AuthService(session)
    return await auth_service.get_current_user(uuid.UUID(user_id))


async def get_optional_user(
    credentials: HTTPAuthorizationCredentials | None = Depends(security),
    session: AsyncSession = Depends(get_db_session),
) -> User | None:
    """Same as get_current_user but returns None if no token is provided."""
    if not credentials:
        return None

    try:
        payload = decode_access_token(credentials.credentials)
        user_id = payload.get("sub")
        if not user_id:
            return None
        auth_service = AuthService(session)
        return await auth_service.get_current_user(uuid.UUID(user_id))
    except AppException:
        return None


async def get_admin_user(
    user: User = Depends(get_current_user),
) -> User:
    """Require the current user to be an admin."""
    if not user.is_admin:
        raise AppException("Admin access required", status_code=403)
    return user
