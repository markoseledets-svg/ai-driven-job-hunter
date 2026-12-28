from collections.abc import AsyncIterator, Awaitable, Callable, Iterator
from typing import Any

import httpx
import pyotp
import pytest
from fastapi import FastAPI
from sqlalchemy import text
from sqlalchemy.engine.url import make_url
from sqlalchemy.ext.asyncio import (
    AsyncEngine,
    AsyncSession,
    async_sessionmaker,
    create_async_engine,
)
from sqlalchemy.pool import NullPool
from uuid6 import uuid7

from job_hunter.core.config import settings
from job_hunter.core.security import ADMIN_COOKIE_NAME, hash_password
from job_hunter.db.base import Base
from job_hunter.db.models import CalibrationExample, CandidateProfile, PipelineRun, Vacancy
from job_hunter.schemas.vacancy_schemas import RawVacancy
from job_hunter.services.admin_auth_service import AdminAuthService
from job_hunter.web.app import create_app
from job_hunter.web.dependencies import get_admin_auth_service, get_db_session
from tests.factories.db_factories import (
    build_calibration_example,
    build_candidate_profile,
    build_pipeline_run,
    build_vacancy,
)
from tests.factories.vacancy_factory import RawVacancyFactory
from tests.fakes import FakeSession

_schema_initialized = False


@pytest.fixture
def fake_session() -> FakeSession:
    return FakeSession()


@pytest.fixture
def make_raw_vacancy() -> Callable[..., RawVacancy]:
    def _factory(**overrides: Any) -> RawVacancy:
        return RawVacancyFactory.build(**overrides)

    return _factory


@pytest.fixture
def make_vacancy() -> Callable[..., Vacancy]:
    return build_vacancy


@pytest.fixture
def make_calibration_example() -> Callable[..., CalibrationExample]:
    return build_calibration_example


@pytest.fixture
def make_candidate_profile() -> Callable[..., CandidateProfile]:
    return build_candidate_profile


@pytest.fixture
def make_pipeline_run() -> Callable[..., PipelineRun]:
    return build_pipeline_run


@pytest.fixture
def mock_http_client() -> Callable[..., httpx.AsyncClient]:
    def _factory(
        *,
        text: str | None = None,
        json_data: Any = None,
        status_code: int = 200,
    ) -> httpx.AsyncClient:
        def _handler(request: httpx.Request) -> httpx.Response:
            if json_data is not None:
                return httpx.Response(status_code=status_code, json=json_data)
            return httpx.Response(status_code=status_code, text=text or "")

        return httpx.AsyncClient(transport=httpx.MockTransport(_handler))

    return _factory


@pytest.fixture
def api_app() -> Iterator[FastAPI]:
    application = create_app()
    try:
        yield application
    finally:
        application.dependency_overrides.clear()


@pytest.fixture
async def client(api_app: FastAPI) -> AsyncIterator[httpx.AsyncClient]:
    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(app=api_app, raise_app_exceptions=False),
        base_url="http://testserver",
    ) as async_client:
        yield async_client


@pytest.fixture
def db_client(
    api_app: FastAPI,
    client: httpx.AsyncClient,
    db_session: AsyncSession,
) -> httpx.AsyncClient:
    async def _override_get_db_session() -> AsyncIterator[AsyncSession]:
        yield db_session

    api_app.dependency_overrides[get_db_session] = _override_get_db_session
    return client


@pytest.fixture
def auth_db_client(
    api_app: FastAPI,
    db_client: httpx.AsyncClient,
) -> httpx.AsyncClient:
    raw_input = f"pw-{uuid7().hex}"
    signing_val = f"sign-{uuid7().hex}"
    service = AdminAuthService(
        admin_username="admin",
        admin_password_hash=hash_password(raw_input),
        session_secret=signing_val,
        otp_session_secret=f"otp-sign-{uuid7().hex}",
        otp_secret=pyotp.random_base32(),
        ttl_seconds=3600,
        refresh_window_seconds=1800,
    )
    api_app.dependency_overrides[get_admin_auth_service] = lambda: service
    db_client.cookies.set(ADMIN_COOKIE_NAME, service.issue_session())
    return db_client


@pytest.fixture(scope="session")
def test_db_url() -> str:
    raw_url = settings.test_db_url
    if not raw_url:
        pytest.skip("TEST_DB_URL is not set; skipping PostgreSQL integration tests")
    if raw_url == settings.db_url:
        pytest.fail("TEST_DB_URL must differ from DB_URL because integration tests wipe tables.")

    parsed = make_url(raw_url)
    db_name = parsed.database or ""
    if "test" not in db_name.lower():
        pytest.fail(
            f"Refusing to run integration tests against non-test database {db_name!r}; "
            "database name in TEST_DB_URL must contain 'test'."
        )
    return raw_url


@pytest.fixture
async def db_engine(test_db_url: str) -> AsyncIterator[AsyncEngine]:
    global _schema_initialized

    engine = create_async_engine(
        test_db_url,
        poolclass=NullPool,
        connect_args={"statement_cache_size": 0},
    )
    if not _schema_initialized:
        async with engine.begin() as conn:
            await conn.run_sync(Base.metadata.drop_all)
            await conn.run_sync(Base.metadata.create_all)
        _schema_initialized = True

    try:
        yield engine
    finally:
        await engine.dispose()


@pytest.fixture
def db_session_factory(db_engine: AsyncEngine) -> async_sessionmaker[AsyncSession]:
    return async_sessionmaker(db_engine, expire_on_commit=False)


@pytest.fixture
async def db_session(
    db_engine: AsyncEngine,
    db_session_factory: async_sessionmaker[AsyncSession],
) -> AsyncIterator[AsyncSession]:
    async with db_session_factory() as session:
        try:
            yield session
        finally:
            await session.close()
            async with db_engine.begin() as conn:
                await conn.execute(
                    text(
                        "TRUNCATE TABLE "
                        "vacancy, pipeline_run, calibration_example, candidate_profile, "
                        "daily_usage_quota "
                        "CASCADE"
                    )
                )


@pytest.fixture
def seed_entities(db_session: AsyncSession) -> Callable[..., Awaitable[None]]:
    async def _seed(*entities: Base) -> None:
        db_session.add_all(entities)
        await db_session.commit()

    return _seed
