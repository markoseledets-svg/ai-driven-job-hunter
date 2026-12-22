import logging
import time
from collections.abc import Callable

from uuid6 import uuid7

from job_hunter.core.exceptions import ServiceUnavailableError, UnauthorizedError
from job_hunter.core.security import (
    OTP_SALT,
    OTP_SCOPE,
    generate_token,
    verify_login,
    verify_otp_step,
    verify_token_payload,
)
from job_hunter.core.store import TTLStore
from job_hunter.schemas.admin_auth_schemas import BaseAuthModel

logger = logging.getLogger(__name__)

_TOTP_LAST_STEP_KEY = "totp:last_step"
_TOTP_REPLAY_TTL_SECONDS = 120.0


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
        max_session_lifetime_seconds: int = 86_400,
        otp_token_ttl: int = 180,
        max_otp_attempts_per_token: int = 5,
        auth_store: TTLStore | None = None,
        now_fn: Callable[[], float] = time.time,
    ) -> None:
        self._admin_username = admin_username
        self._admin_password_hash = admin_password_hash
        self._session_secret = session_secret
        self._otp_session_secret = otp_session_secret
        self._otp_secret = otp_secret
        self._ttl_seconds = ttl_seconds
        self._refresh_window_seconds = refresh_window_seconds
        self._max_session_lifetime_seconds = max_session_lifetime_seconds
        self._otp_token_ttl = otp_token_ttl
        self._max_otp_attempts_per_token = max_otp_attempts_per_token
        self._auth_store = auth_store if auth_store is not None else TTLStore(maxsize=1000)
        self._now_fn = now_fn

    def issue_session(self) -> str:
        """Issue and register a server-tracked admin session cookie value."""
        if not self._session_secret:
            logger.warning("Admin authentication is not configured", extra={"category": "auth"})
            raise ServiceUnavailableError()
        sid = uuid7().hex
        self._auth_store.set(
            f"session:{sid}",
            {"auth_time": float(self._now_fn())},
            ttl_seconds=self._ttl_seconds,
        )
        return generate_token(self._session_secret, jti=sid)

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

        jti = uuid7().hex
        self._auth_store.set(f"otp:{jti}", True, ttl_seconds=self._otp_token_ttl)
        logger.info(
            "Admin primary sign-in succeeded; awaiting 2FA verification",
            extra={"category": "auth"},
        )
        return generate_token(
            self._otp_session_secret,
            salt=OTP_SALT,
            scope=OTP_SCOPE,
            jti=jti,
        )

    def verify_admin_otp(self, otp: str, token: str | None) -> str:
        if not self._session_secret or not self._otp_session_secret or not self._otp_secret:
            logger.warning("Admin authentication is not configured", extra={"category": "auth"})
            raise ServiceUnavailableError()

        verified = (
            verify_token_payload(
                token_secret=self._otp_session_secret,
                token=token,
                ttl=self._otp_token_ttl,
                salt=OTP_SALT,
                expected_scope=OTP_SCOPE,
            )
            if token
            else None
        )
        if verified is None:
            logger.warning("Admin 2FA verification failed", extra={"category": "auth"})
            raise UnauthorizedError("Invalid or expired verification code")

        _, payload = verified
        jti = payload.get("jti")
        if not isinstance(jti, str) or not jti:
            logger.warning(
                "Admin 2FA challenge missing or already used",
                extra={"category": "auth"},
            )
            raise UnauthorizedError("Invalid or expired verification code")

        # Hold the store lock across lookup, verification, replay check, and consumption
        # so concurrent requests in the threadpool cannot reuse one OTP challenge or code.
        with self._auth_store.lock():
            if self._auth_store.get(f"otp:{jti}") is not True:
                logger.warning(
                    "Admin 2FA challenge missing or already used",
                    extra={"category": "auth"},
                )
                raise UnauthorizedError("Invalid or expired verification code")

            matched_step = verify_otp_step(otp=otp, otp_secret=self._otp_secret, now=self._now_fn())
            last_step = self._auth_store.get(_TOTP_LAST_STEP_KEY)
            is_replayed_step = (
                matched_step is not None
                and isinstance(last_step, int)
                and not isinstance(last_step, bool)
                and matched_step <= last_step
            )
            if matched_step is None or is_replayed_step:
                attempts, _ = self._auth_store.incr(f"otp_attempts:{jti}", self._otp_token_ttl)
                if attempts >= self._max_otp_attempts_per_token:
                    self._auth_store.delete(f"otp:{jti}")
                    self._auth_store.delete(f"otp_attempts:{jti}")
                logger.warning("Admin 2FA verification failed", extra={"category": "auth"})
                raise UnauthorizedError("Invalid or expired verification code")

            self._auth_store.delete(f"otp:{jti}")
            self._auth_store.delete(f"otp_attempts:{jti}")
            self._auth_store.set(
                _TOTP_LAST_STEP_KEY,
                matched_step,
                ttl_seconds=_TOTP_REPLAY_TTL_SECONDS,
            )
            session_cookie = self.issue_session()

        logger.info("Admin 2FA sign-in succeeded", extra={"category": "auth"})
        return session_cookie

    def verify_session(self, session_value: str) -> str | None:
        """Verify an admin session and return a refreshed cookie value if sliding refresh is due."""
        if not self._session_secret:
            logger.warning("Admin authentication is not configured", extra={"category": "auth"})
            raise ServiceUnavailableError()

        verified = verify_token_payload(
            token_secret=self._session_secret,
            token=session_value,
            ttl=self._ttl_seconds,
        )
        if verified is None:
            logger.warning("Admin session verification failed", extra={"category": "auth"})
            raise UnauthorizedError("Invalid or expired session")

        token_age, payload = verified
        jti = payload.get("jti")
        if not isinstance(jti, str) or not jti:
            logger.warning("Admin session not found or revoked", extra={"category": "auth"})
            raise UnauthorizedError("Invalid or expired session")

        with self._auth_store.lock():
            session_record = self._auth_store.get(f"session:{jti}")
            if not isinstance(session_record, dict):
                logger.warning("Admin session not found or revoked", extra={"category": "auth"})
                raise UnauthorizedError("Invalid or expired session")

            raw_auth_time = session_record.get("auth_time")
            if not isinstance(raw_auth_time, (int, float)) or isinstance(raw_auth_time, bool):
                self._auth_store.delete(f"session:{jti}")
                raise UnauthorizedError("Invalid or expired session")

            auth_time = float(raw_auth_time)
            elapsed = self._now_fn() - auth_time
            if elapsed >= self._max_session_lifetime_seconds:
                self._auth_store.delete(f"session:{jti}")
                logger.warning("Admin session reached maximum lifetime", extra={"category": "auth"})
                raise UnauthorizedError("Invalid or expired session")

            remaining = self._ttl_seconds - token_age
            if remaining < self._refresh_window_seconds:
                remaining_max = self._max_session_lifetime_seconds - elapsed
                # Keep the same sid so parallel tabs and aborted requests do not drop the session;
                # logout still revokes the session immediately server-side.
                self._auth_store.set(
                    f"session:{jti}",
                    {"auth_time": auth_time},
                    ttl_seconds=min(float(self._ttl_seconds), remaining_max),
                )
                logger.debug(
                    "Admin session refreshed within sliding window",
                    extra={"category": "auth"},
                )
                return generate_token(self._session_secret, jti=jti)
        return None

    def is_session_active(self, session_value: str) -> bool:
        """Return True if the signed admin session is still present in the server store."""
        if not session_value or not self._session_secret:
            return False
        verified = verify_token_payload(
            token_secret=self._session_secret,
            token=session_value,
            ttl=self._ttl_seconds,
        )
        if verified is None:
            return False
        _, payload = verified
        jti = payload.get("jti")
        if not isinstance(jti, str) or not jti:
            return False
        with self._auth_store.lock():
            return isinstance(self._auth_store.get(f"session:{jti}"), dict)

    def revoke_session(self, session_value: str | None) -> None:
        """Invalidate a server-tracked admin session immediately on logout."""
        if not session_value or not self._session_secret:
            return
        verified = verify_token_payload(
            token_secret=self._session_secret,
            token=session_value,
            ttl=self._ttl_seconds,
        )
        if verified is None:
            return
        _, payload = verified
        jti = payload.get("jti")
        if isinstance(jti, str) and jti:
            with self._auth_store.lock():
                self._auth_store.delete(f"session:{jti}")
