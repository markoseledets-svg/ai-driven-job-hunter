import logging
from typing import Any

from fastmcp.exceptions import AuthorizationError
from fastmcp.server.dependencies import get_access_token
from fastmcp.server.middleware import CallNext, Middleware, MiddlewareContext

logger = logging.getLogger(__name__)


def _is_email_verified(value: object) -> bool:
    if value is True:
        return True
    if isinstance(value, str):
        return value.strip().lower() == "true"
    return False


class EmailAllowlistMiddleware(Middleware):
    def __init__(self, allowed_email: str | None) -> None:
        normalized = allowed_email.strip().casefold() if isinstance(allowed_email, str) else ""
        if not normalized:
            raise ValueError("allowed_email must be a non-empty string")
        self._allowed_email = normalized

    async def on_request(
        self,
        context: MiddlewareContext[Any],
        call_next: CallNext[Any, Any],
    ) -> Any:
        token = get_access_token()
        if token is None:
            logger.warning("Rejected unauthenticated MCP request")
            raise AuthorizationError("Authentication required")

        raw_email = token.claims.get("email")
        email_verified = token.claims.get("email_verified")
        normalized_email = raw_email.strip().casefold() if isinstance(raw_email, str) else ""

        if not normalized_email or not _is_email_verified(email_verified):
            logger.warning("Rejected MCP request: missing or unverified email claim")
            raise AuthorizationError("Access denied")

        if normalized_email != self._allowed_email:
            logger.warning("Rejected MCP request: email not in allowlist")
            raise AuthorizationError("Access denied")

        return await call_next(context)
