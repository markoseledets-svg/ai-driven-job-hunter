from collections.abc import AsyncIterator
from typing import Annotated

from fastapi import Cookie, Depends, Request
from sqlalchemy.ext.asyncio import AsyncSession

from job_hunter.core.config import settings
from job_hunter.core.exceptions import UnauthorizedError
from job_hunter.core.security import ADMIN_COOKIE_NAME
from job_hunter.db.session import async_session_maker
from job_hunter.services.admin_auth_service import AdminAuthService


async def get_db_session() -> AsyncIterator[AsyncSession]:
    async with async_session_maker() as session:
        yield session


def get_admin_auth_service() -> AdminAuthService:
    return AdminAuthService(
        admin_username=settings.admin_user_login,
        admin_password_hash=settings.admin_user_password_hash,
        session_secret=settings.admin_session_secret,
        ttl_seconds=settings.admin_session_ttl_seconds,
        refresh_window_seconds=settings.admin_session_refresh_window,
    )


def require_admin(
    request: Request,
    service: Annotated[AdminAuthService, Depends(get_admin_auth_service)],
    admin_session_token: Annotated[str | None, Cookie(alias=ADMIN_COOKIE_NAME)] = None,
) -> None:
    if not admin_session_token:
        raise UnauthorizedError("Authentication required")

    refreshed = service.verify_session(admin_session_token)
    if refreshed is not None:
        request.state.refreshed_admin_token = refreshed
