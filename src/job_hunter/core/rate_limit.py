import logging
import math
from dataclasses import dataclass

from fastapi import Request

from job_hunter.core.exceptions import BadRequestError, TooManyRequestsError
from job_hunter.core.store import TTLStore

logger = logging.getLogger(__name__)


@dataclass(frozen=True, slots=True)
class RateLimitResult:
    limit: int
    remaining: int
    retry_after: int


def extract_client_ip(request: Request) -> str:
    """Extract the client host IP from the ASGI connection without trusting raw proxy headers."""
    host = request.client.host.strip() if request.client and request.client.host else ""
    if not host:
        category = "health" if request.url.path == "/health" else "http"
        logger.warning(
            "Request rejected: missing client IP for path=%s",
            request.url.path,
            extra={"category": category, "path": request.url.path},
        )
        raise BadRequestError("Client IP address is required")
    return host


def check_rate_limit(
    store: TTLStore,
    *,
    scope: str,
    client_ip: str,
    max_requests: int,
    window_seconds: int,
) -> RateLimitResult:
    """Increment the fixed-window counter for `(scope, client_ip)` and raise 429 on overflow."""
    count, retry_after_raw = store.incr(f"rl:{scope}:{client_ip}", window_seconds)
    retry_after = max(1, math.ceil(retry_after_raw))
    remaining = max(0, max_requests - count)
    if count > max_requests:
        if scope.startswith("auth"):
            category = "auth"
        elif scope == "health":
            category = "health"
        else:
            category = "http"
        logger.warning(
            "Rate limit exceeded: scope=%s client_ip=%s",
            scope,
            client_ip,
            extra={"category": category, "client_ip": client_ip},
        )
        raise TooManyRequestsError(
            retry_after=retry_after,
            headers={
                "X-RateLimit-Limit": str(max_requests),
                "X-RateLimit-Remaining": "0",
            },
        )
    return RateLimitResult(limit=max_requests, remaining=remaining, retry_after=retry_after)
