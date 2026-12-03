import time

import httpx
import pytest
from fastapi import FastAPI
from itsdangerous import TimestampSigner, URLSafeTimedSerializer
from uuid6 import uuid7

from job_hunter.core.security import (
    ADMIN_COOKIE_NAME,
    generate_token,
    hash_password,
    verify_hashes,
    verify_login,
    verify_token,
)
from job_hunter.services.admin_auth_service import AdminAuthService
from job_hunter.web.dependencies import get_admin_auth_service


def _rand_str(prefix: str = "val") -> str:
    return f"{prefix}-{uuid7().hex}"


def test_security_password_hashing_and_login_verification() -> None:
    raw_input = _rand_str("pw")
    hashed = hash_password(raw_input)

    assert verify_hashes(raw_input, hashed) is True
    assert verify_hashes(_rand_str("wrong"), hashed) is False
    assert verify_hashes(raw_input, "not-a-valid-argon2-hash") is False
    corrupted_argon2 = (
        "$argon2id$v=19$m=65536,t=3,p=4$aaaaaaaaaaaaaaaaaaaaaa"
        "$aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa"
    )
    assert verify_hashes(raw_input, corrupted_argon2) is False

    assert verify_login("admin", raw_input, "admin", hashed) is True
    assert verify_login("other", raw_input, "admin", hashed) is False
    assert verify_login("admin", _rand_str("wrong"), "admin", hashed) is False


def test_security_token_generation_and_verification(monkeypatch: pytest.MonkeyPatch) -> None:
    signing_val = _rand_str("sign")
    issued = generate_token(signing_val)

    age = verify_token(signing_val, issued, ttl=3600)
    assert age is not None
    assert 0.0 <= age < 5.0

    assert verify_token(_rand_str("wrong-sign"), issued, ttl=3600) is None
    assert verify_token(signing_val, "tampered.value", ttl=3600) is None

    non_admin_token = URLSafeTimedSerializer(signing_val, salt="job-hunter-admin-session").dumps(
        {"admin": False}
    )
    assert verify_token(signing_val, non_admin_token, ttl=3600) is None

    def _future_timestamp(_self: TimestampSigner) -> int:
        return int(time.time()) + 200

    monkeypatch.setattr(TimestampSigner, "get_timestamp", _future_timestamp)
    assert verify_token(signing_val, issued, ttl=10) is None


async def test_health_and_unconfigured_auth_returns_503(
    api_app: FastAPI,
    client: httpx.AsyncClient,
) -> None:
    api_app.dependency_overrides[get_admin_auth_service] = lambda: AdminAuthService(
        admin_username=None,
        admin_password_hash=None,
        session_secret=None,
    )

    health_resp = await client.get("/health")
    assert health_resp.status_code == 200
    assert health_resp.json() == {"status": "ok"}

    login_resp = await client.post(
        "/api/auth/login",
        json={"admin_username": "admin", "admin_password": _rand_str("pw")},
    )
    assert login_resp.status_code == 503
    assert login_resp.json()["error"]["code"] == "service_unavailable"
    assert "configured" not in login_resp.text


async def test_login_me_and_logout_flow(
    api_app: FastAPI,
    client: httpx.AsyncClient,
) -> None:
    raw_input = _rand_str("pw")
    signing_val = _rand_str("sign")
    service = AdminAuthService(
        admin_username="admin",
        admin_password_hash=hash_password(raw_input),
        session_secret=signing_val,
        ttl_seconds=3600,
        refresh_window_seconds=1800,
    )
    api_app.dependency_overrides[get_admin_auth_service] = lambda: service

    unauth_resp = await client.get("/api/auth/me")
    assert unauth_resp.status_code == 401
    assert unauth_resp.json()["error"]["code"] == "unauthorized"

    bad_resp = await client.post(
        "/api/auth/login",
        json={"admin_username": "admin", "admin_password": _rand_str("wrong")},
    )
    assert bad_resp.status_code == 401
    assert bad_resp.json()["error"]["code"] == "unauthorized"

    login_resp = await client.post(
        "/api/auth/login",
        json={"admin_username": "admin", "admin_password": raw_input},
    )
    assert login_resp.status_code == 200
    assert login_resp.json() == {"authenticated": True}
    set_cookie_header = login_resp.headers.get("set-cookie", "")
    assert f"{ADMIN_COOKIE_NAME}=" in set_cookie_header
    assert "HttpOnly" in set_cookie_header
    assert "Path=/" in set_cookie_header
    assert "SameSite=strict" in set_cookie_header

    me_resp = await client.get("/api/auth/me")
    assert me_resp.status_code == 200
    assert me_resp.json() == {"authenticated": True}
    assert "set-cookie" not in me_resp.headers

    logout_resp = await client.post("/api/auth/logout")
    assert logout_resp.status_code == 200
    assert logout_resp.json() == {"authenticated": False}
    assert "Max-Age=0" in logout_resp.headers.get("set-cookie", "") or (
        f'{ADMIN_COOKIE_NAME}=""' in logout_resp.headers.get("set-cookie", "")
    )

    after_logout = await client.get("/api/auth/me")
    assert after_logout.status_code == 401


async def test_sliding_refresh_updates_cookie_and_logout_does_not_overwrite(
    monkeypatch: pytest.MonkeyPatch,
    api_app: FastAPI,
    client: httpx.AsyncClient,
) -> None:
    signing_val = _rand_str("sign")

    def _aged_token(*, admin_secret: str, token: str, ttl: int) -> float:
        return 3000.0

    monkeypatch.setattr("job_hunter.services.admin_auth_service.verify_token", _aged_token)
    service = AdminAuthService(
        admin_username="admin",
        admin_password_hash=hash_password(_rand_str("pw")),
        session_secret=signing_val,
        ttl_seconds=3600,
        refresh_window_seconds=1800,
    )
    api_app.dependency_overrides[get_admin_auth_service] = lambda: service
    client.cookies.set(ADMIN_COOKIE_NAME, generate_token(signing_val))

    me_resp = await client.get("/api/auth/me")
    assert me_resp.status_code == 200
    assert f"{ADMIN_COOKIE_NAME}=" in me_resp.headers.get("set-cookie", "")

    # Logout on an aging token must delete the cookie, not refresh it.
    logout_resp = await client.post("/api/auth/logout")
    assert logout_resp.status_code == 200
    set_cookies = logout_resp.headers.get_list("set-cookie")
    assert len(set_cookies) == 1
    assert "Max-Age=0" in set_cookies[0] or f'{ADMIN_COOKIE_NAME}=""' in set_cookies[0]


async def test_global_error_handlers_sanitize_validation_and_500_errors(
    api_app: FastAPI,
    client: httpx.AsyncClient,
) -> None:
    @api_app.get("/boom")
    def _boom() -> dict[str, str]:
        raise RuntimeError("sensitive internal detail")

    too_short = _rand_str("x")[:6]
    val_resp = await client.post(
        "/api/auth/login",
        json={"admin_username": "admin", "admin_password": too_short},
    )
    assert val_resp.status_code == 422
    body = val_resp.json()
    assert body["error"]["code"] == "validation_error"
    assert too_short not in val_resp.text

    err_resp = await client.get("/boom")
    assert err_resp.status_code == 500
    assert err_resp.json() == {
        "error": {"code": "internal_error", "message": "Internal server error"}
    }
    assert "sensitive internal detail" not in err_resp.text
    assert "Traceback" not in err_resp.text


async def test_login_with_corrupted_argon2_hash_returns_401(
    api_app: FastAPI,
    client: httpx.AsyncClient,
) -> None:
    corrupted_argon2 = (
        "$argon2id$v=19$m=65536,t=3,p=4$aaaaaaaaaaaaaaaaaaaaaa"
        "$aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa"
    )
    api_app.dependency_overrides[get_admin_auth_service] = lambda: AdminAuthService(
        admin_username="admin",
        admin_password_hash=corrupted_argon2,
        session_secret=_rand_str("sign"),
    )

    resp = await client.post(
        "/api/auth/login",
        json={"admin_username": "admin", "admin_password": _rand_str("pw")},
    )
    assert resp.status_code == 401
    assert resp.json()["error"]["code"] == "unauthorized"
