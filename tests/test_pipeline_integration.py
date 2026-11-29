import json
from collections.abc import Callable, Sequence
from datetime import UTC, datetime, timedelta
from typing import Any, cast

import httpx
import pytest
from google import genai
from google.genai.errors import APIError
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from job_hunter.ai.gemini_client import GeminiScorer
from job_hunter.ai.schemas import BatchResponse, VacancyRatingOutput
from job_hunter.db.enums import VacancyStatus
from job_hunter.db.models import CalibrationExample, CandidateProfile, PipelineRun, Vacancy
from job_hunter.db.repo.calibration_repo import CalibrationRepository
from job_hunter.db.repo.pipeline_repo import PipelineRepository
from job_hunter.db.repo.profile_repo import ProfileRepository
from job_hunter.db.repo.vacancy_repo import VacancyRepository
from job_hunter.notifications.telegram_sender import TelegramAlertSender
from job_hunter.schemas.vacancy_schemas import RawVacancy
from job_hunter.services.pipeline_service import PipelineService
from job_hunter.services.vacancy_service import VacancyService
from job_hunter.sources.base import BaseJobSource
from tests.fakes import (
    FakeGenaiClient,
    FakeGenaiResponse,
    FakeSource,
    FakeUsage,
    make_fake_bot_token,
)

pytestmark = [pytest.mark.integration, pytest.mark.asyncio]


def _build_real_pipeline(
    *,
    session: AsyncSession,
    sources: Sequence[BaseJobSource],
    genai_client: FakeGenaiClient,
    telegram_client: httpx.AsyncClient,
    max_ai_jobs_per_run: int = 30,
    max_notifications_per_run: int = 20,
    batch_size: int = 8,
) -> PipelineService:
    vacancy_repo = VacancyRepository(session)
    return PipelineService(
        session=session,
        sources=sources,
        pipeline_repo=PipelineRepository(session),
        profile_repo=ProfileRepository(session),
        calibration_repo=CalibrationRepository(session),
        vacancy_repo=vacancy_repo,
        vacancy_service=VacancyService(vacancy_repo),
        gemini_scorer=GeminiScorer(
            client=cast(genai.Client, genai_client),
            model="gemini-4-hydrogen",
            batch_size=batch_size,
            max_retries=2,
            base_delay=0.0,
        ),
        telegram_sender=TelegramAlertSender(
            client=telegram_client,
            bot_token=make_fake_bot_token(),
            chat_id="123456",
            max_retries=2,
            base_delay=0.0,
            send_delay=0.0,
        ),
        max_ai_jobs_per_run=max_ai_jobs_per_run,
        max_notifications_per_run=max_notifications_per_run,
    )


async def test_pipeline_happy_path_and_idempotent_rerun(
    db_session: AsyncSession,
    db_session_factory: async_sessionmaker[AsyncSession],
    make_raw_vacancy: Callable[..., RawVacancy],
    make_candidate_profile: Callable[..., CandidateProfile],
    make_calibration_example: Callable[..., CalibrationExample],
) -> None:
    db_session.add_all(
        [
            make_candidate_profile(min_notify_score=75),
            make_calibration_example(title="Active Match", is_active=True),
            make_calibration_example(title="Inactive Old Match", is_active=False),
        ]
    )
    await db_session.commit()

    now = datetime.now(UTC)
    vac_match = make_raw_vacancy(
        title="Junior Python Backend",
        company="Unknown",
        location_or_remote=None,
        canonical_url="https://jobs.dou.ua/vacancies/1001/",
        dedup_hash="shared-hash-1001",
        fetched_at=now,
    )
    vac_dup = make_raw_vacancy(
        title="Junior Python Backend",
        company="Unknown",
        location_or_remote=None,
        canonical_url="https://djinni.co/jobs/1001/",
        dedup_hash="shared-hash-1001",
        fetched_at=now,
    )
    vac_low = make_raw_vacancy(
        title="Junior Python API",
        company="BetaTech",
        canonical_url="https://jobs.dou.ua/vacancies/1002/",
        dedup_hash="unique-hash-1002",
        fetched_at=now - timedelta(minutes=1),
    )
    vac_filtered = make_raw_vacancy(
        title="Senior Java Architect",
        company="LegacyCorp",
        canonical_url="https://jobs.dou.ua/vacancies/1003/",
        dedup_hash="unique-hash-1003",
        fetched_at=now - timedelta(minutes=2),
    )

    def _ai_handler(call: int, contents: str) -> FakeGenaiResponse:
        return FakeGenaiResponse(
            parsed=BatchResponse(
                ratings=[
                    VacancyRatingOutput(
                        batch_index=1,
                        score=88,
                        summary="Strong FastAPI and Postgres match.",
                        matched_skills=["Python", "FastAPI"],
                        missing_skills=["Kubernetes"],
                        detected_company="CloudCorp",
                        detected_location="Remote",
                    ),
                    VacancyRatingOutput(
                        batch_index=2,
                        score=60,
                        summary="Partial overlap.",
                        matched_skills=["Python"],
                        missing_skills=["Django"],
                    ),
                ]
            ),
            usage_metadata=FakeUsage(total_token_count=210),
        )

    fake_ai = FakeGenaiClient(_ai_handler)
    tg_requests: list[dict[str, Any]] = []

    def _tg_handler(request: httpx.Request) -> httpx.Response:
        tg_requests.append(json.loads(request.content.decode("utf-8")))
        return httpx.Response(200, json={"ok": True})

    async with httpx.AsyncClient(transport=httpx.MockTransport(_tg_handler)) as tg_client:
        pipeline = _build_real_pipeline(
            session=db_session,
            sources=[
                FakeSource("dou_rss", [vac_match, vac_low, vac_filtered]),
                FakeSource("djini_rss", [vac_dup]),
            ],
            genai_client=fake_ai,
            telegram_client=tg_client,
        )
        run1 = await pipeline.run()

        system_instruction = (
            getattr(fake_ai.aio.models.recorded_configs[0], "system_instruction", "") or ""
        )
        assert "Active Match" in system_instruction
        assert "Inactive Old Match" not in system_instruction

        assert run1.status == "success"
        assert run1.fetched_count == 4
        assert run1.deduped_count == 1
        assert run1.prefiltered_count == 1
        assert run1.ai_scored_count == 2
        assert run1.notified_count == 1
        assert run1.estimated_tokens == 210
        assert len(tg_requests) == 1
        assert "Junior Python Backend" in tg_requests[0]["text"]

        run2 = await pipeline.run()
        assert run2.status == "success"
        assert run2.fetched_count == 4
        assert run2.deduped_count == 4
        assert run2.prefiltered_count == 0
        assert run2.ai_scored_count == 0
        assert run2.notified_count == 0
        assert fake_ai.aio.models.calls == 1
        assert len(tg_requests) == 1

    async with db_session_factory() as verify_session:
        vacancies = list((await verify_session.scalars(select(Vacancy))).all())
        by_title = {v.title: v for v in vacancies}
        assert len(vacancies) == 3

        notified = by_title["Junior Python Backend"]
        assert notified.status == VacancyStatus.NOTIFIED
        assert notified.ai_score == 88
        assert notified.company == "CloudCorp"
        assert notified.location_or_remote == "Remote"
        assert notified.matched_skills == ["Python", "FastAPI"]
        assert notified.missing_skills == ["Kubernetes"]
        assert notified.ai_model_used == "gemini-4-hydrogen"

        assert by_title["Junior Python API"].status == VacancyStatus.SCORED
        assert by_title["Senior Java Architect"].status == VacancyStatus.PREFILTERED

        runs = list((await verify_session.scalars(select(PipelineRun))).all())
        assert len(runs) == 2


async def test_pipeline_respects_ai_limit_and_persists_scores_when_telegram_fails(
    db_session: AsyncSession,
    db_session_factory: async_sessionmaker[AsyncSession],
    make_candidate_profile: Callable[..., CandidateProfile],
    make_calibration_example: Callable[..., CalibrationExample],
    make_vacancy: Callable[..., Vacancy],
) -> None:
    db_session.add_all([make_candidate_profile(min_notify_score=75), make_calibration_example()])
    base_time = datetime.now(UTC)
    for idx in range(4):
        db_session.add(
            make_vacancy(
                title=f"Python Role {idx}",
                fetched_at=base_time - timedelta(minutes=idx),
                status=VacancyStatus.NEW,
            )
        )
    await db_session.commit()

    def _ai_handler(call: int, contents: str) -> FakeGenaiResponse:
        return FakeGenaiResponse(
            parsed=BatchResponse(
                ratings=[
                    VacancyRatingOutput(batch_index=1, score=84, summary="Strong fit."),
                    VacancyRatingOutput(batch_index=2, score=82, summary="Good fit."),
                ]
            ),
            usage_metadata=FakeUsage(total_token_count=100),
        )

    fake_ai = FakeGenaiClient(_ai_handler)
    tg_down = True
    delivered_texts: list[str] = []

    def _tg_handler(request: httpx.Request) -> httpx.Response:
        if tg_down:
            return httpx.Response(500, json={"ok": False, "description": "Internal error"})
        delivered_texts.append(json.loads(request.content.decode("utf-8"))["text"])
        return httpx.Response(200, json={"ok": True})

    async with httpx.AsyncClient(transport=httpx.MockTransport(_tg_handler)) as tg_client:
        pipeline = _build_real_pipeline(
            session=db_session,
            sources=[],
            genai_client=fake_ai,
            telegram_client=tg_client,
            max_ai_jobs_per_run=2,
        )
        run1 = await pipeline.run()
        assert run1.status == "partial_error"
        assert run1.ai_scored_count == 2
        assert run1.notified_count == 0
        assert run1.error_log is not None
        assert "Telegram delivery failed for 2 vacancies" in run1.error_log

        async with db_session_factory() as mid_session:
            mid_statuses = [v.status for v in (await mid_session.scalars(select(Vacancy))).all()]
            assert mid_statuses.count(VacancyStatus.SCORED) == 2
            assert mid_statuses.count(VacancyStatus.NEW) == 2

        tg_down = False
        run2 = await pipeline.run()
        assert run2.status == "success"
        assert run2.ai_scored_count == 2
        assert run2.notified_count == 4
        assert len(delivered_texts) == 4


async def test_pipeline_24h_alert_deadline_skips_stale_scored_vacancies(
    db_session: AsyncSession,
    make_candidate_profile: Callable[..., CandidateProfile],
    make_vacancy: Callable[..., Vacancy],
) -> None:
    now = datetime.now(UTC)
    stale = make_vacancy(
        title="Stale High Match",
        status=VacancyStatus.SCORED,
        ai_score=85,
        ai_summary="Old score.",
        scored_at=now - timedelta(days=3),
    )
    fresh = make_vacancy(
        title="Fresh High Match",
        status=VacancyStatus.SCORED,
        ai_score=85,
        ai_summary="Recent score.",
        scored_at=now - timedelta(hours=1),
    )
    db_session.add_all([make_candidate_profile(min_notify_score=75), stale, fresh])
    await db_session.commit()

    delivered_titles: list[str] = []

    def _tg_handler(request: httpx.Request) -> httpx.Response:
        delivered_titles.append(json.loads(request.content.decode("utf-8"))["text"])
        return httpx.Response(200, json={"ok": True})

    fake_ai = FakeGenaiClient(lambda c, txt: FakeGenaiResponse())
    async with httpx.AsyncClient(transport=httpx.MockTransport(_tg_handler)) as tg_client:
        pipeline = _build_real_pipeline(
            session=db_session,
            sources=[],
            genai_client=fake_ai,
            telegram_client=tg_client,
        )
        run = await pipeline.run()

    assert run.status == "success"
    assert run.notified_count == 1
    assert len(delivered_titles) == 1
    assert "Fresh High Match" in delivered_titles[0]

    await db_session.refresh(stale)
    await db_session.refresh(fresh)
    assert stale.status == VacancyStatus.SCORED
    assert fresh.status == VacancyStatus.NOTIFIED


async def test_pipeline_90d_dedup_window_allows_reposting_old_vacancy(
    db_session: AsyncSession,
    make_candidate_profile: Callable[..., CandidateProfile],
    make_calibration_example: Callable[..., CalibrationExample],
    make_vacancy: Callable[..., Vacancy],
    make_raw_vacancy: Callable[..., RawVacancy],
) -> None:
    shared_url = "https://jobs.dou.ua/vacancies/repost-999/"
    shared_hash = "repost-hash-999"
    old_vacancy = make_vacancy(
        title="Junior Python Developer",
        company="ArchiveCo",
        canonical_url=shared_url,
        dedup_hash=shared_hash,
        status=VacancyStatus.NOTIFIED,
        fetched_at=datetime.now(UTC) - timedelta(days=100),
    )
    db_session.add_all(
        [make_candidate_profile(min_notify_score=75), make_calibration_example(), old_vacancy]
    )
    await db_session.commit()

    reposted = make_raw_vacancy(
        title="Junior Python Developer",
        company="ArchiveCo",
        canonical_url=shared_url,
        dedup_hash=shared_hash,
    )
    fake_ai = FakeGenaiClient(
        lambda c, txt: FakeGenaiResponse(
            parsed=BatchResponse(
                ratings=[VacancyRatingOutput(batch_index=1, score=80, summary="Match.")]
            ),
            usage_metadata=FakeUsage(total_token_count=45),
        )
    )

    async with httpx.AsyncClient(
        transport=httpx.MockTransport(lambda req: httpx.Response(200, json={"ok": True}))
    ) as tg_client:
        pipeline = _build_real_pipeline(
            session=db_session,
            sources=[FakeSource("dou_rss", [reposted])],
            genai_client=fake_ai,
            telegram_client=tg_client,
        )
        run = await pipeline.run()

    assert run.status == "success"
    assert run.fetched_count == 1
    assert run.deduped_count == 0
    assert run.ai_scored_count == 1
    assert run.notified_count == 1


async def test_pipeline_isolates_source_and_ai_batch_failures_in_db(
    db_session: AsyncSession,
    db_session_factory: async_sessionmaker[AsyncSession],
    make_candidate_profile: Callable[..., CandidateProfile],
    make_calibration_example: Callable[..., CalibrationExample],
    make_raw_vacancy: Callable[..., RawVacancy],
) -> None:
    db_session.add_all([make_candidate_profile(min_notify_score=75), make_calibration_example()])
    await db_session.commit()

    now = datetime.now(UTC)
    vac_fail = make_raw_vacancy(
        title="Python Dev FailBatch",
        company="FailCo",
        fetched_at=now,
    )
    vac_ok = make_raw_vacancy(
        title="Python Dev GoodBatch",
        company="GoodCo",
        fetched_at=now - timedelta(minutes=1),
    )

    def _ai_handler(call: int, contents: str) -> FakeGenaiResponse:
        if call == 1:
            raise APIError(400, {"error": {"message": "Bad prompt"}})
        return FakeGenaiResponse(
            parsed=BatchResponse(
                ratings=[VacancyRatingOutput(batch_index=1, score=86, summary="Great fit.")]
            ),
            usage_metadata=FakeUsage(total_token_count=70),
        )

    fake_ai = FakeGenaiClient(_ai_handler)
    async with httpx.AsyncClient(
        transport=httpx.MockTransport(lambda req: httpx.Response(200, json={"ok": True}))
    ) as tg_client:
        pipeline = _build_real_pipeline(
            session=db_session,
            sources=[
                FakeSource("broken_rss", error=RuntimeError("Feed unavailable")),
                FakeSource("dou_rss", [vac_fail, vac_ok]),
            ],
            genai_client=fake_ai,
            telegram_client=tg_client,
            batch_size=1,
        )
        run = await pipeline.run()

    assert run.status == "partial_error"
    assert run.ai_scored_count == 1
    assert run.notified_count == 1
    assert run.error_log is not None
    assert "broken_rss" in run.error_log
    assert "AI scoring failed for 1 vacancies" in run.error_log

    async with db_session_factory() as verify_session:
        rows = list((await verify_session.scalars(select(Vacancy))).all())
        by_title = {v.title: v for v in rows}
        assert by_title["Python Dev FailBatch"].status == VacancyStatus.NEW
        assert by_title["Python Dev GoodBatch"].status == VacancyStatus.NOTIFIED


async def test_pipeline_missing_profile_and_protected_statuses(
    db_session: AsyncSession,
    make_candidate_profile: Callable[..., CandidateProfile],
    make_vacancy: Callable[..., Vacancy],
) -> None:
    fake_ai = FakeGenaiClient(lambda c, txt: FakeGenaiResponse())
    tg_calls = 0

    def _tg_handler(request: httpx.Request) -> httpx.Response:
        nonlocal tg_calls
        tg_calls += 1
        return httpx.Response(200, json={"ok": True})

    async with httpx.AsyncClient(transport=httpx.MockTransport(_tg_handler)) as tg_client:
        pipeline = _build_real_pipeline(
            session=db_session,
            sources=[FakeSource("dou_rss", [])],
            genai_client=fake_ai,
            telegram_client=tg_client,
        )
        failed_run = await pipeline.run()
        assert failed_run.status == "failed"
        assert failed_run.error_log == "Candidate profile not found"
        assert fake_ai.aio.models.calls == 0
        assert tg_calls == 0

        applied = make_vacancy(
            title="Already Applied",
            status=VacancyStatus.APPLIED,
            ai_score=95,
            scored_at=datetime.now(UTC),
        )
        skipped = make_vacancy(
            title="Already Skipped",
            status=VacancyStatus.SKIPPED,
            ai_score=92,
            scored_at=datetime.now(UTC),
        )
        db_session.add_all([make_candidate_profile(min_notify_score=75), applied, skipped])
        await db_session.commit()

        clean_run = await pipeline.run()
        assert clean_run.status == "success"
        assert clean_run.notified_count == 0
        assert tg_calls == 0

        updated = await VacancyRepository(db_session).mark_notified([applied.id, skipped.id])
        assert updated == 0
        await db_session.refresh(applied)
        await db_session.refresh(skipped)
        assert applied.status == VacancyStatus.APPLIED
        assert skipped.status == VacancyStatus.SKIPPED
