import logging
from typing import Annotated

from fastapi import APIRouter, Cookie, Request, Response

from job_hunter.core.config import settings
from job_hunter.core.security import (
    ADMIN_COOKIE_NAME,
    OTP_COOKIE_NAME,
    delete_auth_cookies,
    set_auth_cookies,
)
from job_hunter.schemas.admin_auth_schemas import (
    AuthStatusResponse,
    BaseAuthModel,
    LoginResponse,
    OtpModel,
)
from job_hunter.web.dependencies import (
    AdminAuthServiceDep,
    LoginRateLimitDep,
    OtpRateLimitDep,
    RequireAdminDep,
)

logger = logging.getLogger(__name__)
router = APIRouter(prefix="/auth", tags=["Admin Auth"])


@router.post("/login", response_model=LoginResponse)
def login(
    response: Response,
    auth_data: BaseAuthModel,
    service: AdminAuthServiceDep,
    _: LoginRateLimitDep,
) -> LoginResponse:
    token = service.verify_admin_login(auth_data)
    set_auth_cookies(
        key=OTP_COOKIE_NAME,
        response=response,
        token=token,
        token_ttl=settings.otp_token_ttl,
        is_secure=settings.is_production,
        path="/api/auth",
    )
    return LoginResponse(otp_required=True)


@router.post("/verify-otp", response_model=AuthStatusResponse)
def verify_otp(
    response: Response,
    service: AdminAuthServiceDep,
    otp_data: OtpModel,
    _: OtpRateLimitDep,
    otp_session_token: Annotated[str | None, Cookie(alias=OTP_COOKIE_NAME)] = None,
) -> AuthStatusResponse:
    token = service.verify_admin_otp(otp=otp_data.otp, token=otp_session_token)
    delete_auth_cookies(
        response=response,
        is_secure=settings.is_production,
        key=OTP_COOKIE_NAME,
        path="/api/auth",
    )
    set_auth_cookies(
        response=response,
        token=token,
        token_ttl=settings.admin_session_ttl_seconds,
        is_secure=settings.is_production,
        key=ADMIN_COOKIE_NAME,
        path="/",
    )
    return AuthStatusResponse(authenticated=True)


@router.post("/logout", response_model=AuthStatusResponse)
def logout(
    request: Request,
    response: Response,
    service: AdminAuthServiceDep,
    _: RequireAdminDep,
    admin_session_token: Annotated[str | None, Cookie(alias=ADMIN_COOKIE_NAME)] = None,
) -> AuthStatusResponse:
    refreshed = getattr(request.state, "refreshed_admin_token", None)
    service.revoke_session(admin_session_token)
    if isinstance(refreshed, str):
        service.revoke_session(refreshed)
    request.state.refreshed_admin_token = None
    delete_auth_cookies(response=response, is_secure=settings.is_production)
    logger.info("Admin signed out", extra={"category": "auth"})
    return AuthStatusResponse(authenticated=False)


@router.get("/me", response_model=AuthStatusResponse)
def me(
    _: RequireAdminDep,
) -> AuthStatusResponse:
    return AuthStatusResponse(authenticated=True)
