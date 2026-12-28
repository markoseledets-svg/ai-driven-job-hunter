import asyncio
from collections.abc import Awaitable, Callable
from datetime import UTC, datetime, timedelta
from typing import cast

import httpx
import pytest
from fastapi import FastAPI
from google import genai
from google.genai.errors import APIError
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker
from uuid6 import uuid7

from job_hunter.ai.gemini_client import GeminiScorer
from job_hunter.ai.schemas import DemoFitOutput
from job_hunter.core.config import settings
from job_hunter.core.store import TTLStore
from job_hunter.db.models import CandidateProfile, PipelineRun
from job_hunter.db.repo.demo_quota_repo import DemoQuotaRepository
from tests.fakes import FakeGenaiClient, FakeGenaiResponse, FakeUsage

pytestmark = pytest.mark.integration


async def test_public_endpoint_empty_db_is_public_and_idle(
    db_client: httpx.AsyncClient,
) -> None:
    resp = await db_client.get("/api/public")

    assert resp.status_code == 200
    assert resp.headers["cache-control"] == "public, max-age=60"
    assert resp.json() == {
        "system_status": "idle",
        "last_run": None,
        "metrics": {
            "total_runs": 0,
            "total_fetched": 0,
            "total_deduped": 0,
            "total_prefiltered": 0,
            "total_ai_scored": 0,
            "total_notified": 0,
            "skipped_percent": 0,
            "total_estimated_tokens": 0,
        },
    }


async def test_public_endpoint_aggregates_metrics_and_hides_internal_errors(
    db_client: httpx.AsyncClient,
    seed_entities: Callable[..., Awaitable[None]],
    make_pipeline_run: Callable[..., PipelineRun],
) -> None:
    now = datetime.now(UTC)
    older_failed = make_pipeline_run(
        started_at=now - timedelta(hours=2),
        finished_at=now - timedelta(hours=2) + timedelta(seconds=45),
        fetched_count=60,
        deduped_count=15,
        prefiltered_count=15,
        ai_scored_count=20,
        notified_count=2,
        estimated_tokens=3000,
        status="failed",
        error_log="Source djinni failed: secret traceback",
    )
    latest_success = make_pipeline_run(
        started_at=now - timedelta(minutes=10),
        finished_at=now - timedelta(minutes=8, seconds=25),
        fetched_count=40,
        deduped_count=10,
        prefiltered_count=12,
        ai_scored_count=18,
        notified_count=4,
        estimated_tokens=2450,
        status="success",
        error_log=None,
    )
    await seed_entities(older_failed, latest_success)

    resp = await db_client.get("/api/public")
    assert resp.status_code == 200
    body = resp.json()

    assert body["system_status"] == "operational"
    assert body["last_run"]["duration_seconds"] == 95
    assert body["last_run"]["started_at"] is not None
    assert body["last_run"]["finished_at"] is not None
    assert set(body["last_run"].keys()) == {"started_at", "finished_at", "duration_seconds"}

    assert body["metrics"] == {
        "total_runs": 2,
        "total_fetched": 100,
        "total_deduped": 25,
        "total_prefiltered": 27,
        "total_ai_scored": 38,
        "total_notified": 6,
        "skipped_percent": 52,
        "total_estimated_tokens": 5450,
    }
    assert "error_log" not in resp.text
    assert "secret traceback" not in resp.text


@pytest.mark.parametrize(
    ("status", "started_ago", "finished_ago", "expected_status", "expect_finished"),
    [
        ("running", timedelta(minutes=5), None, "operational", False),
        ("running", timedelta(minutes=45), None, "degraded", False),
        ("success", timedelta(hours=26), timedelta(hours=25), "degraded", True),
        ("partial_error", timedelta(minutes=10), timedelta(minutes=9), "degraded", True),
        ("failed", timedelta(minutes=10), timedelta(minutes=9), "degraded", True),
    ],
)
async def test_public_endpoint_status_resolution_and_zero_fetched(
    db_client: httpx.AsyncClient,
    seed_entities: Callable[..., Awaitable[None]],
    make_pipeline_run: Callable[..., PipelineRun],
    status: str,
    started_ago: timedelta,
    finished_ago: timedelta | None,
    expected_status: str,
    expect_finished: bool,
) -> None:
    now = datetime.now(UTC)
    run = make_pipeline_run(
        started_at=now - started_ago,
        finished_at=(now - finished_ago) if finished_ago is not None else None,
        fetched_count=0,
        deduped_count=0,
        prefiltered_count=0,
        ai_scored_count=0,
        notified_count=0,
        estimated_tokens=0,
        status=status,
    )
    await seed_entities(run)

    resp = await db_client.get("/api/public")
    assert resp.status_code == 200
    body = resp.json()

    assert body["system_status"] == expected_status
    assert body["metrics"]["skipped_percent"] == 0
    if expect_finished:
        assert body["last_run"]["finished_at"] is not None
        assert body["last_run"]["duration_seconds"] is not None
    else:
        assert body["last_run"]["finished_at"] is None
        assert body["last_run"]["duration_seconds"] is None


async def test_public_endpoint_uses_deterministic_tiebreaker_for_last_run(
    db_client: httpx.AsyncClient,
    seed_entities: Callable[..., Awaitable[None]],
    make_pipeline_run: Callable[..., PipelineRun],
) -> None:
    same_start = datetime.now(UTC) - timedelta(minutes=5)
    id_a, id_b = uuid7(), uuid7()
    high_id, low_id = (id_a, id_b) if id_a > id_b else (id_b, id_a)

    older_tie = make_pipeline_run(
        id=low_id,
        started_at=same_start,
        finished_at=same_start + timedelta(seconds=30),
        status="failed",
    )
    newer_tie = make_pipeline_run(
        id=high_id,
        started_at=same_start,
        finished_at=same_start + timedelta(seconds=60),
        status="success",
    )
    await seed_entities(older_tie, newer_tie)

    resp = await db_client.get("/api/public")
    assert resp.status_code == 200
    body = resp.json()
    assert body["system_status"] == "operational"
    assert body["last_run"]["duration_seconds"] == 60


async def test_public_endpoint_caches_response_until_ttl_expires(
    api_app: FastAPI,
    db_client: httpx.AsyncClient,
    seed_entities: Callable[..., Awaitable[None]],
    make_pipeline_run: Callable[..., PipelineRun],
) -> None:
    current_time = [1000.0]
    api_app.state.store = TTLStore(clock=lambda: current_time[0])

    now = datetime.now(UTC)
    first_run = make_pipeline_run(
        started_at=now - timedelta(minutes=10),
        finished_at=now - timedelta(minutes=9),
        fetched_count=10,
        status="success",
    )
    await seed_entities(first_run)

    first_resp = await db_client.get("/api/public")
    assert first_resp.status_code == 200
    assert first_resp.json()["metrics"]["total_runs"] == 1
    assert first_resp.json()["system_status"] == "operational"

    second_run = make_pipeline_run(
        started_at=now - timedelta(minutes=2),
        finished_at=now - timedelta(minutes=1),
        fetched_count=20,
        status="failed",
    )
    await seed_entities(second_run)

    # Still within 120s TTL -> serves cached snapshot
    current_time[0] += 60.0
    cached_resp = await db_client.get("/api/public")
    assert cached_resp.status_code == 200
    assert cached_resp.json()["metrics"]["total_runs"] == 1
    assert cached_resp.json()["system_status"] == "operational"

    # Past 120s TTL -> refreshes from DB
    current_time[0] += 61.0
    refreshed_resp = await db_client.get("/api/public")
    assert refreshed_resp.status_code == 200
    assert refreshed_resp.json()["metrics"]["total_runs"] == 2
    assert refreshed_resp.json()["metrics"]["total_fetched"] == 30
    assert refreshed_resp.json()["system_status"] == "degraded"


async def test_public_analyze_returns_503_when_disabled_or_public_resume_missing(
    api_app: FastAPI,
    db_client: httpx.AsyncClient,
    seed_entities: Callable[..., Awaitable[None]],
    make_candidate_profile: Callable[..., CandidateProfile],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    jd = "Looking for a Python backend developer with FastAPI and PostgreSQL experience."
    monkeypatch.setattr(settings, "demo_ai_enabled", False)
    disabled_resp = await db_client.post("/api/public/analyze", json={"job_description": jd})
    assert disabled_resp.status_code == 503

    fake_ai = FakeGenaiClient(
        lambda call, contents: FakeGenaiResponse(
            parsed=DemoFitOutput(score=80, verdict="Should never be called."),
            usage_metadata=FakeUsage(total_token_count=50),
        )
    )
    api_app.state.demo_scorer = GeminiScorer(client=cast(genai.Client, fake_ai), base_delay=0.0)
    monkeypatch.setattr(settings, "demo_ai_enabled", True)
    await seed_entities(make_candidate_profile(public_resume_text=None))

    missing_resume_resp = await db_client.post("/api/public/analyze", json={"job_description": jd})
    assert missing_resume_resp.status_code == 503
    assert fake_ai.aio.models.calls == 0


async def test_public_analyze_happy_path_caching_and_ip_rate_limit(
    api_app: FastAPI,
    db_client: httpx.AsyncClient,
    db_session: AsyncSession,
    seed_entities: Callable[..., Awaitable[None]],
    make_candidate_profile: Callable[..., CandidateProfile],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    fake_ai = FakeGenaiClient(
        lambda call, contents: FakeGenaiResponse(
            parsed=DemoFitOutput(
                score=88,
                verdict="Strong Python backend match.",
                matched_skills=["Python", "FastAPI"],
                gaps=["Kubernetes"],
            ),
            usage_metadata=FakeUsage(total_token_count=180),
        )
    )
    api_app.state.demo_scorer = GeminiScorer(client=cast(genai.Client, fake_ai), base_delay=0.0)
    monkeypatch.setattr(settings, "demo_ai_enabled", True)
    monkeypatch.setattr(settings, "demo_ai_daily_limit", 10)
    monkeypatch.setattr(settings, "demo_ai_ip_hourly_limit", 2)
    monkeypatch.setattr(settings, "rate_limit_enabled", True)
    await seed_entities(
        make_candidate_profile(public_resume_text="Python FastAPI backend engineer profile.")
    )

    today_utc = datetime.now(UTC).date()
    jd1 = "Senior Python Backend Engineer using FastAPI, PostgreSQL, and Docker."
    jd2 = "Middle Python Developer building REST APIs with asyncio and SQLAlchemy."
    jd3 = "Python Data Platform Engineer working with Airflow and PostgreSQL."

    r1 = await db_client.post("/api/public/analyze", json={"job_description": jd1})
    assert r1.status_code == 200
    assert r1.headers["cache-control"] == "no-store"
    b1 = r1.json()
    assert b1["score"] == 88
    assert b1["cached"] is False
    assert b1["remaining_checks"] == 1
    assert b1["hourly_limit"] == 2
    assert b1["disclaimer"]
    assert fake_ai.aio.models.calls == 1
    assert await DemoQuotaRepository(db_session).get_daily_usage(today_utc) == 1

    # Duplicate request hits 3-minute cache without consuming IP limit or DB quota.
    r1_cached = await db_client.post("/api/public/analyze", json={"job_description": jd1})
    assert r1_cached.status_code == 200
    assert r1_cached.json()["cached"] is True
    assert r1_cached.json()["remaining_checks"] == 1
    assert fake_ai.aio.models.calls == 1
    assert await DemoQuotaRepository(db_session).get_daily_usage(today_utc) == 1

    r2 = await db_client.post("/api/public/analyze", json={"job_description": jd2})
    assert r2.status_code == 200
    assert r2.json()["cached"] is False
    assert r2.json()["remaining_checks"] == 0
    assert fake_ai.aio.models.calls == 2
    assert await DemoQuotaRepository(db_session).get_daily_usage(today_utc) == 2

    r3 = await db_client.post("/api/public/analyze", json={"job_description": jd3})
    assert r3.status_code == 429
    assert "retry-after" in r3.headers
    assert fake_ai.aio.models.calls == 2
    assert await DemoQuotaRepository(db_session).get_daily_usage(today_utc) == 2


async def test_public_analyze_refunds_daily_quota_on_gemini_failure(
    api_app: FastAPI,
    db_client: httpx.AsyncClient,
    db_session: AsyncSession,
    seed_entities: Callable[..., Awaitable[None]],
    make_candidate_profile: Callable[..., CandidateProfile],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    def _fail(call: int, contents: str) -> FakeGenaiResponse:
        raise APIError(503, {"error": {"message": "Service unavailable"}})

    api_app.state.demo_scorer = GeminiScorer(
        client=cast(genai.Client, FakeGenaiClient(_fail)),
        base_delay=0.0,
    )
    monkeypatch.setattr(settings, "demo_ai_enabled", True)
    monkeypatch.setattr(settings, "demo_ai_daily_limit", 5)
    await seed_entities(
        make_candidate_profile(public_resume_text="Python FastAPI backend engineer profile.")
    )

    resp = await db_client.post(
        "/api/public/analyze",
        json={"job_description": "Python FastAPI backend engineer role triggering AI failure."},
    )
    assert resp.status_code == 503
    today_utc = datetime.now(UTC).date()
    assert await DemoQuotaRepository(db_session).get_daily_usage(today_utc) == 0


async def test_demo_quota_repo_atomic_under_concurrent_sessions(
    db_session: AsyncSession,
    db_session_factory: async_sessionmaker[AsyncSession],
) -> None:
    today_utc = datetime.now(UTC).date()

    async def _attempt() -> int | None:
        async with db_session_factory() as session:
            result = await DemoQuotaRepository(session).try_consume_daily_slot(
                usage_date=today_utc,
                daily_limit=2,
            )
            await session.commit()
            return result

    results = await asyncio.gather(*(_attempt() for _ in range(6)))
    granted = sorted(r for r in results if r is not None)
    denied = [r for r in results if r is None]

    assert granted == [1, 2]
    assert len(denied) == 4
    assert await DemoQuotaRepository(db_session).get_daily_usage(today_utc) == 2
