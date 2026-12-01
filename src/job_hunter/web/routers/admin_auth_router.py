from typing import Annotated

from fastapi import APIRouter, Depends, Request, Response

from job_hunter.core.config import settings
from job_hunter.core.security import delete_auth_cookies, set_auth_cookies
from job_hunter.schemas.admin_auth_schemas import AuthStatusResponse, BaseAuthModel
from job_hunter.services.admin_auth_service import AdminAuthService
from job_hunter.web.dependencies import get_admin_auth_service, require_admin

router = APIRouter(prefix="/auth", tags=["Admin Auth"])


@router.post("/login", response_model=AuthStatusResponse)
def login(
    response: Response,
    auth_data: BaseAuthModel,
    service: Annotated[AdminAuthService, Depends(get_admin_auth_service)],
) -> AuthStatusResponse:
    token = service.verify_admin_login(auth_data)
    set_auth_cookies(
        response=response,
        token=token,
        token_ttl=settings.admin_session_ttl_seconds,
        is_secure=settings.is_production,
    )
    return AuthStatusResponse(authenticated=True)


@router.post("/logout", response_model=AuthStatusResponse)
def logout(
    request: Request,
    response: Response,
    _: Annotated[None, Depends(require_admin)],
) -> AuthStatusResponse:
    request.state.refreshed_admin_token = None
    delete_auth_cookies(response=response, is_secure=settings.is_production)
    return AuthStatusResponse(authenticated=False)


@router.get("/me", response_model=AuthStatusResponse)
def me(
    _: Annotated[None, Depends(require_admin)],
) -> AuthStatusResponse:
    return AuthStatusResponse(authenticated=True)
