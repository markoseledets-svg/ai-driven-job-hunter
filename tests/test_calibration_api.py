from collections.abc import Awaitable, Callable
from datetime import UTC, datetime, timedelta

import httpx
import pytest
from uuid6 import uuid7

from job_hunter.db.models import CalibrationExample

pytestmark = pytest.mark.integration


async def test_calibration_endpoints_require_authentication(
    db_client: httpx.AsyncClient,
) -> None:
    target_id = uuid7()

    responses = [
        await db_client.get("/api/calibration-examples"),
        await db_client.get(f"/api/calibration-examples/{target_id}"),
        await db_client.post(
            "/api/calibration-examples",
            json={
                "title": "Junior Python Role",
                "description_snippet": "FastAPI and PostgreSQL backend service.",
                "expected_score": 85,
                "rationale": "Strong stack alignment with backend focus.",
            },
        ),
        await db_client.patch(
            f"/api/calibration-examples/{target_id}",
            json={"expected_score": 50},
        ),
        await db_client.delete(f"/api/calibration-examples/{target_id}"),
    ]

    for resp in responses:
        assert resp.status_code == 401
        assert resp.json()["error"]["code"] == "unauthorized"


async def test_create_and_get_calibration_example(
    auth_db_client: httpx.AsyncClient,
) -> None:
    create_resp = await auth_db_client.post(
        "/api/calibration-examples",
        json={
            "title": "  Python FastAPI Engineer  ",
            "description_snippet": "  Building async APIs with PostgreSQL and Docker.  ",
            "expected_score": 92,
            "rationale": "  Matches core Python stack and junior-friendly scope.  ",
            "is_active": True,
        },
    )
    assert create_resp.status_code == 201
    created = create_resp.json()
    assert created["title"] == "Python FastAPI Engineer"
    assert created["description_snippet"] == "Building async APIs with PostgreSQL and Docker."
    assert created["expected_score"] == 92
    assert created["rationale"] == "Matches core Python stack and junior-friendly scope."
    assert created["is_active"] is True
    assert created["id"]
    assert created["created_at"]

    get_resp = await auth_db_client.get(f"/api/calibration-examples/{created['id']}")
    assert get_resp.status_code == 200
    assert get_resp.json() == created

    missing_resp = await auth_db_client.get(f"/api/calibration-examples/{uuid7()}")
    assert missing_resp.status_code == 404
    assert missing_resp.json()["error"]["code"] == "not_found"


async def test_list_calibration_examples_ordering_and_active_filter(
    auth_db_client: httpx.AsyncClient,
    seed_entities: Callable[..., Awaitable[None]],
    make_calibration_example: Callable[..., CalibrationExample],
) -> None:
    base_time = datetime(2026, 12, 1, 10, 0, tzinfo=UTC)
    active_older = make_calibration_example(
        title="Active Older",
        is_active=True,
        created_at=base_time + timedelta(minutes=1),
    )
    active_newer = make_calibration_example(
        title="Active Newer",
        is_active=True,
        created_at=base_time + timedelta(minutes=2),
    )
    inactive_newest = make_calibration_example(
        title="Inactive Newest",
        is_active=False,
        created_at=base_time + timedelta(minutes=5),
    )
    inactive_older = make_calibration_example(
        title="Inactive Older",
        is_active=False,
        created_at=base_time,
    )
    await seed_entities(inactive_newest, active_older, inactive_older, active_newer)

    all_resp = await auth_db_client.get("/api/calibration-examples")
    assert all_resp.status_code == 200
    assert [item["title"] for item in all_resp.json()] == [
        "Active Newer",
        "Active Older",
        "Inactive Newest",
        "Inactive Older",
    ]

    active_only = await auth_db_client.get(
        "/api/calibration-examples",
        params={"is_active": True},
    )
    assert active_only.status_code == 200
    assert [item["title"] for item in active_only.json()] == [
        "Active Newer",
        "Active Older",
    ]

    inactive_only = await auth_db_client.get(
        "/api/calibration-examples",
        params={"is_active": False},
    )
    assert inactive_only.status_code == 200
    assert [item["title"] for item in inactive_only.json()] == [
        "Inactive Newest",
        "Inactive Older",
    ]


async def test_update_calibration_example_partial_and_edge_cases(
    auth_db_client: httpx.AsyncClient,
    seed_entities: Callable[..., Awaitable[None]],
    make_calibration_example: Callable[..., CalibrationExample],
) -> None:
    example = make_calibration_example(
        title="Original Title",
        description_snippet="Original snippet with FastAPI and SQLAlchemy.",
        expected_score=80,
        rationale="Original rationale for junior backend role.",
        is_active=True,
    )
    await seed_entities(example)

    patch_resp = await auth_db_client.patch(
        f"/api/calibration-examples/{example.id}",
        json={"expected_score": 35, "is_active": False},
    )
    assert patch_resp.status_code == 200
    patched = patch_resp.json()
    assert patched["expected_score"] == 35
    assert patched["is_active"] is False
    assert patched["title"] == "Original Title"
    assert patched["description_snippet"] == "Original snippet with FastAPI and SQLAlchemy."
    assert patched["rationale"] == "Original rationale for junior backend role."

    refetched = await auth_db_client.get(f"/api/calibration-examples/{example.id}")
    assert refetched.status_code == 200
    assert refetched.json() == patched

    empty_patch = await auth_db_client.patch(
        f"/api/calibration-examples/{example.id}",
        json={},
    )
    assert empty_patch.status_code == 422
    assert empty_patch.json()["error"]["code"] == "validation_error"

    null_field_patch = await auth_db_client.patch(
        f"/api/calibration-examples/{example.id}",
        json={"title": None},
    )
    assert null_field_patch.status_code == 422
    assert null_field_patch.json()["error"]["code"] == "validation_error"

    missing_patch = await auth_db_client.patch(
        f"/api/calibration-examples/{uuid7()}",
        json={"expected_score": 50},
    )
    assert missing_patch.status_code == 404
    assert missing_patch.json()["error"]["code"] == "not_found"


async def test_delete_calibration_example_persists_and_is_idempotent(
    auth_db_client: httpx.AsyncClient,
    seed_entities: Callable[..., Awaitable[None]],
    make_calibration_example: Callable[..., CalibrationExample],
) -> None:
    example = make_calibration_example()
    await seed_entities(example)

    del_resp = await auth_db_client.delete(f"/api/calibration-examples/{example.id}")
    assert del_resp.status_code == 204
    assert del_resp.text == ""

    after_get = await auth_db_client.get(f"/api/calibration-examples/{example.id}")
    assert after_get.status_code == 404

    second_del = await auth_db_client.delete(f"/api/calibration-examples/{example.id}")
    assert second_del.status_code == 204

    unknown_del = await auth_db_client.delete(f"/api/calibration-examples/{uuid7()}")
    assert unknown_del.status_code == 204
