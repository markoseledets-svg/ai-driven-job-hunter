import logging

from job_hunter.core.exceptions import ServiceUnavailableError, UnauthorizedError
from job_hunter.core.security import (
    OTP_SALT,
    OTP_SCOPE,
    generate_token,
    verify_login,
    verify_otp,
    verify_token,
)
from job_hunter.schemas.admin_auth_schemas import BaseAuthModel

logger = logging.getLogger(__name__)


class AdminAuthService:
    def __init__(
        self,
        *,
        admin_username: str | None,
        admin_password_hash: str | None,
        session_secret: str | None,
        otp_session_secret: str | None,
        otp_secret: str | None,
        ttl_seconds: int = 3600,
        refresh_window_seconds: int = 1800,
        otp_token_ttl: int = 180,
    ) -> None:
        self._admin_username = admin_username
        self._admin_password_hash = admin_password_hash
        self._session_secret = session_secret
        self._otp_session_secret = otp_session_secret
        self._otp_secret = otp_secret
        self._ttl_seconds = ttl_seconds
        self._refresh_window_seconds = refresh_window_seconds
        self._otp_token_ttl = otp_token_ttl

    def verify_admin_login(self, auth_data: BaseAuthModel) -> str:
        if (
            not self._admin_username
            or not self._admin_password_hash
            or not self._session_secret
            or not self._otp_session_secret
            or not self._otp_secret
        ):
            logger.warning("Admin authentication is not configured", extra={"category": "auth"})
            raise ServiceUnavailableError()

        if not verify_login(
            admin_username=auth_data.admin_username,
            admin_password=auth_data.admin_password,
            expected_username=self._admin_username,
            expected_hashed_password=self._admin_password_hash,
        ):
            logger.warning(
                "Admin sign-in rejected: invalid login attempt",
                extra={"category": "auth"},
            )
            raise UnauthorizedError("Invalid username or password")

        logger.info(
            "Admin primary sign-in succeeded; awaiting 2FA verification",
            extra={"category": "auth"},
        )
        return generate_token(
            self._otp_session_secret,
            salt=OTP_SALT,
            scope=OTP_SCOPE,
        )

    def verify_admin_otp(self, otp: str, token: str | None) -> str:
        if not self._session_secret or not self._otp_session_secret or not self._otp_secret:
            logger.warning("Admin authentication is not configured", extra={"category": "auth"})
            raise ServiceUnavailableError()
        if (
            not token
            or verify_token(
                token_secret=self._otp_session_secret,
                token=token,
                ttl=self._otp_token_ttl,
                salt=OTP_SALT,
                expected_scope=OTP_SCOPE,
            )
            is None
            or not verify_otp(otp=otp, otp_secret=self._otp_secret)
        ):
            logger.warning("Admin 2FA verification failed", extra={"category": "auth"})
            raise UnauthorizedError("Invalid or expired verification code")

        logger.info("Admin 2FA sign-in succeeded", extra={"category": "auth"})
        return generate_token(self._session_secret)

    def verify_session(self, session_value: str) -> str | None:
        """Verify an admin session and return a replacement value if refresh is due."""
        if not self._session_secret:
            logger.warning("Admin authentication is not configured", extra={"category": "auth"})
            raise ServiceUnavailableError()

        token_age = verify_token(
            token_secret=self._session_secret,
            token=session_value,
            ttl=self._ttl_seconds,
        )
        if token_age is None:
            logger.warning("Admin session verification failed", extra={"category": "auth"})
            raise UnauthorizedError("Invalid or expired session")

        remaining = self._ttl_seconds - token_age
        if remaining < self._refresh_window_seconds:
            logger.debug(
                "Admin session entered sliding refresh window",
                extra={"category": "auth"},
            )
            return generate_token(self._session_secret)
        return None
