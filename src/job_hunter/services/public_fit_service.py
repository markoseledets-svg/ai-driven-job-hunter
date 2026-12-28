import logging
from asyncio import Semaphore
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from hashlib import sha256

from job_hunter.ai.gemini_client import GeminiScorer
from job_hunter.ai.prompts import sanitize_untrusted_text
from job_hunter.core.exceptions import (
    BadRequestError,
    ServiceUnavailableError,
    TooManyRequestsError,
)
from job_hunter.core.rate_limit import check_rate_limit
from job_hunter.core.store import TTLStore
from job_hunter.db.repo.demo_quota_repo import DemoQuotaRepository
from job_hunter.db.repo.profile_repo import ProfileRepository
from job_hunter.schemas.public_schemas import PublicFitResponse

logger = logging.getLogger(__name__)

PUBLIC_ANALYZE_RATE_LIMIT_SCOPE = "public_analyze"
PUBLIC_ANALYZE_WINDOW_SECONDS = 3600
PUBLIC_FIT_DISCLAIMER = (
    "Evaluated against a condensed public profile summary — scores are indicative."
)
_MIN_READABLE_JD_CHARS = 30
_MAX_SANITIZED_JD_CHARS = 4000


@dataclass(frozen=True, slots=True)
class _CachedDemoFit:
    score: int
    verdict: str
    matched_skills: list[str]
    gaps: list[str]


def _seconds_until_next_utc_day(now: datetime) -> int:
    next_day = datetime(now.year, now.month, now.day, tzinfo=UTC) + timedelta(days=1)
    return max(1, int((next_day - now).total_seconds()))


def _build_cache_key(sanitized_jd: str, public_resume_text: str) -> str:
    raw = f"{sanitized_jd.casefold()}\0{public_resume_text}".encode()
    return f"public:fit:{sha256(raw).hexdigest()}"


class PublicFitService:
    def __init__(
        self,
        profile_repo: ProfileRepository,
        quota_repo: DemoQuotaRepository,
        scorer: GeminiScorer,
        store: TTLStore,
        semaphore: Semaphore,
        *,
        enabled: bool = True,
        daily_limit: int = 10,
        ip_hourly_limit: int = 2,
        cache_ttl_seconds: float = 180.0,
        timeout_seconds: float = 15.0,
        max_output_tokens: int = 1024,
        ip_rate_limit_enabled: bool = True,
    ) -> None:
        self._profile_repo = profile_repo
        self._quota_repo = quota_repo
        self._scorer = scorer
        self._store = store
        self._semaphore = semaphore
        self._enabled = enabled
        self._daily_limit = daily_limit
        self._ip_hourly_limit = ip_hourly_limit
        self._cache_ttl_seconds = cache_ttl_seconds
        self._timeout_seconds = timeout_seconds
        self._max_output_tokens = max_output_tokens
        self._ip_rate_limit_enabled = ip_rate_limit_enabled

    def _get_remaining_ip_checks(self, ip_address: str) -> int:
        if not self._ip_rate_limit_enabled:
            return self._ip_hourly_limit
        used = self._store.get(f"rl:{PUBLIC_ANALYZE_RATE_LIMIT_SCOPE}:{ip_address}")
        used_count = used if isinstance(used, int) and not isinstance(used, bool) else 0
        return max(0, self._ip_hourly_limit - used_count)

    async def analyze_fit(self, job_desc: str, ip_address: str) -> PublicFitResponse:
        if not self._enabled or not self._scorer.is_configured:
            logger.warning("Public AI fit demo is disabled or not configured")
            raise ServiceUnavailableError("Public fit demo is temporarily unavailable.")

        sanitized = sanitize_untrusted_text(job_desc, max_chars=_MAX_SANITIZED_JD_CHARS)
        if len(sanitized) < _MIN_READABLE_JD_CHARS:
            raise BadRequestError("Job description must contain at least 30 readable characters.")

        profile = await self._profile_repo.get_profile()
        public_resume = (
            profile.public_resume_text.strip()
            if profile is not None and profile.public_resume_text
            else ""
        )
        if not public_resume:
            logger.warning("Public AI fit demo unavailable: public_resume_text is not set")
            raise ServiceUnavailableError("Public fit demo is temporarily unavailable.")

        cache_key = _build_cache_key(sanitized, public_resume)
        cached = self._store.get(cache_key)
        if isinstance(cached, _CachedDemoFit):
            return PublicFitResponse(
                score=cached.score,
                verdict=cached.verdict,
                matched_skills=cached.matched_skills,
                gaps=cached.gaps,
                remaining_checks=self._get_remaining_ip_checks(ip_address),
                hourly_limit=self._ip_hourly_limit,
                cached=True,
                disclaimer=PUBLIC_FIT_DISCLAIMER,
            )

        if self._ip_rate_limit_enabled:
            rate_result = check_rate_limit(
                self._store,
                scope=PUBLIC_ANALYZE_RATE_LIMIT_SCOPE,
                client_ip=ip_address,
                max_requests=self._ip_hourly_limit,
                window_seconds=PUBLIC_ANALYZE_WINDOW_SECONDS,
            )
            remaining_checks = rate_result.remaining
        else:
            remaining_checks = self._ip_hourly_limit

        now = datetime.now(UTC)
        today_utc = now.date()
        used_today = await self._quota_repo.try_consume_daily_slot(
            usage_date=today_utc,
            daily_limit=self._daily_limit,
        )
        await self._quota_repo._session.commit()
        if used_today is None:
            logger.warning("Public AI fit demo daily quota exhausted (date=%s)", today_utc)
            raise TooManyRequestsError(
                "Daily demo limit reached. Please try again tomorrow.",
                retry_after=_seconds_until_next_utc_day(now),
            )

        try:
            async with self._semaphore:
                result = await self._scorer.score_demo_vacancy(
                    job_description=sanitized,
                    public_resume_text=public_resume,
                    timeout_seconds=self._timeout_seconds,
                    max_output_tokens=self._max_output_tokens,
                )
        except Exception:
            logger.exception("Public AI fit analysis failed (date=%s)", today_utc)
            try:
                await self._quota_repo.refund_daily_slot(today_utc)
                await self._quota_repo._session.commit()
            except Exception:
                logger.exception("Failed to refund daily demo quota (date=%s)", today_utc)
                await self._quota_repo._session.rollback()
            raise ServiceUnavailableError(
                "AI fit analysis is temporarily unavailable. Please try again."
            ) from None

        self._store.set(
            cache_key,
            _CachedDemoFit(
                score=result.score,
                verdict=result.verdict,
                matched_skills=result.matched_skills,
                gaps=result.gaps,
            ),
            ttl_seconds=self._cache_ttl_seconds,
        )

        logger.info(
            "Public AI fit analysis succeeded (score=%d, tokens=%d, used_today=%d/%d)",
            result.score,
            result.total_tokens,
            used_today,
            self._daily_limit,
        )
        return PublicFitResponse(
            score=result.score,
            verdict=result.verdict,
            matched_skills=result.matched_skills,
            gaps=result.gaps,
            remaining_checks=remaining_checks,
            hourly_limit=self._ip_hourly_limit,
            cached=False,
            disclaimer=PUBLIC_FIT_DISCLAIMER,
        )
