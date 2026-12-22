import time
from collections.abc import Callable

import httpx
import pyotp
import pytest
from fastapi import FastAPI
from itsdangerous import TimestampSigner, URLSafeTimedSerializer
from uuid6 import uuid7

from job_hunter.core.security import (
    ADMIN_COOKIE_NAME,
    OTP_COOKIE_NAME,
    OTP_SALT,
    OTP_SCOPE,
    generate_token,
    hash_password,
    verify_hashes,
    verify_login,
    verify_otp,
    verify_token,
    verify_token_payload,
)
from job_hunter.core.store import TTLStore
from job_hunter.services.admin_auth_service import AdminAuthService
from job_hunter.web.dependencies import get_admin_auth_service


def _rand_str(prefix: str = "val") -> str:
    return f"{prefix}-{uuid7().hex}"


def _make_auth_service(
    raw_password: str,
    *,
    session_secret: str | None = None,
    otp_session_secret: str | None = None,
    otp_secret: str | None = None,
    ttl_seconds: int = 3600,
    refresh_window_seconds: int = 1800,
    max_session_lifetime_seconds: int = 86_400,
    otp_token_ttl: int = 180,
    max_otp_attempts_per_token: int = 5,
    auth_store: TTLStore | None = None,
    now_fn: Callable[[], float] = time.time,
) -> AdminAuthService:
    return AdminAuthService(
        admin_username="admin",
        admin_password_hash=hash_password(raw_password),
        session_secret=session_secret if session_secret is not None else _rand_str("sign"),
        otp_session_secret=(
            otp_session_secret if otp_session_secret is not None else _rand_str("otp-sign")
        ),
        otp_secret=otp_secret if otp_secret is not None else pyotp.random_base32(),
        ttl_seconds=ttl_seconds,
        refresh_window_seconds=refresh_window_seconds,
        max_session_lifetime_seconds=max_session_lifetime_seconds,
        otp_token_ttl=otp_token_ttl,
        max_otp_attempts_per_token=max_otp_attempts_per_token,
        auth_store=auth_store,
        now_fn=now_fn,
    )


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
        {"scope": "other"}
    )
    assert verify_token(signing_val, non_admin_token, ttl=3600) is None

    # Pre-2FA OTP token must not be accepted as a full admin session token, even with same secret.
    otp_token = generate_token(signing_val, salt=OTP_SALT, scope=OTP_SCOPE)
    assert verify_token(signing_val, otp_token, ttl=3600) is None
    assert (
        verify_token(
            signing_val,
            otp_token,
            ttl=180,
            salt=OTP_SALT,
            expected_scope=OTP_SCOPE,
        )
        is not None
    )

    def _future_timestamp(_self: TimestampSigner) -> int:
        return int(time.time()) + 200

    monkeypatch.setattr(TimestampSigner, "get_timestamp", _future_timestamp)
    assert verify_token(signing_val, issued, ttl=10) is None


def test_security_verify_otp_valid_spaced_invalid_and_bad_secret() -> None:
    totp_val = pyotp.random_base32()
    code = pyotp.TOTP(totp_val).now()

    assert verify_otp(code, totp_val) is True
    assert verify_otp(f" {code[:3]} {code[3:]} ", totp_val) is True
    assert verify_otp("abcdef", totp_val) is False
    assert verify_otp("12345", totp_val) is False
    wrong_code = "000000" if code != "000000" else "999999"
    assert verify_otp(wrong_code, totp_val) is False
    assert verify_otp(code, "not-valid-base32!!!") is False


async def test_health_and_unconfigured_auth_returns_503(
    api_app: FastAPI,
    client: httpx.AsyncClient,
) -> None:
    api_app.dependency_overrides[get_admin_auth_service] = lambda: AdminAuthService(
        admin_username=None,
        admin_password_hash=None,
        session_secret=None,
        otp_session_secret=None,
        otp_secret=None,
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

    # Missing otp_secret must also fail closed with 503.
    api_app.dependency_overrides[get_admin_auth_service] = lambda: AdminAuthService(
        admin_username="admin",
        admin_password_hash=hash_password(_rand_str("pw")),
        session_secret=_rand_str("sign"),
        otp_session_secret=_rand_str("otp-sign"),
        otp_secret=None,
    )
    missing_otp_login = await client.post(
        "/api/auth/login",
        json={"admin_username": "admin", "admin_password": _rand_str("pw")},
    )
    assert missing_otp_login.status_code == 503


async def test_login_verify_otp_me_and_logout_flow(
    api_app: FastAPI,
    client: httpx.AsyncClient,
) -> None:
    raw_input = _rand_str("pw")
    totp_val = pyotp.random_base32()
    service = _make_auth_service(raw_input, otp_secret=totp_val)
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

    # Missing OTP challenge cookie must return 401.
    valid_code = pyotp.TOTP(totp_val).now()
    no_cookie_otp = await client.post("/api/auth/verify-otp", json={"otp": valid_code})
    assert no_cookie_otp.status_code == 401

    login_resp = await client.post(
        "/api/auth/login",
        json={"admin_username": "admin", "admin_password": raw_input},
    )
    assert login_resp.status_code == 200
    assert login_resp.json() == {"otp_required": True}
    otp_cookie_header = login_resp.headers.get("set-cookie", "")
    assert f"{OTP_COOKIE_NAME}=" in otp_cookie_header
    assert "HttpOnly" in otp_cookie_header
    assert "Path=/api/auth" in otp_cookie_header
    assert "Max-Age=180" in otp_cookie_header
    assert "SameSite=strict" in otp_cookie_header

    # Pre-2FA cookie must not grant access to /me.
    pre_2fa_me = await client.get("/api/auth/me")
    assert pre_2fa_me.status_code == 401

    # Invalid TOTP code must be rejected with 401.
    wrong_code = "000000" if valid_code != "000000" else "999999"
    bad_otp = await client.post("/api/auth/verify-otp", json={"otp": wrong_code})
    assert bad_otp.status_code == 401

    # Valid TOTP (including spaced input from Authenticator apps) completes authentication.
    spaced_code = f"{valid_code[:3]} {valid_code[3:]}"
    verify_resp = await client.post("/api/auth/verify-otp", json={"otp": spaced_code})
    assert verify_resp.status_code == 200
    assert verify_resp.json() == {"authenticated": True}
    set_cookies = verify_resp.headers.get_list("set-cookie")
    assert any(f"{OTP_COOKIE_NAME}=" in header and "Max-Age=0" in header for header in set_cookies)
    admin_cookie_headers = [
        header
        for header in set_cookies
        if f"{ADMIN_COOKIE_NAME}=" in header and "Max-Age=3600" in header
    ]
    assert len(admin_cookie_headers) == 1
    assert "HttpOnly" in admin_cookie_headers[0]
    assert "Path=/" in admin_cookie_headers[0]
    assert "SameSite=strict" in admin_cookie_headers[0]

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


async def test_otp_cookie_cannot_bypass_2fa_even_when_secrets_match(
    api_app: FastAPI,
    client: httpx.AsyncClient,
) -> None:
    raw_input = _rand_str("pw")
    shared_val = _rand_str("shared")
    service = _make_auth_service(
        raw_input,
        session_secret=shared_val,
        otp_session_secret=shared_val,
    )
    api_app.dependency_overrides[get_admin_auth_service] = lambda: service

    login_resp = await client.post(
        "/api/auth/login",
        json={"admin_username": "admin", "admin_password": raw_input},
    )
    assert login_resp.status_code == 200
    otp_cookie_val = client.cookies.get(OTP_COOKIE_NAME)
    assert otp_cookie_val is not None

    client.cookies.set(ADMIN_COOKIE_NAME, otp_cookie_val)
    me_resp = await client.get("/api/auth/me")
    assert me_resp.status_code == 401


async def test_sliding_refresh_updates_cookie_and_logout_does_not_overwrite(
    monkeypatch: pytest.MonkeyPatch,
    api_app: FastAPI,
    client: httpx.AsyncClient,
) -> None:
    signing_val = _rand_str("sign")
    real_verify = verify_token_payload

    def _aged_token(
        *,
        token_secret: str,
        token: str,
        ttl: int,
        salt: str = "job-hunter-admin-session",
        expected_scope: str = "admin",
    ) -> tuple[float, dict[str, object]] | None:
        result = real_verify(
            token_secret=token_secret,
            token=token,
            ttl=ttl,
            salt=salt,
            expected_scope=expected_scope,
        )
        if result is None:
            return None
        return 3000.0, result[1]

    monkeypatch.setattr("job_hunter.services.admin_auth_service.verify_token_payload", _aged_token)
    service = _make_auth_service(
        _rand_str("pw"),
        session_secret=signing_val,
        ttl_seconds=3600,
        refresh_window_seconds=1800,
    )
    api_app.dependency_overrides[get_admin_auth_service] = lambda: service
    original_cookie = service.issue_session()
    client.cookies.set(ADMIN_COOKIE_NAME, original_cookie)

    me_resp = await client.get("/api/auth/me")
    assert me_resp.status_code == 200
    assert f"{ADMIN_COOKIE_NAME}=" in me_resp.headers.get("set-cookie", "")
    assert "Max-Age=3600" in me_resp.headers.get("set-cookie", "")
    refreshed_cookie = me_resp.cookies.get(ADMIN_COOKIE_NAME)
    assert refreshed_cookie is not None

    # Parallel request carrying the previous cookie still succeeds (same sid kept).
    client.cookies.clear()
    client.cookies.set(ADMIN_COOKIE_NAME, original_cookie)
    assert (await client.get("/api/auth/me")).status_code == 200

    # Logout on an aging token must delete the cookie, not refresh it, and revoke server-side.
    client.cookies.clear()
    client.cookies.set(ADMIN_COOKIE_NAME, refreshed_cookie)
    logout_resp = await client.post("/api/auth/logout")
    assert logout_resp.status_code == 200
    set_cookies = logout_resp.headers.get_list("set-cookie")
    assert len(set_cookies) == 1
    assert "Max-Age=0" in set_cookies[0] or f'{ADMIN_COOKIE_NAME}=""' in set_cookies[0]

    # Both the previous and refreshed cookies must now be rejected.
    client.cookies.clear()
    client.cookies.set(ADMIN_COOKIE_NAME, original_cookie)
    assert (await client.get("/api/auth/me")).status_code == 401
    client.cookies.clear()
    client.cookies.set(ADMIN_COOKIE_NAME, refreshed_cookie)
    assert (await client.get("/api/auth/me")).status_code == 401


async def test_sliding_refresh_skips_cookie_when_revoked_mid_request(
    monkeypatch: pytest.MonkeyPatch,
    api_app: FastAPI,
    client: httpx.AsyncClient,
) -> None:
    from fastapi import Request

    from job_hunter.web.dependencies import RequireAdminDep

    signing_val = _rand_str("sign")
    real_verify = verify_token_payload

    def _aged_token(
        *,
        token_secret: str,
        token: str,
        ttl: int,
        salt: str = "job-hunter-admin-session",
        expected_scope: str = "admin",
    ) -> tuple[float, dict[str, object]] | None:
        result = real_verify(
            token_secret=token_secret,
            token=token,
            ttl=ttl,
            salt=salt,
            expected_scope=expected_scope,
        )
        if result is None:
            return None
        return 3000.0, result[1]

    monkeypatch.setattr("job_hunter.services.admin_auth_service.verify_token_payload", _aged_token)
    service = _make_auth_service(_rand_str("pw"), session_secret=signing_val)
    api_app.dependency_overrides[get_admin_auth_service] = lambda: service

    @api_app.get("/_test-race-revoke")
    def _race(request: Request, _: RequireAdminDep) -> dict[str, bool]:
        service.revoke_session(request.cookies.get(ADMIN_COOKIE_NAME))
        return {"ok": True}

    client.cookies.set(ADMIN_COOKIE_NAME, service.issue_session())
    resp = await client.get("/_test-race-revoke")
    assert resp.status_code == 200
    assert "set-cookie" not in resp.headers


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
        otp_session_secret=_rand_str("otp-sign"),
        otp_secret=pyotp.random_base32(),
    )

    resp = await client.post(
        "/api/auth/login",
        json={"admin_username": "admin", "admin_password": _rand_str("pw")},
    )
    assert resp.status_code == 401
    assert resp.json()["error"]["code"] == "unauthorized"


async def test_otp_token_is_one_time_use_and_totp_cannot_be_replayed(
    api_app: FastAPI,
    client: httpx.AsyncClient,
) -> None:
    raw_input = _rand_str("pw")
    totp_val = pyotp.random_base32()
    fixed_now = float(int(time.time() // 30) * 30 + 5)
    service = _make_auth_service(
        raw_input,
        otp_secret=totp_val,
        now_fn=lambda: fixed_now,
    )
    api_app.dependency_overrides[get_admin_auth_service] = lambda: service

    login_1 = await client.post(
        "/api/auth/login",
        json={"admin_username": "admin", "admin_password": raw_input},
    )
    assert login_1.status_code == 200
    first_otp_cookie = client.cookies.get(OTP_COOKIE_NAME)
    assert first_otp_cookie is not None

    valid_code = pyotp.TOTP(totp_val).at(fixed_now)
    ok_resp = await client.post("/api/auth/verify-otp", json={"otp": valid_code})
    assert ok_resp.status_code == 200

    # Replaying the consumed pre-2FA cookie must fail even with the same valid code.
    client.cookies.set(OTP_COOKIE_NAME, first_otp_cookie)
    replay_cookie = await client.post("/api/auth/verify-otp", json={"otp": valid_code})
    assert replay_cookie.status_code == 401

    # Fresh pre-2FA cookie with the same TOTP step must also be rejected (replay guard).
    login_2 = await client.post(
        "/api/auth/login",
        json={"admin_username": "admin", "admin_password": raw_input},
    )
    assert login_2.status_code == 200
    replay_step = await client.post("/api/auth/verify-otp", json={"otp": valid_code})
    assert replay_step.status_code == 401


async def test_otp_token_invalidated_after_max_failed_attempts_across_ips(
    api_app: FastAPI,
    client: httpx.AsyncClient,
) -> None:
    raw_input = _rand_str("pw")
    totp_val = pyotp.random_base32()
    fixed_now = float(int(time.time() // 30) * 30 + 5)
    service = _make_auth_service(
        raw_input,
        otp_secret=totp_val,
        max_otp_attempts_per_token=3,
        now_fn=lambda: fixed_now,
    )
    api_app.dependency_overrides[get_admin_auth_service] = lambda: service

    login_resp = await client.post(
        "/api/auth/login",
        json={"admin_username": "admin", "admin_password": raw_input},
    )
    assert login_resp.status_code == 200
    valid_code = pyotp.TOTP(totp_val).at(fixed_now)
    wrong_code = "000000" if valid_code != "000000" else "999999"

    for _ in range(3):
        bad = await client.post("/api/auth/verify-otp", json={"otp": wrong_code})
        assert bad.status_code == 401

    # Even the valid code must fail once the per-token challenge is burned.
    after_burn = await client.post("/api/auth/verify-otp", json={"otp": valid_code})
    assert after_burn.status_code == 401


async def test_logout_revokes_session_server_side(
    api_app: FastAPI,
    client: httpx.AsyncClient,
) -> None:
    service = _make_auth_service(_rand_str("pw"))
    api_app.dependency_overrides[get_admin_auth_service] = lambda: service
    copied_cookie = service.issue_session()
    client.cookies.set(ADMIN_COOKIE_NAME, copied_cookie)

    assert (await client.get("/api/auth/me")).status_code == 200
    assert (await client.post("/api/auth/logout")).status_code == 200

    # Replaying the copied cookie after logout must be rejected by server-side revocation.
    client.cookies.set(ADMIN_COOKIE_NAME, copied_cookie)
    assert (await client.get("/api/auth/me")).status_code == 401


async def test_admin_session_respects_absolute_max_lifetime(
    api_app: FastAPI,
    client: httpx.AsyncClient,
) -> None:
    current_time = 10_000.0
    service = _make_auth_service(
        _rand_str("pw"),
        ttl_seconds=3600,
        max_session_lifetime_seconds=100,
        now_fn=lambda: current_time,
    )
    api_app.dependency_overrides[get_admin_auth_service] = lambda: service
    client.cookies.set(ADMIN_COOKIE_NAME, service.issue_session())

    assert (await client.get("/api/auth/me")).status_code == 200

    current_time += 100.0
    expired_resp = await client.get("/api/auth/me")
    assert expired_resp.status_code == 401
