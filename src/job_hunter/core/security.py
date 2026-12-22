import hmac
import logging
import threading
import time

import pyotp
from argon2 import PasswordHasher
from argon2.exceptions import InvalidHashError, VerificationError, VerifyMismatchError
from fastapi import Response
from itsdangerous import BadSignature, SignatureExpired, URLSafeTimedSerializer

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
    try:
        with _ARGON2_SEMAPHORE:
            hs.verify(hash=password_hash, password=raw_password)
    except VerifyMismatchError:
        return False
    except (VerificationError, InvalidHashError):
        logger.warning("Invalid Argon2 format during verification")
        return False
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
) -> str:
    serializer = get_serializer(token_secret, salt=salt)
    return serializer.dumps({"scope": scope})


def verify_token(
    token_secret: str,
    token: str,
    ttl: int,
    *,
    salt: str = _SESSION_SALT,
    expected_scope: str = "admin",
) -> float | None:
    serializer = get_serializer(token_secret, salt=salt)
    try:
        payload, issued_at = serializer.loads(token, max_age=ttl, return_timestamp=True)
    except (SignatureExpired, BadSignature):
        return None
    if not isinstance(payload, dict) or payload.get("scope") != expected_scope:
        return None
    return max(0.0, time.time() - float(issued_at.timestamp()))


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


def verify_otp(otp: str, otp_secret: str) -> bool:
    clean_otp = otp.strip().replace(" ", "")
    if not clean_otp.isdigit() or len(clean_otp) != 6:
        return False
    try:
        return pyotp.TOTP(otp_secret).verify(clean_otp, valid_window=1)
    except (ValueError, TypeError):
        logger.warning("Invalid TOTP configuration format during verification")
        return False
