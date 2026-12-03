from collections.abc import Awaitable, Callable
from datetime import UTC, datetime, timedelta

import httpx
import pytest
from uuid6 import uuid7

from job_hunter.db.models import PipelineRun

pytestmark = pytest.mark.integration


async def test_runs_endpoints_require_authentication(
    db_client: httpx.AsyncClient,
) -> None:
    target_id = uuid7()

    responses = [
        await db_client.get("/api/runs"),
        await db_client.get(f"/api/runs/{target_id}"),
    ]

    for resp in responses:
        assert resp.status_code == 401
        assert resp.json()["error"]["code"] == "unauthorized"


async def test_list_runs_empty_pagination_and_deterministic_ordering(
    auth_db_client: httpx.AsyncClient,
    seed_entities: Callable[..., Awaitable[None]],
    make_pipeline_run: Callable[..., PipelineRun],
) -> None:
    empty_resp = await auth_db_client.get("/api/runs", params={"limit": 15, "offset": 5})
    assert empty_resp.status_code == 200
    assert empty_resp.json() == {"items": [], "total": 0, "limit": 15, "offset": 5}

    base_time = datetime(2026, 12, 1, 9, 0, tzinfo=UTC)
    tie_a = uuid7()
    tie_b = uuid7()
    tie_high_id, tie_low_id = (tie_a, tie_b) if tie_a > tie_b else (tie_b, tie_a)

    newest = make_pipeline_run(
        started_at=base_time + timedelta(minutes=10),
        status="success",
    )
    tie_high = make_pipeline_run(
        id=tie_high_id,
        started_at=base_time + timedelta(minutes=5),
        status="partial_error",
    )
    tie_low = make_pipeline_run(
        id=tie_low_id,
        started_at=base_time + timedelta(minutes=5),
        status="failed",
    )
    older = make_pipeline_run(
        started_at=base_time + timedelta(minutes=2),
        status="success",
    )
    oldest = make_pipeline_run(
        started_at=base_time,
        status="seed_success",
    )
    await seed_entities(oldest, tie_low, newest, older, tie_high)

    page1 = await auth_db_client.get("/api/runs", params={"limit": 2, "offset": 0})
    assert page1.status_code == 200
    body1 = page1.json()
    assert body1["total"] == 5
    assert body1["limit"] == 2
    assert body1["offset"] == 0
    assert [item["id"] for item in body1["items"]] == [str(newest.id), str(tie_high_id)]

    page2 = await auth_db_client.get("/api/runs", params={"limit": 2, "offset": 2})
    assert page2.status_code == 200
    assert [item["id"] for item in page2.json()["items"]] == [str(tie_low_id), str(older.id)]

    page3 = await auth_db_client.get("/api/runs", params={"limit": 2, "offset": 4})
    assert page3.status_code == 200
    assert [item["id"] for item in page3.json()["items"]] == [str(oldest.id)]

    beyond = await auth_db_client.get("/api/runs", params={"limit": 2, "offset": 10})
    assert beyond.status_code == 200
    assert beyond.json() == {"items": [], "total": 5, "limit": 2, "offset": 10}


async def test_list_runs_status_filter_and_validation(
    auth_db_client: httpx.AsyncClient,
    seed_entities: Callable[..., Awaitable[None]],
    make_pipeline_run: Callable[..., PipelineRun],
) -> None:
    success_run = make_pipeline_run(status="success")
    failed_run = make_pipeline_run(status="failed", error_log="All sources timed out")
    partial_run = make_pipeline_run(
        status="partial_error",
        error_log="AI scoring failed for 2 vacancies",
    )
    await seed_entities(success_run, failed_run, partial_run)

    failed_resp = await auth_db_client.get("/api/runs", params={"status": "failed"})
    assert failed_resp.status_code == 200
    assert [item["id"] for item in failed_resp.json()["items"]] == [str(failed_run.id)]

    partial_resp = await auth_db_client.get("/api/runs", params={"status": "partial_error"})
    assert partial_resp.status_code == 200
    assert [item["id"] for item in partial_resp.json()["items"]] == [str(partial_run.id)]

    whitespace_resp = await auth_db_client.get("/api/runs", params={"status": "   "})
    assert whitespace_resp.status_code == 200
    assert whitespace_resp.json()["total"] == 3

    for bad_params in [{"limit": 200}, {"offset": -1}]:
        invalid_resp = await auth_db_client.get("/api/runs", params=bad_params)
        assert invalid_resp.status_code == 422
        assert invalid_resp.json()["error"]["code"] == "validation_error"


async def test_get_run_detail_and_not_found(
    auth_db_client: httpx.AsyncClient,
    seed_entities: Callable[..., Awaitable[None]],
    make_pipeline_run: Callable[..., PipelineRun],
) -> None:
    started = datetime(2026, 12, 2, 8, 15, tzinfo=UTC)
    finished = datetime(2026, 12, 2, 8, 16, tzinfo=UTC)
    run = make_pipeline_run(
        started_at=started,
        finished_at=finished,
        fetched_count=42,
        deduped_count=12,
        prefiltered_count=8,
        ai_scored_count=22,
        notified_count=3,
        estimated_tokens=4850,
        status="partial_error",
        error_log="Telegram delivery failed for 1 vacancies",
    )
    await seed_entities(run)

    detail_resp = await auth_db_client.get(f"/api/runs/{run.id}")
    assert detail_resp.status_code == 200
    body = detail_resp.json()
    assert body["id"] == str(run.id)
    assert body["fetched_count"] == 42
    assert body["deduped_count"] == 12
    assert body["prefiltered_count"] == 8
    assert body["ai_scored_count"] == 22
    assert body["notified_count"] == 3
    assert body["estimated_tokens"] == 4850
    assert body["status"] == "partial_error"
    assert body["error_log"] == "Telegram delivery failed for 1 vacancies"
    assert body["finished_at"] is not None

    missing_resp = await auth_db_client.get(f"/api/runs/{uuid7()}")
    assert missing_resp.status_code == 404
    assert missing_resp.json()["error"]["code"] == "not_found"
