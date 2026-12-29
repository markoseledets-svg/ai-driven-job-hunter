from types import SimpleNamespace
from typing import Any, cast
from unittest.mock import AsyncMock

import httpx
import pytest
from fastmcp.exceptions import AuthorizationError, ToolError
from fastmcp.server.auth import AccessToken
from uuid6 import uuid7

import job_hunter.mcp.middleware as mcp_middleware_module
import job_hunter.mcp.server as mcp_server_module
from job_hunter.core.config import Settings
from job_hunter.core.exceptions import BadRequestError, NotFoundError
from job_hunter.mcp.auth import validate_mcp_http_settings
from job_hunter.mcp.middleware import EmailAllowlistMiddleware
from job_hunter.mcp.server import create_mcp_server
from tests.fakes import make_fake_bot_token

_VALID_SIGNING_KEY = "a" * 32


def _make_mcp_settings(**overrides: object) -> Settings:
    defaults: dict[str, object] = {
        "db_url": "postgresql+asyncpg://postgres:postgres@127.0.0.1:5433/job_hunter_test",
        "is_production": True,
        "mcp_enabled": True,
        "mcp_db_url": "postgresql+asyncpg://mcp_readonly:pass@127.0.0.1:5433/job_hunter_test",
        "mcp_base_url": "https://mcp.example.com",
        "mcp_google_client_id": "client-id.apps.googleusercontent.com",
        "mcp_google_client_secret": "client-secret",
        "mcp_allowed_email": "owner@example.com",
        "mcp_jwt_signing_key": _VALID_SIGNING_KEY,
    }
    defaults.update(overrides)
    return Settings(**cast(dict[str, Any], defaults))


def _make_access_token(
    *,
    email: str | None = "owner@example.com",
    email_verified: object = True,
) -> AccessToken:
    claims: dict[str, object] = {}
    if email is not None:
        claims["email"] = email
    claims["email_verified"] = email_verified
    return AccessToken(
        token=make_fake_bot_token("mcp"),
        client_id="google-client",
        scopes=["openid", "https://www.googleapis.com/auth/userinfo.email"],
        subject="google-sub-123",
        claims=claims,
    )


def test_validate_mcp_http_settings_rejects_disabled_missing_weak_key_and_non_https() -> None:
    with pytest.raises(RuntimeError, match="MCP_ENABLED"):
        validate_mcp_http_settings(_make_mcp_settings(mcp_enabled=False))

    for field in (
        "mcp_db_url",
        "mcp_base_url",
        "mcp_google_client_id",
        "mcp_google_client_secret",
        "mcp_allowed_email",
        "mcp_jwt_signing_key",
    ):
        with pytest.raises(RuntimeError, match=field.upper()):
            validate_mcp_http_settings(_make_mcp_settings(**{field: "   "}))

    with pytest.raises(RuntimeError, match="32 characters"):
        validate_mcp_http_settings(_make_mcp_settings(mcp_jwt_signing_key="short-key"))

    with pytest.raises(RuntimeError, match="https://"):
        validate_mcp_http_settings(
            _make_mcp_settings(is_production=True, mcp_base_url="http://mcp.example.com")
        )


def test_validate_mcp_http_settings_accepts_valid_production_config() -> None:
    validate_mcp_http_settings(_make_mcp_settings())


@pytest.mark.parametrize(
    ("claim_email", "email_verified"),
    [
        ("owner@example.com", True),
        ("  Owner@Example.COM  ", "true"),
        ("OWNER@example.com", " True "),
    ],
)
async def test_email_allowlist_middleware_allows_verified_owner_email(
    monkeypatch: pytest.MonkeyPatch,
    claim_email: str,
    email_verified: object,
) -> None:
    middleware = EmailAllowlistMiddleware("owner@example.com")
    token = _make_access_token(email=claim_email, email_verified=email_verified)
    monkeypatch.setattr(mcp_middleware_module, "get_access_token", lambda: token)

    call_next = AsyncMock(return_value="allowed-result")
    result = await middleware.on_request(cast(Any, SimpleNamespace()), call_next)

    assert result == "allowed-result"
    call_next.assert_awaited_once()


@pytest.mark.parametrize(
    "token",
    [
        None,
        _make_access_token(email="attacker@example.com", email_verified=True),
        _make_access_token(email=None, email_verified=True),
        _make_access_token(email="owner@example.com", email_verified=False),
        _make_access_token(email="owner@example.com", email_verified="false"),
        _make_access_token(email="owner@example.com", email_verified=None),
    ],
)
async def test_email_allowlist_middleware_rejects_missing_wrong_or_unverified_token(
    monkeypatch: pytest.MonkeyPatch,
    token: AccessToken | None,
) -> None:
    middleware = EmailAllowlistMiddleware("owner@example.com")
    monkeypatch.setattr(mcp_middleware_module, "get_access_token", lambda: token)

    call_next = AsyncMock(return_value="should-not-run")
    with pytest.raises(AuthorizationError):
        await middleware.on_request(cast(Any, SimpleNamespace()), call_next)

    call_next.assert_not_awaited()


@pytest.mark.parametrize("bad_email", [None, "", "   "])
def test_email_allowlist_middleware_rejects_empty_allowed_email(bad_email: str | None) -> None:
    with pytest.raises(ValueError, match="allowed_email"):
        EmailAllowlistMiddleware(bad_email)


async def test_mcp_server_registers_expected_readonly_tools() -> None:
    mcp = create_mcp_server(session_maker=cast(Any, object()))
    tools = await mcp.list_tools()
    tool_names = {tool.name for tool in tools}
    assert tool_names == {
        "list_vacancies",
        "get_vacancy",
        "get_candidate_profile",
        "get_skill_gaps_summary",
    }


async def test_mcp_server_tool_calls_delegate_and_translate_errors_to_tool_error(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    fake_service = SimpleNamespace(
        list_vacancies=AsyncMock(return_value={"items": [], "total": 0, "limit": 20, "offset": 0}),
        get_vacancy=AsyncMock(side_effect=NotFoundError("Vacancy not found")),
        get_candidate_profile=AsyncMock(side_effect=NotFoundError("Candidate profile not found.")),
        get_skill_gaps_summary=AsyncMock(
            side_effect=BadRequestError("days must be between 1 and 365")
        ),
    )

    class _DummySessionCM:
        async def __aenter__(self) -> object:
            return object()

        async def __aexit__(self, *args: object) -> None:
            return None

    def _fake_readonly_session(_sm: object) -> _DummySessionCM:
        return _DummySessionCM()

    def _fake_build_service(_session: object) -> SimpleNamespace:
        return fake_service

    monkeypatch.setattr(mcp_server_module, "readonly_session", _fake_readonly_session)
    monkeypatch.setattr(mcp_server_module, "_build_service", _fake_build_service)

    mcp = create_mcp_server(session_maker=cast(Any, object()))

    # ValidationError in VacancyListQuery -> ToolError
    with pytest.raises(ToolError):
        await mcp.call_tool("list_vacancies", {"min_score": 90, "max_score": 50})

    # Invalid UUID -> ToolError
    with pytest.raises(ToolError, match="Invalid vacancy_id UUID"):
        await mcp.call_tool("get_vacancy", {"vacancy_id": "not-a-uuid"})

    # NotFoundError -> ToolError
    with pytest.raises(ToolError, match="Vacancy not found"):
        await mcp.call_tool("get_vacancy", {"vacancy_id": str(uuid7())})

    with pytest.raises(ToolError, match="Candidate profile not found"):
        await mcp.call_tool("get_candidate_profile", {})

    # BadRequestError -> ToolError
    with pytest.raises(ToolError, match="days must be between 1 and 365"):
        await mcp.call_tool("get_skill_gaps_summary", {"days": 0})


async def test_mcp_server_health_route_returns_ok() -> None:
    mcp = create_mcp_server(session_maker=cast(Any, object()))
    app = mcp.http_app(transport="streamable-http")

    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(app=app),
        base_url="http://testserver",
    ) as client:
        response = await client.get("/health")

    assert response.status_code == 200
    assert response.json() == {"status": "ok", "service": "mcp"}
