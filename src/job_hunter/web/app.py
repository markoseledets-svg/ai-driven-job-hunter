import asyncio
import logging
import re
import time
from collections.abc import AsyncGenerator
from contextlib import asynccontextmanager

import httpx
from fastapi import APIRouter, FastAPI, Request, Response
from fastapi.exceptions import RequestValidationError
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse
from starlette.datastructures import MutableHeaders
from starlette.exceptions import HTTPException as StarletteHTTPException
from starlette.types import ASGIApp, Message, Receive, Scope, Send
from uuid6 import uuid7

from job_hunter.core.config import settings
from job_hunter.core.exceptions import AppError
from job_hunter.core.logging import bind_request_id, configure_logging
from job_hunter.core.rate_limit import check_rate_limit, extract_client_ip
from job_hunter.core.security import set_auth_cookies
from job_hunter.core.store import TTLStore
from job_hunter.db.session import engine
from job_hunter.web.dependencies import get_store
from job_hunter.web.routers.admin_auth_router import router as admin_auth_router
from job_hunter.web.routers.calibration_router import router as calibration_router
from job_hunter.web.routers.profile_router import router as profile_router
from job_hunter.web.routers.public_routes import router as public_router
from job_hunter.web.routers.runs_router import router as runs_router
from job_hunter.web.routers.tg_webhook import router as tg_webhook_router
from job_hunter.web.routers.vacancy_router import router as vacancy_router

logger = logging.getLogger(__name__)

_REQUEST_ID_PATTERN = re.compile(r"^[A-Za-z0-9_-]{1,64}$")


def _resolve_request_id(header_value: str | None) -> str:
    candidate = header_value.strip() if header_value else ""
    if candidate and _REQUEST_ID_PATTERN.fullmatch(candidate):
        return candidate
    return uuid7().hex


def _resolve_http_category(path: str) -> str:
    if path == "/health":
        return "health"
    if path.startswith("/api/auth") or path.startswith("/api/webhooks"):
        return "auth"
    return "http"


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


class _SlidingAdminSessionMiddleware:
    def __init__(self, app: ASGIApp) -> None:
        self._app = app

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http":
            await self._app(scope, receive, send)
            return

        async def _send_wrapper(message: Message) -> None:
            if message["type"] == "http.response.start" and int(message["status"]) < 400:
                state = scope.get("state", {})
                refreshed_token = state.get("refreshed_admin_token")
                if isinstance(refreshed_token, str) and refreshed_token:
                    temp_response = Response()
                    set_auth_cookies(
                        response=temp_response,
                        token=refreshed_token,
                        token_ttl=settings.admin_session_ttl_seconds,
                        is_secure=settings.is_production,
                    )
                    headers = MutableHeaders(scope=message)
                    for cookie_header in temp_response.headers.getlist("set-cookie"):
                        headers.append("set-cookie", cookie_header)
            await send(message)

        await self._app(scope, receive, _send_wrapper)


class _RateLimitMiddleware:
    def __init__(self, app: ASGIApp) -> None:
        self._app = app

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http" or not settings.rate_limit_enabled:
            await self._app(scope, receive, send)
            return

        request = Request(scope, receive=receive)
        store = get_store(request)
        if request.url.path == "/health":
            bucket_scope = "health"
            max_requests = settings.rate_limit_health_max_requests
            window_seconds = settings.rate_limit_health_window_seconds
        else:
            bucket_scope = "general"
            max_requests = settings.rate_limit_general_max_requests
            window_seconds = settings.rate_limit_general_window_seconds

        try:
            client_ip = extract_client_ip(request)
            result = check_rate_limit(
                store,
                scope=bucket_scope,
                client_ip=client_ip,
                max_requests=max_requests,
                window_seconds=window_seconds,
            )
        except AppError as exc:
            await _build_app_error_response(exc)(scope, receive, send)
            return

        async def _send_wrapper(message: Message) -> None:
            if message["type"] == "http.response.start":
                headers = MutableHeaders(scope=message)
                headers.setdefault("x-ratelimit-limit", str(result.limit))
                headers.setdefault("x-ratelimit-remaining", str(result.remaining))
            await send(message)

        await self._app(scope, receive, _send_wrapper)


class _SecurityHeadersMiddleware:
    def __init__(self, app: ASGIApp) -> None:
        self._app = app

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http":
            await self._app(scope, receive, send)
            return

        async def _send_wrapper(message: Message) -> None:
            if message["type"] == "http.response.start":
                headers = MutableHeaders(scope=message)
                headers.setdefault("x-content-type-options", "nosniff")
                headers.setdefault("x-frame-options", "DENY")
                headers.setdefault("referrer-policy", "no-referrer")
                headers.setdefault(
                    "permissions-policy",
                    "camera=(), microphone=(), geolocation=()",
                )
                if settings.is_production:
                    headers.setdefault(
                        "strict-transport-security",
                        "max-age=31536000; includeSubDomains",
                    )
            await send(message)

        await self._app(scope, receive, _send_wrapper)


class _RequestLoggingMiddleware:
    def __init__(self, app: ASGIApp) -> None:
        self._app = app

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http":
            await self._app(scope, receive, send)
            return

        request = Request(scope)
        request_id = _resolve_request_id(request.headers.get("x-request-id"))
        scope.setdefault("state", {})["request_id"] = request_id
        category = _resolve_http_category(request.url.path)
        client_ip = request.client.host.strip() if request.client and request.client.host else None
        start = time.perf_counter()
        status_code = 500

        async def _send_wrapper(message: Message) -> None:
            nonlocal status_code
            if message["type"] == "http.response.start":
                status_code = int(message["status"])
                MutableHeaders(scope=message)["x-request-id"] = request_id
            await send(message)

        with bind_request_id(request_id):
            try:
                await self._app(scope, receive, _send_wrapper)
            except asyncio.CancelledError:
                duration_ms = round((time.perf_counter() - start) * 1000, 2)
                logger.warning(
                    "HTTP request cancelled",
                    extra={
                        "category": category,
                        "method": request.method,
                        "path": request.url.path,
                        "duration_ms": duration_ms,
                        "client_ip": client_ip,
                    },
                )
                raise
            except Exception:
                duration_ms = round((time.perf_counter() - start) * 1000, 2)
                logger.error(
                    "HTTP %s %s -> 500",
                    request.method,
                    request.url.path,
                    extra={
                        "category": category,
                        "method": request.method,
                        "path": request.url.path,
                        "status_code": 500,
                        "duration_ms": duration_ms,
                        "client_ip": client_ip,
                    },
                )
                raise

            duration_ms = round((time.perf_counter() - start) * 1000, 2)
            if status_code >= 500:
                log_level = logging.ERROR
            elif status_code >= 400:
                log_level = logging.WARNING
            elif category == "health":
                log_level = logging.DEBUG
            else:
                log_level = logging.INFO

            logger.log(
                log_level,
                "HTTP %s %s -> %s",
                request.method,
                request.url.path,
                status_code,
                extra={
                    "category": category,
                    "method": request.method,
                    "path": request.url.path,
                    "status_code": status_code,
                    "duration_ms": duration_ms,
                    "client_ip": client_ip,
                },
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

    application.add_middleware(_SlidingAdminSessionMiddleware)
    application.add_middleware(_RateLimitMiddleware)
    application.add_middleware(
        CORSMiddleware,
        allow_origins=settings.allowed_origins,
        allow_credentials=True,
        allow_methods=["*"],
        allow_headers=["*"],
    )
    application.add_middleware(_SecurityHeadersMiddleware)
    application.add_middleware(_RequestLoggingMiddleware)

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
    def health() -> dict[str, str]:
        return {"status": "ok"}

    return application


app = create_app()
