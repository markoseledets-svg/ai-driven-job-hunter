import asyncio
from datetime import date
from typing import cast

import pytest
from google import genai
from google.genai.errors import APIError

from job_hunter.ai.gemini_client import GeminiScorer
from job_hunter.ai.schemas import DemoFitOutput
from job_hunter.core.exceptions import (
    BadRequestError,
    ServiceUnavailableError,
    TooManyRequestsError,
)
from job_hunter.core.store import TTLStore
from job_hunter.db.models import CandidateProfile
from job_hunter.db.repo.demo_quota_repo import DemoQuotaRepository
from job_hunter.db.repo.profile_repo import ProfileRepository
from job_hunter.services.public_fit_service import PublicFitService
from tests.factories.db_factories import build_candidate_profile
from tests.fakes import (
    FakeGenaiClient,
    FakeGenaiResponse,
    FakeProfileRepo,
    FakeSession,
    FakeUsage,
)


class _FakeQuotaRepo:
    def __init__(self) -> None:
        self._session = FakeSession()
        self.counts: dict[date, int] = {}
        self.consume_calls = 0
        self.refund_calls = 0

    async def try_consume_daily_slot(self, usage_date: date, daily_limit: int) -> int | None:
        self.consume_calls += 1
        current = self.counts.get(usage_date, 0)
        if current >= daily_limit:
            return None
        self.counts[usage_date] = current + 1
        return self.counts[usage_date]

    async def refund_daily_slot(self, usage_date: date) -> None:
        self.refund_calls += 1
        current = self.counts.get(usage_date, 0)
        self.counts[usage_date] = max(0, current - 1)


def _build_service(
    *,
    profile: CandidateProfile | None = None,
    genai_client: FakeGenaiClient | None = None,
    store: TTLStore | None = None,
    enabled: bool = True,
    daily_limit: int = 10,
    ip_hourly_limit: int = 2,
    cache_ttl_seconds: float = 180.0,
) -> tuple[PublicFitService, FakeProfileRepo, _FakeQuotaRepo, FakeGenaiClient]:
    fake_genai = genai_client or FakeGenaiClient(
        lambda call, contents: FakeGenaiResponse(
            parsed=DemoFitOutput(
                score=84,
                verdict="Strong Python FastAPI alignment.",
                matched_skills=["Python", "FastAPI"],
                gaps=["Kubernetes"],
            ),
            usage_metadata=FakeUsage(total_token_count=150),
        )
    )
    scorer = GeminiScorer(
        client=cast(genai.Client, fake_genai) if genai_client is not None or enabled else None,
        base_delay=0.0,
        thinking_level="MINIMAL",
    )
    profile_repo = FakeProfileRepo(profile)
    quota_repo = _FakeQuotaRepo()
    service = PublicFitService(
        profile_repo=cast(ProfileRepository, profile_repo),
        quota_repo=cast(DemoQuotaRepository, quota_repo),
        scorer=scorer,
        store=store or TTLStore(),
        semaphore=asyncio.Semaphore(4),
        enabled=enabled,
        daily_limit=daily_limit,
        ip_hourly_limit=ip_hourly_limit,
        cache_ttl_seconds=cache_ttl_seconds,
    )
    return service, profile_repo, quota_repo, fake_genai


async def test_analyze_fit_disabled_or_unconfigured_raises_503() -> None:
    profile = build_candidate_profile(public_resume_text="Public Python FastAPI summary profile.")
    disabled_service, profile_repo, quota_repo, fake_ai = _build_service(
        profile=profile,
        enabled=False,
    )
    with pytest.raises(ServiceUnavailableError):
        await disabled_service.analyze_fit("Python FastAPI developer role description.", "1.1.1.1")
    assert profile_repo.calls == 0
    assert quota_repo.consume_calls == 0
    assert fake_ai.aio.models.calls == 0

    unconfigured_scorer = GeminiScorer(client=None, api_key=None)
    unconfigured_service = PublicFitService(
        profile_repo=cast(ProfileRepository, FakeProfileRepo(profile)),
        quota_repo=cast(DemoQuotaRepository, _FakeQuotaRepo()),
        scorer=unconfigured_scorer,
        store=TTLStore(),
        semaphore=asyncio.Semaphore(4),
        enabled=True,
    )
    with pytest.raises(ServiceUnavailableError):
        await unconfigured_service.analyze_fit(
            "Python FastAPI developer role description.", "1.1.1.1"
        )


async def test_analyze_fit_rejects_short_text_after_html_sanitization() -> None:
    profile = build_candidate_profile(public_resume_text="Public Python FastAPI summary profile.")
    service, profile_repo, quota_repo, fake_ai = _build_service(profile=profile)

    with pytest.raises(BadRequestError):
        await service.analyze_fit("<script>alert(1)</script><div>short</div>", "1.1.1.1")

    assert profile_repo.calls == 0
    assert quota_repo.consume_calls == 0
    assert fake_ai.aio.models.calls == 0


async def test_analyze_fit_requires_public_resume_no_private_fallback() -> None:
    for public_value in (None, "   "):
        profile = build_candidate_profile(
            resume_text="SECRET PRIVATE RESUME DETAILS",
            public_resume_text=public_value,
        )
        service, _, quota_repo, fake_ai = _build_service(profile=profile)

        with pytest.raises(ServiceUnavailableError):
            await service.analyze_fit(
                "Senior Python backend developer working with FastAPI and PostgreSQL.",
                "1.1.1.1",
            )
        assert quota_repo.consume_calls == 0
        assert fake_ai.aio.models.calls == 0


async def test_analyze_fit_caches_response_and_invalidates_when_public_resume_changes() -> None:
    profile = build_candidate_profile(public_resume_text="Public Python FastAPI summary v1.")
    service, _, quota_repo, fake_ai = _build_service(profile=profile, ip_hourly_limit=2)

    jd = "Looking for a Python Backend Engineer with FastAPI and PostgreSQL experience."
    first = await service.analyze_fit(jd, "10.0.0.1")
    assert first.cached is False
    assert first.remaining_checks == 1
    assert first.hourly_limit == 2
    assert fake_ai.aio.models.calls == 1
    assert quota_repo.consume_calls == 1

    # Same text wrapped in HTML and different casing -> hits 3-minute cache.
    second = await service.analyze_fit(f"<p>{jd.upper()}</p>", "10.0.0.1")
    assert second.cached is True
    assert second.remaining_checks == 1
    assert second.score == first.score
    assert fake_ai.aio.models.calls == 1
    assert quota_repo.consume_calls == 1

    # Updating public_resume_text invalidates the cache key automatically.
    profile.public_resume_text = "Public Python FastAPI and Django summary v2."
    third = await service.analyze_fit(jd, "10.0.0.1")
    assert third.cached is False
    assert third.remaining_checks == 0
    assert fake_ai.aio.models.calls == 2
    assert quota_repo.consume_calls == 2


async def test_analyze_fit_enforces_ip_hourly_limit_on_cache_miss() -> None:
    profile = build_candidate_profile(public_resume_text="Public Python FastAPI summary profile.")
    service, _, quota_repo, fake_ai = _build_service(profile=profile, ip_hourly_limit=2)

    await service.analyze_fit("Python FastAPI backend engineer role number one.", "2.2.2.2")
    await service.analyze_fit("Python PostgreSQL backend engineer role number two.", "2.2.2.2")

    with pytest.raises(TooManyRequestsError):
        await service.analyze_fit("Python Docker backend engineer role number three.", "2.2.2.2")

    assert fake_ai.aio.models.calls == 2
    assert quota_repo.consume_calls == 2


async def test_analyze_fit_enforces_daily_limit_and_refunds_on_ai_error() -> None:
    profile = build_candidate_profile(public_resume_text="Public Python FastAPI summary profile.")
    daily_service, _, daily_quota, daily_ai = _build_service(
        profile=profile,
        daily_limit=1,
        ip_hourly_limit=5,
    )

    await daily_service.analyze_fit("Python FastAPI backend role one for daily limit.", "3.3.3.3")
    with pytest.raises(TooManyRequestsError) as exc_info:
        await daily_service.analyze_fit(
            "Python PostgreSQL backend role two for daily limit.", "3.3.3.4"
        )
    assert exc_info.value.headers is not None
    assert "Retry-After" in exc_info.value.headers
    assert daily_ai.aio.models.calls == 1
    assert daily_quota.consume_calls == 2

    failing_ai = FakeGenaiClient(
        lambda call, contents: (_ for _ in ()).throw(
            APIError(503, {"error": {"message": "Upstream unavailable"}})
        )
    )
    fail_service, _, fail_quota, _ = _build_service(
        profile=profile,
        genai_client=failing_ai,
        daily_limit=5,
    )
    with pytest.raises(ServiceUnavailableError):
        await fail_service.analyze_fit(
            "Python backend engineer role that triggers an upstream AI error.",
            "4.4.4.4",
        )
    assert fail_quota.refund_calls == 1
    assert fail_quota._session.commits == 2
    assert sum(fail_quota.counts.values()) == 0
