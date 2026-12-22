import hmac
import logging
import threading
import time

import pyotp
from argon2 import PasswordHasher
from argon2.exceptions import InvalidHashError, VerificationError, VerifyMismatchError
from fastapi import Response
from itsdangerous import BadSignature, SignatureExpired, URLSafeTimedSerializer

from job_hunter.core.exceptions import TooManyRequestsError

logger = logging.getLogger(__name__)

ADMIN_COOKIE_NAME = "admin_session_token"
OTP_COOKIE_NAME = "otp_session_token"
_SESSION_SALT = "job-hunter-admin-session"
OTP_SALT = "job-hunter-admin-otp"
OTP_SCOPE = "otp"

hs = PasswordHasher()
# Bound concurrent Argon2id verifications (64 MiB each) to prevent memory/CPU DoS.
_ARGON2_SEMAPHORE = threading.BoundedSemaphore(4)


def get_serializer(token_secret: str, *, salt: str = _SESSION_SALT) -> URLSafeTimedSerializer:
    return URLSafeTimedSerializer(secret_key=token_secret, salt=salt)


def hash_password(raw_password: str) -> str:
    return hs.hash(raw_password)


def verify_hashes(raw_password: str, password_hash: str) -> bool:
    acquired = _ARGON2_SEMAPHORE.acquire(timeout=0.5)
    if not acquired:
        logger.warning(
            "Authentication verification concurrency limit reached",
            extra={"category": "auth"},
        )
        raise TooManyRequestsError(
            "Authentication temporarily busy, please retry shortly",
            retry_after=2,
        )
    try:
        hs.verify(hash=password_hash, password=raw_password)
    except VerifyMismatchError:
        return False
    except (VerificationError, InvalidHashError):
        logger.warning("Invalid Argon2 format during verification", extra={"category": "auth"})
        return False
    finally:
        _ARGON2_SEMAPHORE.release()
    return True


def verify_login(
    admin_username: str,
    admin_password: str,
    expected_username: str,
    expected_hashed_password: str,
) -> bool:
    username_ok = hmac.compare_digest(admin_username, expected_username)
    password_ok = verify_hashes(admin_password, expected_hashed_password)
    return username_ok and password_ok


def generate_token(
    token_secret: str,
    *,
    salt: str = _SESSION_SALT,
    scope: str = "admin",
    jti: str | None = None,
) -> str:
    serializer = get_serializer(token_secret, salt=salt)
    payload: dict[str, str] = {"scope": scope}
    if jti is not None:
        payload["jti"] = jti
    return serializer.dumps(payload)


def verify_token_payload(
    token_secret: str,
    token: str,
    ttl: int,
    *,
    salt: str = _SESSION_SALT,
    expected_scope: str = "admin",
) -> tuple[float, dict[str, object]] | None:
    serializer = get_serializer(token_secret, salt=salt)
    try:
        payload, issued_at = serializer.loads(token, max_age=ttl, return_timestamp=True)
    except (SignatureExpired, BadSignature):
        return None
    if not isinstance(payload, dict) or payload.get("scope") != expected_scope:
        return None
    age = max(0.0, time.time() - float(issued_at.timestamp()))
    return age, payload


def verify_token(
    token_secret: str,
    token: str,
    ttl: int,
    *,
    salt: str = _SESSION_SALT,
    expected_scope: str = "admin",
) -> float | None:
    verified = verify_token_payload(
        token_secret=token_secret,
        token=token,
        ttl=ttl,
        salt=salt,
        expected_scope=expected_scope,
    )
    return verified[0] if verified is not None else None


def set_auth_cookies(
    response: Response,
    token: str,
    token_ttl: int,
    is_secure: bool,
    key: str | None = None,
    path: str = "/",
) -> None:
    response.set_cookie(
        key=key if key else ADMIN_COOKIE_NAME,
        value=token,
        max_age=token_ttl,
        path=path,
        secure=is_secure,
        httponly=True,
        samesite="strict",
    )


def delete_auth_cookies(
    response: Response,
    is_secure: bool,
    key: str | None = None,
    path: str = "/",
) -> None:
    response.delete_cookie(
        key=key if key else ADMIN_COOKIE_NAME,
        path=path,
        secure=is_secure,
        httponly=True,
        samesite="strict",
    )


def verify_otp_step(
    otp: str,
    otp_secret: str,
    *,
    now: float | None = None,
    valid_window: int = 1,
) -> int | None:
    """Verify a 6-digit TOTP code and return its matched 30-second time step, or None."""
    clean_otp = otp.strip().replace(" ", "")
    if not clean_otp.isdigit() or len(clean_otp) != 6:
        return None
    base_step = int((now if now is not None else time.time()) // 30)
    try:
        totp = pyotp.TOTP(otp_secret)
        for offset in range(-valid_window, valid_window + 1):
            candidate_step = base_step + offset
            if hmac.compare_digest(totp.at(candidate_step * 30), clean_otp):
                return candidate_step
    except (ValueError, TypeError):
        logger.warning("Invalid TOTP configuration format during verification")
    return None


def verify_otp(otp: str, otp_secret: str) -> bool:
    return verify_otp_step(otp, otp_secret) is not None
