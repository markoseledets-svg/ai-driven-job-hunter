import httpx
import pyotp
import pytest
from fastapi import FastAPI
from starlette.types import ASGIApp, Receive, Scope, Send
from uuid6 import uuid7

from job_hunter.core.config import settings
from job_hunter.core.security import hash_password
from job_hunter.core.store import TTLStore
from job_hunter.services.admin_auth_service import AdminAuthService
from job_hunter.web.dependencies import get_admin_auth_service


class _FakeClock:
    def __init__(self, initial: float = 1000.0) -> None:
        self.now = initial

    def __call__(self) -> float:
        return self.now

    def advance(self, seconds: float) -> None:
        self.now += seconds


class _OverrideClientIPASGI:
    def __init__(self, app: ASGIApp, client: tuple[str, int] | None) -> None:
        self._app = app
        self._client = client

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        patched_scope = dict(scope)
        patched_scope["client"] = self._client
        await self._app(patched_scope, receive, send)


def _rand_str(prefix: str) -> str:
    return f"{prefix}-{uuid7().hex}"


def _install_fake_clock(api_app: FastAPI) -> _FakeClock:
    clock = _FakeClock()
    api_app.state.store = TTLStore(clock=clock)
    return clock


async def test_missing_or_empty_client_ip_returns_400(api_app: FastAPI) -> None:
    _install_fake_clock(api_app)

    for bad_client in (None, ("", 0), ("   ", 1234)):
        wrapped = _OverrideClientIPASGI(api_app, bad_client)
        async with httpx.AsyncClient(
            transport=httpx.ASGITransport(app=wrapped),
            base_url="http://testserver",
        ) as custom_client:
            me_resp = await custom_client.get("/api/auth/me")
            assert me_resp.status_code == 400
            assert me_resp.json()["error"]["code"] == "bad_request"

            health_resp = await custom_client.get("/health")
            assert health_resp.status_code == 400
            assert health_resp.json()["error"]["code"] == "bad_request"


async def test_general_rate_limit_enforced_with_headers_and_window_reset(
    monkeypatch: pytest.MonkeyPatch,
    api_app: FastAPI,
    client: httpx.AsyncClient,
) -> None:
    clock = _install_fake_clock(api_app)
    monkeypatch.setattr(settings, "rate_limit_general_max_requests", 3)
    monkeypatch.setattr(settings, "rate_limit_general_window_seconds", 60)

    for expected_remaining in ("2", "1", "0"):
        resp = await client.get("/api/auth/me")
        assert resp.status_code == 401
        assert resp.headers["x-ratelimit-limit"] == "3"
        assert resp.headers["x-ratelimit-remaining"] == expected_remaining

    clock.advance(10.0)
    blocked = await client.get("/api/auth/me")
    assert blocked.status_code == 429
    assert blocked.json()["error"]["code"] == "rate_limit_exceeded"
    assert blocked.headers["retry-after"] == "50"
    assert blocked.headers["x-ratelimit-limit"] == "3"
    assert blocked.headers["x-ratelimit-remaining"] == "0"

    clock.advance(50.0)
    recovered = await client.get("/api/auth/me")
    assert recovered.status_code == 401
    assert recovered.headers["x-ratelimit-remaining"] == "2"


async def test_general_rate_limit_isolates_ips_and_ignores_spoofed_forwarded_for(
    monkeypatch: pytest.MonkeyPatch,
    api_app: FastAPI,
) -> None:
    _install_fake_clock(api_app)
    monkeypatch.setattr(settings, "rate_limit_general_max_requests", 2)
    monkeypatch.setattr(settings, "rate_limit_general_window_seconds", 60)

    app_ip1 = _OverrideClientIPASGI(api_app, ("10.0.0.1", 1001))
    app_ip2 = _OverrideClientIPASGI(api_app, ("10.0.0.2", 1002))

    async with (
        httpx.AsyncClient(
            transport=httpx.ASGITransport(app=app_ip1),
            base_url="http://testserver",
        ) as client_ip1,
        httpx.AsyncClient(
            transport=httpx.ASGITransport(app=app_ip2),
            base_url="http://testserver",
        ) as client_ip2,
    ):
        assert (await client_ip1.get("/api/auth/me")).status_code == 401
        assert (await client_ip1.get("/api/auth/me")).status_code == 401

        spoofed = await client_ip1.get(
            "/api/auth/me",
            headers={"X-Forwarded-For": "203.0.113.99"},
        )
        assert spoofed.status_code == 429

        other_ip_resp = await client_ip2.get("/api/auth/me")
        assert other_ip_resp.status_code == 401
        assert other_ip_resp.headers["x-ratelimit-remaining"] == "1"


async def test_health_has_dedicated_bucket_isolated_from_general_limit(
    monkeypatch: pytest.MonkeyPatch,
    api_app: FastAPI,
    client: httpx.AsyncClient,
) -> None:
    _install_fake_clock(api_app)
    monkeypatch.setattr(settings, "rate_limit_general_max_requests", 2)
    monkeypatch.setattr(settings, "rate_limit_health_max_requests", 3)
    monkeypatch.setattr(settings, "rate_limit_health_window_seconds", 60)

    assert (await client.get("/api/auth/me")).status_code == 401
    assert (await client.get("/api/auth/me")).status_code == 401
    assert (await client.get("/api/auth/me")).status_code == 429

    for expected_remaining in ("2", "1", "0"):
        health_resp = await client.get("/health")
        assert health_resp.status_code == 200
        assert health_resp.headers["x-ratelimit-limit"] == "3"
        assert health_resp.headers["x-ratelimit-remaining"] == expected_remaining

    blocked_health = await client.get("/health")
    assert blocked_health.status_code == 429
    assert blocked_health.headers["retry-after"] == "60"
    assert blocked_health.headers["x-ratelimit-limit"] == "3"


async def test_auth_login_and_otp_have_strict_independent_limits(
    api_app: FastAPI,
    client: httpx.AsyncClient,
) -> None:
    clock = _install_fake_clock(api_app)
    service = AdminAuthService(
        admin_username="admin",
        admin_password_hash=hash_password(_rand_str("pw")),
        session_secret=_rand_str("sign"),
        otp_session_secret=_rand_str("otp-sign"),
        otp_secret=pyotp.random_base32(),
    )
    api_app.dependency_overrides[get_admin_auth_service] = lambda: service

    for _ in range(5):
        resp = await client.post(
            "/api/auth/login",
            json={"admin_username": "admin", "admin_password": _rand_str("wrong")},
        )
        assert resp.status_code == 401

    login_blocked = await client.post(
        "/api/auth/login",
        json={"admin_username": "admin", "admin_password": _rand_str("wrong")},
    )
    assert login_blocked.status_code == 429
    assert login_blocked.headers["retry-after"] == "900"
    assert login_blocked.headers["x-ratelimit-limit"] == "5"
    assert login_blocked.headers["x-ratelimit-remaining"] == "0"

    # Separate bucket for verify-otp must still have all 5 attempts available.
    for _ in range(5):
        otp_resp = await client.post("/api/auth/verify-otp", json={"otp": "000000"})
        assert otp_resp.status_code == 401

    otp_blocked = await client.post("/api/auth/verify-otp", json={"otp": "000000"})
    assert otp_blocked.status_code == 429
    assert otp_blocked.headers["retry-after"] == "300"
    assert otp_blocked.headers["x-ratelimit-limit"] == "5"

    # After 300s OTP window resets while login remains blocked for remaining 600s.
    clock.advance(300.0)
    otp_recovered = await client.post("/api/auth/verify-otp", json={"otp": "000000"})
    assert otp_recovered.status_code == 401

    still_login_blocked = await client.post(
        "/api/auth/login",
        json={"admin_username": "admin", "admin_password": _rand_str("wrong")},
    )
    assert still_login_blocked.status_code == 429
    assert still_login_blocked.headers["retry-after"] == "600"


async def test_cors_headers_present_on_429_and_preflight_skips_limit(
    monkeypatch: pytest.MonkeyPatch,
    api_app: FastAPI,
    client: httpx.AsyncClient,
) -> None:
    _install_fake_clock(api_app)
    monkeypatch.setattr(settings, "rate_limit_general_max_requests", 1)

    preflight = await client.options(
        "/api/auth/me",
        headers={
            "Origin": "http://localhost",
            "Access-Control-Request-Method": "GET",
        },
    )
    assert preflight.status_code == 200
    assert preflight.headers["access-control-allow-origin"] == "http://localhost"

    first = await client.get("/api/auth/me", headers={"Origin": "http://localhost"})
    assert first.status_code == 401

    blocked = await client.get("/api/auth/me", headers={"Origin": "http://localhost"})
    assert blocked.status_code == 429
    assert blocked.headers["access-control-allow-origin"] == "http://localhost"


async def test_ipv6_addresses_in_same_slash64_share_bucket_and_ipv4_mapped_normalizes(
    monkeypatch: pytest.MonkeyPatch,
    api_app: FastAPI,
) -> None:
    _install_fake_clock(api_app)
    monkeypatch.setattr(settings, "rate_limit_general_max_requests", 2)
    monkeypatch.setattr(settings, "rate_limit_general_window_seconds", 60)

    app_v6_a = _OverrideClientIPASGI(api_app, ("2001:db8:abcd:1::1", 1001))
    app_v6_b = _OverrideClientIPASGI(api_app, ("2001:db8:abcd:1::ff", 1002))
    app_v4 = _OverrideClientIPASGI(api_app, ("203.0.113.10", 1003))
    app_v4_mapped = _OverrideClientIPASGI(api_app, ("::ffff:203.0.113.10", 1004))

    async with (
        httpx.AsyncClient(
            transport=httpx.ASGITransport(app=app_v6_a), base_url="http://testserver"
        ) as c_a,
        httpx.AsyncClient(
            transport=httpx.ASGITransport(app=app_v6_b), base_url="http://testserver"
        ) as c_b,
        httpx.AsyncClient(
            transport=httpx.ASGITransport(app=app_v4), base_url="http://testserver"
        ) as c_v4,
        httpx.AsyncClient(
            transport=httpx.ASGITransport(app=app_v4_mapped), base_url="http://testserver"
        ) as c_mapped,
    ):
        assert (await c_a.get("/api/auth/me")).status_code == 401
        assert (await c_b.get("/api/auth/me")).status_code == 401
        assert (await c_a.get("/api/auth/me")).status_code == 429

        assert (await c_v4.get("/api/auth/me")).status_code == 401
        assert (await c_mapped.get("/api/auth/me")).status_code == 401
        assert (await c_v4.get("/api/auth/me")).status_code == 429


async def test_body_size_limit_rejects_oversized_payload_and_long_otp_input(
    api_app: FastAPI,
    client: httpx.AsyncClient,
) -> None:
    _install_fake_clock(api_app)

    oversized = "a" * (1_048_576 + 10)
    big_resp = await client.post(
        "/api/auth/login",
        content=oversized,
        headers={"Content-Type": "application/json"},
    )
    assert big_resp.status_code == 413
    assert big_resp.json()["error"]["code"] == "payload_too_large"

    long_otp_resp = await client.post("/api/auth/verify-otp", json={"otp": "1" * 40})
    assert long_otp_resp.status_code == 422
    assert long_otp_resp.json()["error"]["code"] == "validation_error"


async def test_chunked_oversized_body_returns_413_not_500(
    api_app: FastAPI,
    client: httpx.AsyncClient,
) -> None:
    from collections.abc import AsyncIterator

    _install_fake_clock(api_app)

    async def _chunked_body() -> AsyncIterator[bytes]:
        chunk = b"x" * 300_000
        for _ in range(4):
            yield chunk

    resp = await client.post(
        "/api/auth/login",
        content=_chunked_body(),
        headers={"Content-Type": "application/json"},
    )
    assert resp.status_code == 413
    assert resp.json()["error"]["code"] == "payload_too_large"
