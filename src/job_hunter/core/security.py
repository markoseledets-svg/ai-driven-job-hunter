import hmac
import logging
import time

from argon2 import PasswordHasher
from argon2.exceptions import InvalidHashError, VerificationError, VerifyMismatchError
from fastapi import Response
from itsdangerous import BadSignature, SignatureExpired, URLSafeTimedSerializer

logger = logging.getLogger(__name__)

ADMIN_COOKIE_NAME = "admin_session_token"
_SESSION_SALT = "job-hunter-admin-session"

hs = PasswordHasher()


def get_serializer(admin_secret: str) -> URLSafeTimedSerializer:
    return URLSafeTimedSerializer(secret_key=admin_secret, salt=_SESSION_SALT)


def hash_password(raw_password: str) -> str:
    return hs.hash(raw_password)


def verify_hashes(raw_password: str, password_hash: str) -> bool:
    try:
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


def generate_token(admin_secret: str) -> str:
    serializer = get_serializer(admin_secret)
    return serializer.dumps({"admin": True})


def verify_token(admin_secret: str, token: str, ttl: int) -> float | None:
    serializer = get_serializer(admin_secret)
    try:
        payload, issued_at = serializer.loads(token, max_age=ttl, return_timestamp=True)
    except (SignatureExpired, BadSignature):
        return None
    if not isinstance(payload, dict) or payload.get("admin") is not True:
        return None
    return max(0.0, time.time() - float(issued_at.timestamp()))


def set_auth_cookies(
    response: Response,
    token: str,
    token_ttl: int,
    is_secure: bool,
) -> None:
    response.set_cookie(
        key=ADMIN_COOKIE_NAME,
        value=token,
        max_age=token_ttl,
        path="/",
        secure=is_secure,
        httponly=True,
        samesite="strict",
    )


def delete_auth_cookies(
    response: Response,
    is_secure: bool,
) -> None:
    response.delete_cookie(
        key=ADMIN_COOKIE_NAME,
        path="/",
        secure=is_secure,
        httponly=True,
        samesite="strict",
    )
