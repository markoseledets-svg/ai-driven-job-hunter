import asyncio
import logging
from collections.abc import AsyncGenerator
from contextlib import asynccontextmanager

import httpx
from fastapi import APIRouter, FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse
from starlette.exceptions import HTTPException as StarletteHTTPException

from job_hunter.ai.gemini_client import GeminiScorer
from job_hunter.core.config import settings
from job_hunter.core.exceptions import AppError
from job_hunter.core.logging import bind_request_id, configure_logging
from job_hunter.core.store import TTLStore
from job_hunter.db.session import engine
from job_hunter.web.dependencies import build_demo_scorer
from job_hunter.web.middleware import (
    BodySizeLimitMiddleware,
    RateLimitMiddleware,
    RequestLoggingMiddleware,
    SecurityHeadersMiddleware,
    SlidingAdminSessionMiddleware,
    build_app_error_response,
)
from job_hunter.web.routers.admin_auth_router import router as admin_auth_router
from job_hunter.web.routers.calibration_router import router as calibration_router
from job_hunter.web.routers.profile_router import router as profile_router
from job_hunter.web.routers.public_routes import router as public_router
from job_hunter.web.routers.runs_router import router as runs_router
from job_hunter.web.routers.tg_webhook import router as tg_webhook_router
from job_hunter.web.routers.vacancy_router import router as vacancy_router

logger = logging.getLogger(__name__)


@asynccontextmanager
async def _lifespan(app: FastAPI) -> AsyncGenerator[None]:
    configure_logging(
        level=settings.log_level,
        log_format=settings.log_format,
        service="web",
    )
    app.state.http_client = httpx.AsyncClient(timeout=10.0)
    if not isinstance(getattr(app.state, "store", None), TTLStore):
        app.state.store = TTLStore()
    if not isinstance(getattr(app.state, "auth_store", None), TTLStore):
        app.state.auth_store = TTLStore(maxsize=1000)
    if not isinstance(getattr(app.state, "demo_scorer", None), GeminiScorer):
        app.state.demo_scorer = build_demo_scorer()
    if not isinstance(getattr(app.state, "demo_fit_semaphore", None), asyncio.Semaphore):
        app.state.demo_fit_semaphore = asyncio.Semaphore(max(1, settings.demo_ai_max_concurrency))
    try:
        yield
    finally:
        store = getattr(app.state, "store", None)
        if isinstance(store, TTLStore):
            store.clear()
        auth_store = getattr(app.state, "auth_store", None)
        if isinstance(auth_store, TTLStore):
            auth_store.clear()
        await app.state.http_client.aclose()
        await engine.dispose()


async def _app_error_handler(_: Request, exc: Exception) -> JSONResponse:
    if not isinstance(exc, AppError):
        return JSONResponse(
            status_code=500,
            content={"error": {"code": "internal_error", "message": "Internal server error"}},
        )
    return build_app_error_response(exc)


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


async def _unhandled_error_handler(request: Request, exc: Exception) -> JSONResponse:
    raw_request_id = getattr(request.state, "request_id", None)
    request_id = raw_request_id if isinstance(raw_request_id, str) else None
    headers = {"X-Request-ID": request_id} if request_id is not None else None
    with bind_request_id(request_id):
        logger.exception("Unhandled error in web request: %s", type(exc).__name__)
    return JSONResponse(
        status_code=500,
        content={"error": {"code": "internal_error", "message": "Internal server error"}},
        headers=headers,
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
    application.state.auth_store = TTLStore(maxsize=1000)

    # Pure ASGI middlewares avoid BaseHTTPMiddleware task-group quirks on cancellation.
    # Starlette executes middlewares in reverse registration order (last = outermost).
    application.add_middleware(SlidingAdminSessionMiddleware)
    application.add_middleware(BodySizeLimitMiddleware)
    application.add_middleware(RateLimitMiddleware)
    application.add_middleware(
        CORSMiddleware,
        allow_origins=settings.allowed_origins,
        allow_credentials=True,
        allow_methods=["*"],
        allow_headers=["*"],
    )
    application.add_middleware(SecurityHeadersMiddleware)
    application.add_middleware(RequestLoggingMiddleware)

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
    api_router.include_router(public_router)
    application.include_router(api_router)

    @application.get("/health", tags=["System"])
    async def health() -> dict[str, str]:
        return {"status": "ok"}

    return application


app = create_app()
