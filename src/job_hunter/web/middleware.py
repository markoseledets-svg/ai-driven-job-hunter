import asyncio
import logging
import re
import time

from fastapi import Request, Response
from fastapi.responses import JSONResponse
from starlette.datastructures import MutableHeaders
from starlette.types import ASGIApp, Message, Receive, Scope, Send
from uuid6 import uuid7

from job_hunter.core.config import settings
from job_hunter.core.exceptions import AppError, PayloadTooLargeError
from job_hunter.core.logging import bind_request_id
from job_hunter.core.rate_limit import check_rate_limit, extract_client_ip
from job_hunter.core.security import set_auth_cookies
from job_hunter.web.dependencies import get_store

logger = logging.getLogger(__name__)

_REQUEST_ID_PATTERN = re.compile(r"^[A-Za-z0-9_-]{1,64}$")
_MAX_REQUEST_BODY_BYTES = 1_048_576  # 1 MiB


class _BodyTooLargeError(BaseException):
    """Bypass FastAPI's broad `except Exception` body parsing wrapper to return HTTP 413."""


def build_app_error_response(exc: AppError) -> JSONResponse:
    return JSONResponse(
        status_code=exc.status_code,
        content={"error": {"code": exc.code, "message": exc.message}},
        headers=exc.headers,
    )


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


class SlidingAdminSessionMiddleware:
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
                is_active = state.get("refreshed_admin_check")
                if (
                    isinstance(refreshed_token, str)
                    and refreshed_token
                    and (not callable(is_active) or is_active(refreshed_token))
                ):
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


class BodySizeLimitMiddleware:
    def __init__(self, app: ASGIApp, max_bytes: int = _MAX_REQUEST_BODY_BYTES) -> None:
        self._app = app
        self._max_bytes = max_bytes

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http":
            await self._app(scope, receive, send)
            return

        content_length_header = Request(scope).headers.get("content-length")
        if content_length_header is not None:
            try:
                content_length = int(content_length_header)
            except ValueError:
                content_length = 0
            if content_length > self._max_bytes:
                await build_app_error_response(PayloadTooLargeError())(scope, receive, send)
                return

        received_bytes = 0
        response_started = False

        async def _receive_wrapper() -> Message:
            nonlocal received_bytes
            message = await receive()
            if message["type"] == "http.request":
                received_bytes += len(message.get("body", b""))
                if received_bytes > self._max_bytes:
                    raise _BodyTooLargeError
            return message

        async def _send_wrapper(message: Message) -> None:
            nonlocal response_started
            if message["type"] == "http.response.start":
                response_started = True
            await send(message)

        try:
            await self._app(scope, _receive_wrapper, _send_wrapper)
        except _BodyTooLargeError:
            if not response_started:
                await build_app_error_response(PayloadTooLargeError())(scope, receive, send)


class RateLimitMiddleware:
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
            await build_app_error_response(exc)(scope, receive, send)
            return

        async def _send_wrapper(message: Message) -> None:
            if message["type"] == "http.response.start":
                headers = MutableHeaders(scope=message)
                # Preserve stricter route-level rate limit headers (e.g. 429 on auth endpoints).
                headers.setdefault("x-ratelimit-limit", str(result.limit))
                headers.setdefault("x-ratelimit-remaining", str(result.remaining))
            await send(message)

        await self._app(scope, receive, _send_wrapper)


class SecurityHeadersMiddleware:
    def __init__(self, app: ASGIApp) -> None:
        self._app = app

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http":
            await self._app(scope, receive, send)
            return

        path = str(scope.get("path", ""))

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
                if path.startswith("/api/") and not path.startswith("/api/public"):
                    headers.setdefault("cache-control", "no-store")
                if settings.is_production:
                    headers.setdefault(
                        "strict-transport-security",
                        "max-age=31536000; includeSubDomains",
                    )
            await send(message)

        await self._app(scope, receive, _send_wrapper)


class RequestLoggingMiddleware:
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
                # Traceback is logged once by _unhandled_error_handler.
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
