from collections.abc import AsyncIterator, Callable
from typing import Annotated

from fastapi import Cookie, Depends, Request
from sqlalchemy.ext.asyncio import AsyncSession

from job_hunter.core.config import settings
from job_hunter.core.exceptions import UnauthorizedError
from job_hunter.core.security import ADMIN_COOKIE_NAME
from job_hunter.db.repo.calibration_repo import CalibrationRepository
from job_hunter.db.repo.pipeline_repo import PipelineRepository
from job_hunter.db.repo.profile_repo import ProfileRepository
from job_hunter.db.repo.vacancy_repo import VacancyRepository
from job_hunter.db.session import async_session_maker
from job_hunter.services.admin_auth_service import AdminAuthService
from job_hunter.services.calibration_service import CalibrationService
from job_hunter.services.pipeline_run_service import PipelineRunService
from job_hunter.services.profile_service import ProfileService
from job_hunter.services.vacancy_service import VacancyService


async def get_db_session() -> AsyncIterator[AsyncSession]:
    async with async_session_maker() as session:
        yield session


DbSessionDep = Annotated[AsyncSession, Depends(get_db_session)]


def get_service[RepoT, ServiceT](
    repo_cls: Callable[[AsyncSession], RepoT],
    service_cls: Callable[[RepoT], ServiceT],
) -> Callable[[AsyncSession], ServiceT]:
    def _factory(session: DbSessionDep) -> ServiceT:
        return service_cls(repo_cls(session))

    return _factory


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


get_vacancy_service = get_service(VacancyRepository, VacancyService)
get_calibration_service = get_service(CalibrationRepository, CalibrationService)
get_profile_service = get_service(ProfileRepository, ProfileService)
get_pipeline_run_service = get_service(PipelineRepository, PipelineRunService)

AdminAuthServiceDep = Annotated[AdminAuthService, Depends(get_admin_auth_service)]
RequireAdminDep = Annotated[None, Depends(require_admin)]
VacancyServiceDep = Annotated[VacancyService, Depends(get_vacancy_service)]
CalibrationServiceDep = Annotated[CalibrationService, Depends(get_calibration_service)]
ProfileServiceDep = Annotated[ProfileService, Depends(get_profile_service)]
PipelineRunServiceDep = Annotated[PipelineRunService, Depends(get_pipeline_run_service)]
