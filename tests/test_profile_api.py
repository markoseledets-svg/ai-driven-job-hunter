from collections.abc import Awaitable, Callable

import httpx
import pytest
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from job_hunter.db.models import CandidateProfile
from job_hunter.schemas.profile_schemas import PrefilterConfig
from job_hunter.schemas.vacancy_schemas import RawVacancy
from job_hunter.services.prefilter import Prefilter

pytestmark = pytest.mark.integration


async def test_profile_endpoints_require_authentication(
    db_client: httpx.AsyncClient,
) -> None:
    payload = {"resume_text": "Junior Python developer with FastAPI and PostgreSQL experience."}
    responses = [
        await db_client.get("/api/profile"),
        await db_client.put("/api/profile", json=payload),
        await db_client.patch("/api/profile", json={"min_notify_score": 80}),
    ]

    for resp in responses:
        assert resp.status_code == 401
        assert resp.json()["error"]["code"] == "unauthorized"


async def test_profile_empty_state_upsert_defaults_and_singleton(
    auth_db_client: httpx.AsyncClient,
    db_session: AsyncSession,
) -> None:
    empty_get = await auth_db_client.get("/api/profile")
    assert empty_get.status_code == 404
    assert empty_get.json()["error"]["code"] == "not_found"

    empty_patch = await auth_db_client.patch(
        "/api/profile",
        json={"min_notify_score": 80},
    )
    assert empty_patch.status_code == 404
    assert empty_patch.json()["error"]["code"] == "not_found"

    first_put = await auth_db_client.put(
        "/api/profile",
        json={"resume_text": "  Junior Python backend developer with FastAPI and SQLAlchemy.  "},
    )
    assert first_put.status_code == 200
    created = first_put.json()
    assert created["resume_text"] == "Junior Python backend developer with FastAPI and SQLAlchemy."
    assert created["min_notify_score"] == 75
    assert created["prefilter_config"] == {
        "excluded_title_keywords": [],
        "excluded_description_keywords": [],
        "excluded_companies": [],
        "required_any_keywords": [],
        "allowed_languages": ["en", "uk"],
    }

    stored_profile = await db_session.scalar(select(CandidateProfile).limit(1))
    assert stored_profile is not None
    assert stored_profile.prefilter_config == {}

    fetched = await auth_db_client.get("/api/profile")
    assert fetched.status_code == 200
    assert fetched.json() == created

    second_put = await auth_db_client.put(
        "/api/profile",
        json={
            "resume_text": "Updated resume text for Python backend role with PostgreSQL.",
            "min_notify_score": 85,
            "prefilter_config": {"excluded_title_keywords": ["Senior"]},
        },
    )
    assert second_put.status_code == 200
    replaced = second_put.json()
    assert replaced["id"] == created["id"]
    assert replaced["min_notify_score"] == 85
    assert replaced["prefilter_config"]["excluded_title_keywords"] == ["Senior"]

    total_rows = await db_session.scalar(select(func.count(CandidateProfile.id)))
    assert total_rows == 1


async def test_profile_upsert_validation_normalization_and_bounds(
    auth_db_client: httpx.AsyncClient,
) -> None:
    normalized_put = await auth_db_client.put(
        "/api/profile",
        json={
            "resume_text": "Junior Python Developer building FastAPI APIs and Postgres.",
            "min_notify_score": 70,
            "prefilter_config": {
                "excluded_title_keywords": ["  Senior ", "senior", "   ", "Lead"],
                "required_any_keywords": ["Python", "python", " FastAPI "],
                "allowed_languages": [" EN ", "uk", "en"],
            },
        },
    )
    assert normalized_put.status_code == 200
    cfg = normalized_put.json()["prefilter_config"]
    assert cfg["excluded_title_keywords"] == ["Senior", "Lead"]
    assert cfg["required_any_keywords"] == ["Python", "FastAPI"]
    assert cfg["allowed_languages"] == ["en", "uk"]

    empty_langs_put = await auth_db_client.put(
        "/api/profile",
        json={
            "resume_text": "Junior Python Developer building FastAPI APIs and Postgres.",
            "prefilter_config": {"allowed_languages": []},
        },
    )
    assert empty_langs_put.status_code == 200
    assert empty_langs_put.json()["prefilter_config"]["allowed_languages"] == []

    invalid_payloads: list[dict[str, object]] = [
        {
            "resume_text": "Valid resume text longer than twenty characters.",
            "prefilter_config": {"allowed_languages": ["ua"]},
        },
        {"resume_text": "   too short   "},
        {
            "resume_text": "Valid resume text longer than twenty characters.",
            "min_notify_score": 101,
        },
        {
            "resume_text": "Valid resume text longer than twenty characters.",
            "prefilter_config": {"excluded_title_keywords": ["a" * 101]},
        },
        {
            "resume_text": "Valid resume text longer than twenty characters.",
            "prefilter_config": {"excluded_title_keywords": [f"kw-{i}" for i in range(101)]},
        },
    ]

    for payload in invalid_payloads:
        resp = await auth_db_client.put("/api/profile", json=payload)
        assert resp.status_code == 422
        assert resp.json()["error"]["code"] == "validation_error"


async def test_profile_partial_patch_merges_prefilter_and_works_with_prefilter_service(
    auth_db_client: httpx.AsyncClient,
    seed_entities: Callable[..., Awaitable[None]],
    make_candidate_profile: Callable[..., CandidateProfile],
    make_raw_vacancy: Callable[..., RawVacancy],
) -> None:
    profile = make_candidate_profile()
    await seed_entities(profile)

    score_patch = await auth_db_client.patch(
        "/api/profile",
        json={"min_notify_score": 82},
    )
    assert score_patch.status_code == 200
    score_body = score_patch.json()
    assert score_body["min_notify_score"] == 82
    assert score_body["resume_text"] == profile.resume_text
    assert score_body["prefilter_config"]["excluded_title_keywords"] == ["senior", "java"]
    assert score_body["prefilter_config"]["required_any_keywords"] == ["python", "fastapi"]

    prefilter_patch = await auth_db_client.patch(
        "/api/profile",
        json={"prefilter_config": {"excluded_companies": ["  Bad Corp ", "bad corp"]}},
    )
    assert prefilter_patch.status_code == 200

    fetched = await auth_db_client.get("/api/profile")
    assert fetched.status_code == 200
    merged_cfg = fetched.json()["prefilter_config"]
    assert merged_cfg["excluded_companies"] == ["Bad Corp"]
    assert merged_cfg["excluded_title_keywords"] == ["senior", "java"]
    assert merged_cfg["required_any_keywords"] == ["python", "fastapi"]
    assert merged_cfg["allowed_languages"] == ["en", "uk"]

    prefilter = Prefilter(PrefilterConfig.model_validate(merged_cfg))
    assert not prefilter.check(
        make_raw_vacancy(title="Python Developer", company="bad corp", description_raw="FastAPI")
    ).passed
    assert prefilter.check(
        make_raw_vacancy(title="Python Developer", company="Good Corp", description_raw="FastAPI")
    ).passed

    invalid_patches: list[dict[str, object]] = [
        {},
        {"resume_text": None},
        {"prefilter_config": {}},
        {"prefilter_config": {"excluded_companies": None}},
    ]
    for payload in invalid_patches:
        resp = await auth_db_client.patch("/api/profile", json=payload)
        assert resp.status_code == 422
        assert resp.json()["error"]["code"] == "validation_error"


async def test_profile_public_resume_text_upsert_and_patch_clear(
    auth_db_client: httpx.AsyncClient,
) -> None:
    public_summary = "Public Python backend profile: FastAPI, PostgreSQL, Docker, async APIs."
    put_resp = await auth_db_client.put(
        "/api/profile",
        json={
            "resume_text": "Private detailed resume with contacts and internal experience.",
            "public_resume_text": f"  {public_summary}  ",
        },
    )
    assert put_resp.status_code == 200
    assert put_resp.json()["public_resume_text"] == public_summary

    clear_null = await auth_db_client.patch(
        "/api/profile",
        json={"public_resume_text": None},
    )
    assert clear_null.status_code == 200
    assert clear_null.json()["public_resume_text"] is None

    restore = await auth_db_client.patch(
        "/api/profile",
        json={"public_resume_text": public_summary},
    )
    assert restore.status_code == 200
    assert restore.json()["public_resume_text"] == public_summary

    clear_blank = await auth_db_client.patch(
        "/api/profile",
        json={"public_resume_text": "   "},
    )
    assert clear_blank.status_code == 200
    assert clear_blank.json()["public_resume_text"] is None

    too_short = await auth_db_client.patch(
        "/api/profile",
        json={"public_resume_text": "too short"},
    )
    assert too_short.status_code == 422
    assert too_short.json()["error"]["code"] == "validation_error"
