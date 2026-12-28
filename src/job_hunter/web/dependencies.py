import asyncio
import hmac
import logging
from collections.abc import AsyncIterator, Callable
from typing import Annotated

import httpx
from fastapi import Cookie, Depends, Header, Request
from sqlalchemy.ext.asyncio import AsyncSession

from job_hunter.ai.gemini_client import GeminiScorer
from job_hunter.core.config import settings
from job_hunter.core.exceptions import ServiceUnavailableError, UnauthorizedError
from job_hunter.core.rate_limit import check_rate_limit, extract_client_ip
from job_hunter.core.security import ADMIN_COOKIE_NAME
from job_hunter.core.store import TTLStore
from job_hunter.db.repo.calibration_repo import CalibrationRepository
from job_hunter.db.repo.demo_quota_repo import DemoQuotaRepository
from job_hunter.db.repo.pipeline_repo import PipelineRepository
from job_hunter.db.repo.profile_repo import ProfileRepository
from job_hunter.db.repo.vacancy_repo import VacancyRepository
from job_hunter.db.session import async_session_maker
from job_hunter.notifications.telegram_sender import TelegramAlertSender
from job_hunter.services.admin_auth_service import AdminAuthService
from job_hunter.services.calibration_service import CalibrationService
from job_hunter.services.pipeline_run_service import PipelineRunService
from job_hunter.services.profile_service import ProfileService
from job_hunter.services.public_fit_service import PublicFitService
from job_hunter.services.public_service import PublicService
from job_hunter.services.telegram_webhook_service import TelegramWebhookService
from job_hunter.services.vacancy_service import VacancyService

logger = logging.getLogger(__name__)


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


def get_auth_store(request: Request) -> TTLStore:
    store = getattr(request.app.state, "auth_store", None)
    if not isinstance(store, TTLStore):
        store = TTLStore(maxsize=1000)
        request.app.state.auth_store = store
    return store


AuthStoreDep = Annotated[TTLStore, Depends(get_auth_store)]


def get_admin_auth_service(auth_store: AuthStoreDep) -> AdminAuthService:
    return AdminAuthService(
        admin_username=settings.admin_user_login,
        admin_password_hash=settings.admin_user_password_hash,
        session_secret=settings.admin_session_secret,
        ttl_seconds=settings.admin_session_ttl_seconds,
        refresh_window_seconds=settings.admin_session_refresh_window,
        max_session_lifetime_seconds=settings.admin_session_max_lifetime_seconds,
        otp_session_secret=settings.otp_session_secret,
        otp_secret=settings.otp_secret,
        otp_token_ttl=settings.otp_token_ttl,
        max_otp_attempts_per_token=settings.otp_max_attempts_per_token,
        auth_store=auth_store,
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
        request.state.refreshed_admin_check = service.is_session_active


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


def verify_telegram_webhook_secret(
    header_value: Annotated[str | None, Header(alias="X-Telegram-Bot-Api-Secret-Token")] = None,
) -> None:
    if not settings.telegram_webhook_secret:
        logger.warning("Telegram webhook is not configured", extra={"category": "auth"})
        raise ServiceUnavailableError()
    if not header_value or not hmac.compare_digest(header_value, settings.telegram_webhook_secret):
        logger.warning("Telegram webhook authentication failed", extra={"category": "auth"})
        raise UnauthorizedError("Authentication required")


async def get_http_client(request: Request) -> AsyncIterator[httpx.AsyncClient]:
    app_client = getattr(request.app.state, "http_client", None)
    if isinstance(app_client, httpx.AsyncClient):
        yield app_client
        return
    async with httpx.AsyncClient(timeout=10.0) as fallback_client:
        yield fallback_client


HttpClientDep = Annotated[httpx.AsyncClient, Depends(get_http_client)]


def get_store(request: Request) -> TTLStore:
    store = getattr(request.app.state, "store", None)
    if not isinstance(store, TTLStore):
        store = TTLStore()
        request.app.state.store = store
    return store


StoreDep = Annotated[TTLStore, Depends(get_store)]


def get_public_service(session: DbSessionDep, store: StoreDep) -> PublicService:
    return PublicService(PipelineRepository(session), store=store)


PublicServiceDep = Annotated[PublicService, Depends(get_public_service)]


def build_demo_scorer() -> GeminiScorer:
    if not settings.demo_ai_enabled:
        return GeminiScorer(client=None)
    return GeminiScorer(
        api_key=settings.api_key,
        use_vertexai=settings.use_vertexai,
        gcp_project=settings.gcp_project,
        gcp_location=settings.gcp_location,
        model=settings.demo_ai_model or settings.model,
        thinking_level=settings.demo_ai_thinking_level,
    )


def get_demo_scorer(request: Request) -> GeminiScorer:
    scorer = getattr(request.app.state, "demo_scorer", None)
    if not isinstance(scorer, GeminiScorer):
        scorer = build_demo_scorer()
        request.app.state.demo_scorer = scorer
    return scorer


def get_demo_fit_semaphore(request: Request) -> asyncio.Semaphore:
    semaphore = getattr(request.app.state, "demo_fit_semaphore", None)
    if not isinstance(semaphore, asyncio.Semaphore):
        semaphore = asyncio.Semaphore(max(1, settings.demo_ai_max_concurrency))
        request.app.state.demo_fit_semaphore = semaphore
    return semaphore


DemoScorerDep = Annotated[GeminiScorer, Depends(get_demo_scorer)]
DemoFitSemaphoreDep = Annotated[asyncio.Semaphore, Depends(get_demo_fit_semaphore)]


def get_public_fit_service(
    session: DbSessionDep,
    store: StoreDep,
    scorer: DemoScorerDep,
    semaphore: DemoFitSemaphoreDep,
) -> PublicFitService:
    return PublicFitService(
        profile_repo=ProfileRepository(session),
        quota_repo=DemoQuotaRepository(session),
        scorer=scorer,
        store=store,
        semaphore=semaphore,
        enabled=settings.demo_ai_enabled,
        daily_limit=settings.demo_ai_daily_limit,
        ip_hourly_limit=settings.demo_ai_ip_hourly_limit,
        cache_ttl_seconds=float(settings.demo_ai_cache_ttl_seconds),
        timeout_seconds=settings.demo_ai_timeout_seconds,
        max_output_tokens=settings.demo_ai_max_output_tokens,
        ip_rate_limit_enabled=settings.rate_limit_enabled,
    )


PublicFitServiceDep = Annotated[PublicFitService, Depends(get_public_fit_service)]


def make_rate_limit_dependency(
    *,
    scope: str,
    get_limit: Callable[[], tuple[int, int]],
) -> Callable[[Request, StoreDep], None]:
    def _dependency(request: Request, store: StoreDep) -> None:
        if not settings.rate_limit_enabled:
            return
        max_requests, window_seconds = get_limit()
        client_ip = extract_client_ip(request)
        check_rate_limit(
            store,
            scope=scope,
            client_ip=client_ip,
            max_requests=max_requests,
            window_seconds=window_seconds,
        )

    return _dependency


require_login_rate_limit = make_rate_limit_dependency(
    scope="auth_login",
    get_limit=lambda: (
        settings.rate_limit_auth_login_max_requests,
        settings.rate_limit_auth_login_window_seconds,
    ),
)
require_otp_rate_limit = make_rate_limit_dependency(
    scope="auth_otp",
    get_limit=lambda: (
        settings.rate_limit_auth_otp_max_requests,
        settings.rate_limit_auth_otp_window_seconds,
    ),
)

LoginRateLimitDep = Annotated[None, Depends(require_login_rate_limit)]
OtpRateLimitDep = Annotated[None, Depends(require_otp_rate_limit)]


def get_telegram_sender(http_client: HttpClientDep) -> TelegramAlertSender:
    return TelegramAlertSender(
        client=http_client,
        bot_token=settings.telegram_bot_token,
        chat_id=settings.telegram_chat_id,
    )


TelegramSenderDep = Annotated[TelegramAlertSender, Depends(get_telegram_sender)]


def get_telegram_webhook_service(
    vacancy_service: VacancyServiceDep,
    telegram_sender: TelegramSenderDep,
) -> TelegramWebhookService:
    return TelegramWebhookService(
        vacancy_service=vacancy_service,
        telegram_sender=telegram_sender,
        allowed_chat_id=settings.telegram_chat_id,
    )


TelegramWebhookServiceDep = Annotated[TelegramWebhookService, Depends(get_telegram_webhook_service)]
VerifyTelegramWebhookDep = Annotated[None, Depends(verify_telegram_webhook_secret)]
