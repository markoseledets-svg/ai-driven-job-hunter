import logging
from collections.abc import AsyncGenerator
from contextlib import asynccontextmanager

import httpx
from fastapi import APIRouter, FastAPI, Request, Response
from fastapi.exceptions import RequestValidationError
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse
from starlette.exceptions import HTTPException as StarletteHTTPException
from starlette.middleware.base import RequestResponseEndpoint

from job_hunter.core.config import settings
from job_hunter.core.exceptions import AppError
from job_hunter.core.logging import configure_logging
from job_hunter.core.rate_limit import check_rate_limit, extract_client_ip
from job_hunter.core.security import set_auth_cookies
from job_hunter.core.store import TTLStore
from job_hunter.db.session import engine
from job_hunter.web.dependencies import get_store
from job_hunter.web.routers.admin_auth_router import router as admin_auth_router
from job_hunter.web.routers.calibration_router import router as calibration_router
from job_hunter.web.routers.profile_router import router as profile_router
from job_hunter.web.routers.runs_router import router as runs_router
from job_hunter.web.routers.tg_webhook import router as tg_webhook_router
from job_hunter.web.routers.vacancy_router import router as vacancy_router

logger = logging.getLogger(__name__)


@asynccontextmanager
async def _lifespan(app: FastAPI) -> AsyncGenerator[None]:
    configure_logging(level=settings.log_level, log_format=settings.log_format)
    app.state.http_client = httpx.AsyncClient(timeout=10.0)
    if not isinstance(getattr(app.state, "store", None), TTLStore):
        app.state.store = TTLStore()
    try:
        yield
    finally:
        store = getattr(app.state, "store", None)
        if isinstance(store, TTLStore):
            store.clear()
        await app.state.http_client.aclose()
        await engine.dispose()


def _build_app_error_response(exc: AppError) -> JSONResponse:
    return JSONResponse(
        status_code=exc.status_code,
        content={"error": {"code": exc.code, "message": exc.message}},
        headers=exc.headers,
    )


async def _app_error_handler(_: Request, exc: Exception) -> JSONResponse:
    if not isinstance(exc, AppError):
        return JSONResponse(
            status_code=500,
            content={"error": {"code": "internal_error", "message": "Internal server error"}},
        )
    return _build_app_error_response(exc)


async def _validation_error_handler(_: Request, exc: Exception) -> JSONResponse:
    details: list[dict[str, object]] = []
    if isinstance(exc, RequestValidationError):
        details = [
            {
                "loc": list(err.get("loc", ())),
                "msg": str(err.get("msg", "")),
                "type": str(err.get("type", "")),
            }
            for err in exc.errors()
        ]
    return JSONResponse(
        status_code=422,
        content={
            "error": {
                "code": "validation_error",
                "message": "Invalid request payload",
                "details": details,
            }
        },
    )


async def _http_error_handler(_: Request, exc: Exception) -> JSONResponse:
    if isinstance(exc, StarletteHTTPException):
        return JSONResponse(
            status_code=exc.status_code,
            content={"error": {"code": "http_error", "message": exc.detail}},
        )
    return JSONResponse(
        status_code=500,
        content={"error": {"code": "internal_error", "message": "Internal server error"}},
    )


async def _unhandled_error_handler(_: Request, exc: Exception) -> JSONResponse:
    logger.exception("Unhandled error in web request: %s", type(exc).__name__)
    return JSONResponse(
        status_code=500,
        content={"error": {"code": "internal_error", "message": "Internal server error"}},
    )


def create_app() -> FastAPI:
    is_production = settings.is_production

    application = FastAPI(
        title="AI-Driven Job Hunter",
        lifespan=_lifespan,
        docs_url=None if is_production else "/docs",
        redoc_url=None if is_production else "/redoc",
        openapi_url=None if is_production else "/openapi.json",
    )
    application.state.store = TTLStore()

    @application.middleware("http")
    async def sliding_admin_session_middleware(
        request: Request,
        call_next: RequestResponseEndpoint,
    ) -> Response:
        response = await call_next(request)
        refreshed_token = getattr(request.state, "refreshed_admin_token", None)
        if isinstance(refreshed_token, str) and refreshed_token and response.status_code < 400:
            set_auth_cookies(
                response=response,
                token=refreshed_token,
                token_ttl=settings.admin_session_ttl_seconds,
                is_secure=settings.is_production,
            )
        return response

    @application.middleware("http")
    async def rate_limit_middleware(
        request: Request,
        call_next: RequestResponseEndpoint,
    ) -> Response:
        if not settings.rate_limit_enabled:
            return await call_next(request)

        store = get_store(request)
        if request.url.path == "/health":
            scope = "health"
            max_requests = settings.rate_limit_health_max_requests
            window_seconds = settings.rate_limit_health_window_seconds
        else:
            scope = "general"
            max_requests = settings.rate_limit_general_max_requests
            window_seconds = settings.rate_limit_general_window_seconds

        try:
            client_ip = extract_client_ip(request)
            result = check_rate_limit(
                store,
                scope=scope,
                client_ip=client_ip,
                max_requests=max_requests,
                window_seconds=window_seconds,
            )
        except AppError as exc:
            return _build_app_error_response(exc)

        response = await call_next(request)
        response.headers.setdefault("X-RateLimit-Limit", str(result.limit))
        response.headers.setdefault("X-RateLimit-Remaining", str(result.remaining))
        return response

    application.add_middleware(
        CORSMiddleware,
        allow_origins=settings.allowed_origins,
        allow_credentials=True,
        allow_methods=["*"],
        allow_headers=["*"],
    )

    application.add_exception_handler(AppError, _app_error_handler)
    application.add_exception_handler(RequestValidationError, _validation_error_handler)
    application.add_exception_handler(StarletteHTTPException, _http_error_handler)
    application.add_exception_handler(Exception, _unhandled_error_handler)

    api_router = APIRouter(prefix="/api")
    api_router.include_router(admin_auth_router)
    api_router.include_router(vacancy_router)
    api_router.include_router(calibration_router)
    api_router.include_router(profile_router)
    api_router.include_router(runs_router)
    api_router.include_router(tg_webhook_router)
    application.include_router(api_router)

    @application.get("/health", tags=["System"])
    def health() -> dict[str, str]:
        return {"status": "ok"}

    return application


app = create_app()
