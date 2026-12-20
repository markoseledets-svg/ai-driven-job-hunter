from collections.abc import Awaitable, Callable
from datetime import UTC, datetime, timedelta

import httpx
import pytest
from fastapi import FastAPI
from uuid6 import uuid7

from job_hunter.core.store import TTLStore
from job_hunter.db.models import PipelineRun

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
