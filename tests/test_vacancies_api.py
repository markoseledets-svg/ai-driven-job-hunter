from collections.abc import Callable
from datetime import UTC, datetime, timedelta

import httpx
import pytest
from sqlalchemy.ext.asyncio import AsyncSession
from uuid6 import uuid7

from job_hunter.db.enums import VacancyStatus
from job_hunter.db.models import Vacancy

pytestmark = pytest.mark.integration


async def _seed_vacancies(db_session: AsyncSession, *vacancies: Vacancy) -> None:
    db_session.add_all(vacancies)
    await db_session.commit()


async def test_vacancies_endpoints_require_authentication(
    db_client: httpx.AsyncClient,
) -> None:
    target_id = uuid7()

    responses = [
        await db_client.get("/api/vacancies"),
        await db_client.get(f"/api/vacancies/{target_id}"),
        await db_client.patch(
            f"/api/vacancies/{target_id}/status",
            json={"status": VacancyStatus.APPLIED},
        ),
        await db_client.delete(f"/api/vacancies/{target_id}"),
    ]

    for resp in responses:
        assert resp.status_code == 401
        assert resp.json()["error"]["code"] == "unauthorized"


async def test_list_vacancies_pagination_defaults_and_list_schema(
    auth_db_client: httpx.AsyncClient,
    db_session: AsyncSession,
    make_vacancy: Callable[..., Vacancy],
) -> None:
    empty_resp = await auth_db_client.get("/api/vacancies", params={"limit": 15, "offset": 5})
    assert empty_resp.status_code == 200
    assert empty_resp.json() == {"items": [], "total": 0, "limit": 15, "offset": 5}

    base_time = datetime(2026, 12, 1, 10, 0, tzinfo=UTC)
    vacancies = [
        make_vacancy(
            title=f"Backend Dev {idx}",
            fetched_at=base_time + timedelta(minutes=idx),
        )
        for idx in range(5)
    ]
    await _seed_vacancies(db_session, *vacancies)

    page1 = await auth_db_client.get("/api/vacancies", params={"limit": 2, "offset": 0})
    assert page1.status_code == 200
    body1 = page1.json()
    assert body1["total"] == 5
    assert body1["limit"] == 2
    assert body1["offset"] == 0
    assert [item["title"] for item in body1["items"]] == ["Backend Dev 4", "Backend Dev 3"]
    for item in body1["items"]:
        assert "description_raw" not in item
        assert "external_id" not in item

    page2 = await auth_db_client.get("/api/vacancies", params={"limit": 2, "offset": 2})
    assert page2.status_code == 200
    assert [item["title"] for item in page2.json()["items"]] == ["Backend Dev 2", "Backend Dev 1"]

    page3 = await auth_db_client.get("/api/vacancies", params={"limit": 2, "offset": 4})
    assert page3.status_code == 200
    assert [item["title"] for item in page3.json()["items"]] == ["Backend Dev 0"]

    beyond = await auth_db_client.get("/api/vacancies", params={"limit": 2, "offset": 10})
    assert beyond.status_code == 200
    assert beyond.json() == {"items": [], "total": 5, "limit": 2, "offset": 10}


async def test_list_vacancies_sorting_nulls_last_and_tiebreaker(
    auth_db_client: httpx.AsyncClient,
    db_session: AsyncSession,
    make_vacancy: Callable[..., Vacancy],
) -> None:
    scored_base = datetime(2026, 12, 1, 12, 0, tzinfo=UTC)
    tie_a = uuid7()
    tie_b = uuid7()
    tie_high_id, tie_low_id = (tie_a, tie_b) if tie_a > tie_b else (tie_b, tie_a)

    top = make_vacancy(
        title="Top",
        ai_score=90,
        status=VacancyStatus.SCORED,
        scored_at=scored_base + timedelta(minutes=3),
    )
    tie_high = make_vacancy(
        id=tie_high_id,
        title="Tie High",
        ai_score=75,
        status=VacancyStatus.SCORED,
        scored_at=scored_base + timedelta(minutes=2),
    )
    tie_low = make_vacancy(
        id=tie_low_id,
        title="Tie Low",
        ai_score=75,
        status=VacancyStatus.SCORED,
        scored_at=scored_base + timedelta(minutes=4),
    )
    zero_score = make_vacancy(
        title="Zero",
        ai_score=0,
        status=VacancyStatus.SCORED,
        scored_at=scored_base + timedelta(minutes=1),
    )
    unscored = make_vacancy(
        title="Unscored",
        ai_score=None,
        status=VacancyStatus.NEW,
        scored_at=None,
    )
    await _seed_vacancies(db_session, unscored, tie_low, zero_score, top, tie_high)

    desc_resp = await auth_db_client.get(
        "/api/vacancies",
        params={"sort_by": "ai_score", "sort_order": "desc"},
    )
    assert desc_resp.status_code == 200
    assert [item["title"] for item in desc_resp.json()["items"]] == [
        "Top",
        "Tie High",
        "Tie Low",
        "Zero",
        "Unscored",
    ]

    asc_resp = await auth_db_client.get(
        "/api/vacancies",
        params={"sort_by": "ai_score", "sort_order": "asc"},
    )
    assert asc_resp.status_code == 200
    assert [item["title"] for item in asc_resp.json()["items"]] == [
        "Zero",
        "Tie High",
        "Tie Low",
        "Top",
        "Unscored",
    ]

    scored_at_desc = await auth_db_client.get(
        "/api/vacancies",
        params={"sort_by": "scored_at", "sort_order": "desc"},
    )
    assert scored_at_desc.status_code == 200
    assert [item["title"] for item in scored_at_desc.json()["items"]] == [
        "Tie Low",
        "Top",
        "Tie High",
        "Zero",
        "Unscored",
    ]


async def test_list_vacancies_filters_and_score_boundaries(
    auth_db_client: httpx.AsyncClient,
    db_session: AsyncSession,
    make_vacancy: Callable[..., Vacancy],
) -> None:
    await _seed_vacancies(
        db_session,
        make_vacancy(
            title="Zero DOU",
            source="dou_rss",
            status=VacancyStatus.SCORED,
            ai_score=0,
        ),
        make_vacancy(
            title="Boundary 75 DOU",
            source="dou_rss",
            status=VacancyStatus.SCORED,
            ai_score=75,
        ),
        make_vacancy(
            title="Boundary 90 Djinni",
            source="djinni_rss",
            status=VacancyStatus.NOTIFIED,
            ai_score=90,
        ),
        make_vacancy(
            title="Below 74 Djinni",
            source="djinni_rss",
            status=VacancyStatus.NOTIFIED,
            ai_score=74,
        ),
        make_vacancy(
            title="Skipped High",
            source="dou_rss",
            status=VacancyStatus.SKIPPED,
            ai_score=85,
        ),
        make_vacancy(
            title="Unscored New",
            source="dou_rss",
            status=VacancyStatus.NEW,
            ai_score=None,
        ),
    )

    single_status = await auth_db_client.get("/api/vacancies", params={"status": "SKIPPED"})
    assert single_status.status_code == 200
    assert [i["title"] for i in single_status.json()["items"]] == ["Skipped High"]

    multi_status = await auth_db_client.get(
        "/api/vacancies",
        params=[("status", "SCORED"), ("status", "NOTIFIED"), ("source", "djinni_rss")],
    )
    assert multi_status.status_code == 200
    assert {i["title"] for i in multi_status.json()["items"]} == {
        "Boundary 90 Djinni",
        "Below 74 Djinni",
    }

    zero_bounds = await auth_db_client.get(
        "/api/vacancies",
        params={"min_score": 0, "max_score": 0},
    )
    assert zero_bounds.status_code == 200
    assert [i["title"] for i in zero_bounds.json()["items"]] == ["Zero DOU"]

    range_resp = await auth_db_client.get(
        "/api/vacancies",
        params={"min_score": 75, "max_score": 90},
    )
    assert range_resp.status_code == 200
    assert {i["title"] for i in range_resp.json()["items"]} == {
        "Boundary 75 DOU",
        "Boundary 90 Djinni",
        "Skipped High",
    }

    invalid_range = await auth_db_client.get(
        "/api/vacancies",
        params={"min_score": 90, "max_score": 70},
    )
    assert invalid_range.status_code == 422
    assert invalid_range.json()["error"]["code"] == "validation_error"


async def test_list_vacancies_search_ilike_and_wildcard_escaping(
    auth_db_client: httpx.AsyncClient,
    db_session: AsyncSession,
    make_vacancy: Callable[..., Vacancy],
) -> None:
    await _seed_vacancies(
        db_session,
        make_vacancy(title="Python Backend Engineer", company="Acme Corp"),
        make_vacancy(title="100% Remote Python", company="Beta Inc"),
        make_vacancy(title="1000 Remote Python", company="Gamma Inc"),
        make_vacancy(title="Role py_dev Junior", company="Delta LLC"),
        make_vacancy(title="Role pyXdev Junior", company="Epsilon LLC"),
    )

    by_company = await auth_db_client.get("/api/vacancies", params={"search": "  acme  "})
    assert by_company.status_code == 200
    assert [i["company"] for i in by_company.json()["items"]] == ["Acme Corp"]

    pct_escaped = await auth_db_client.get("/api/vacancies", params={"search": "100%"})
    assert pct_escaped.status_code == 200
    assert [i["title"] for i in pct_escaped.json()["items"]] == ["100% Remote Python"]

    underscore_escaped = await auth_db_client.get("/api/vacancies", params={"search": "py_dev"})
    assert underscore_escaped.status_code == 200
    assert [i["title"] for i in underscore_escaped.json()["items"]] == ["Role py_dev Junior"]

    whitespace_only = await auth_db_client.get("/api/vacancies", params={"search": "   "})
    assert whitespace_only.status_code == 200
    assert whitespace_only.json()["total"] == 5


async def test_get_vacancy_detail_and_not_found(
    auth_db_client: httpx.AsyncClient,
    db_session: AsyncSession,
    make_vacancy: Callable[..., Vacancy],
) -> None:
    vacancy = make_vacancy(
        external_id="ext-12345",
        description_raw="Full vacancy details with PostgreSQL and FastAPI.",
    )
    await _seed_vacancies(db_session, vacancy)

    ok_resp = await auth_db_client.get(f"/api/vacancies/{vacancy.id}")
    assert ok_resp.status_code == 200
    data = ok_resp.json()
    assert data["id"] == str(vacancy.id)
    assert data["external_id"] == "ext-12345"
    assert data["description_raw"] == "Full vacancy details with PostgreSQL and FastAPI."

    missing_resp = await auth_db_client.get(f"/api/vacancies/{uuid7()}")
    assert missing_resp.status_code == 404
    assert missing_resp.json()["error"]["code"] == "not_found"


async def test_update_vacancy_status_persists_and_handles_edge_cases(
    auth_db_client: httpx.AsyncClient,
    db_session: AsyncSession,
    make_vacancy: Callable[..., Vacancy],
) -> None:
    vacancy = make_vacancy(
        status=VacancyStatus.SCORED,
        ai_score=84,
        description_raw="Detailed description preserved on status update.",
    )
    await _seed_vacancies(db_session, vacancy)

    apply_resp = await auth_db_client.patch(
        f"/api/vacancies/{vacancy.id}/status",
        json={"status": VacancyStatus.APPLIED},
    )
    assert apply_resp.status_code == 200
    body = apply_resp.json()
    assert body["status"] == VacancyStatus.APPLIED
    assert body["description_raw"] == "Detailed description preserved on status update."

    refetched = await auth_db_client.get(f"/api/vacancies/{vacancy.id}")
    assert refetched.status_code == 200
    assert refetched.json()["status"] == VacancyStatus.APPLIED

    duplicate_resp = await auth_db_client.patch(
        f"/api/vacancies/{vacancy.id}/status",
        json={"status": VacancyStatus.APPLIED},
    )
    assert duplicate_resp.status_code == 409
    assert duplicate_resp.json()["error"]["code"] == "conflict"

    requeue_resp = await auth_db_client.patch(
        f"/api/vacancies/{vacancy.id}/status",
        json={"status": VacancyStatus.NEW},
    )
    assert requeue_resp.status_code == 200
    assert requeue_resp.json()["status"] == VacancyStatus.NEW

    disallowed_status = await auth_db_client.patch(
        f"/api/vacancies/{vacancy.id}/status",
        json={"status": VacancyStatus.SCORED},
    )
    assert disallowed_status.status_code == 422
    assert disallowed_status.json()["error"]["code"] == "validation_error"

    missing_resp = await auth_db_client.patch(
        f"/api/vacancies/{uuid7()}/status",
        json={"status": VacancyStatus.SKIPPED},
    )
    assert missing_resp.status_code == 404
    assert missing_resp.json()["error"]["code"] == "not_found"


async def test_delete_vacancy_persists_and_is_idempotent(
    auth_db_client: httpx.AsyncClient,
    db_session: AsyncSession,
    make_vacancy: Callable[..., Vacancy],
) -> None:
    vacancy = make_vacancy()
    await _seed_vacancies(db_session, vacancy)

    del_resp = await auth_db_client.delete(f"/api/vacancies/{vacancy.id}")
    assert del_resp.status_code == 204
    assert del_resp.text == ""

    after_get = await auth_db_client.get(f"/api/vacancies/{vacancy.id}")
    assert after_get.status_code == 404

    second_del = await auth_db_client.delete(f"/api/vacancies/{vacancy.id}")
    assert second_del.status_code == 204

    unknown_del = await auth_db_client.delete(f"/api/vacancies/{uuid7()}")
    assert unknown_del.status_code == 204
