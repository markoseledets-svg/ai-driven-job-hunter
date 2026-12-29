from collections import Counter, defaultdict
from collections.abc import Iterable
from datetime import UTC, datetime, timedelta
from uuid import UUID

from job_hunter.ai.prompts import sanitize_untrusted_text
from job_hunter.core.exceptions import BadRequestError, NotFoundError
from job_hunter.db.repo.profile_repo import ProfileRepository
from job_hunter.db.repo.vacancy_repo import VacancyRepository
from job_hunter.schemas.mcp_schemas import (
    McpSkillCount,
    McpSkillGapsSummary,
    McpVacancyDetail,
)
from job_hunter.schemas.profile_schemas import ProfileResponse
from job_hunter.schemas.vacancy_schemas import (
    VacancyListItem,
    VacancyListQuery,
    VacancyListResponse,
)

_MAX_LIST_LIMIT = 50
_MAX_DESCRIPTION_CHARS = 8000
_MAX_SKILL_WINDOW_DAYS = 365
_MAX_SKILL_TOP_N = 50
_SKILL_SCAN_LIMIT = 500


def _aggregate_skills(
    skill_lists: Iterable[list[str] | None],
    *,
    top_n: int,
) -> list[McpSkillCount]:
    totals: Counter[str] = Counter()
    casing_counts: dict[str, Counter[str]] = defaultdict(Counter)

    for skills in skill_lists:
        if not skills:
            continue
        for raw in skills:
            cleaned = raw.strip()
            if not cleaned:
                continue
            key = cleaned.casefold()
            totals[key] += 1
            casing_counts[key][cleaned] += 1

    aggregated: list[McpSkillCount] = []
    for key, total in totals.items():
        display_name = min(
            casing_counts[key].items(),
            key=lambda item: (-item[1], item[0]),
        )[0]
        aggregated.append(McpSkillCount(skill=display_name, count=total))

    aggregated.sort(key=lambda item: (-item.count, item.skill.casefold()))
    return aggregated[:top_n]


class McpReadService:
    def __init__(
        self,
        vacancy_repo: VacancyRepository,
        profile_repo: ProfileRepository,
    ) -> None:
        self._vacancy_repo = vacancy_repo
        self._profile_repo = profile_repo

    async def list_vacancies(self, query: VacancyListQuery) -> VacancyListResponse:
        capped_query = query.model_copy(update={"limit": min(query.limit, _MAX_LIST_LIMIT)})
        total = await self._vacancy_repo.get_total_count(query=capped_query)
        if total == 0:
            return VacancyListResponse(
                items=[],
                total=0,
                limit=capped_query.limit,
                offset=capped_query.offset,
            )
        vacancies = await self._vacancy_repo.get_vacancies(query=capped_query)
        return VacancyListResponse(
            items=[VacancyListItem.model_validate(v) for v in vacancies],
            total=total,
            limit=capped_query.limit,
            offset=capped_query.offset,
        )

    async def get_vacancy(self, vacancy_id: UUID) -> McpVacancyDetail:
        vacancy = await self._vacancy_repo.get_by_id(vacancy_id)
        if vacancy is None:
            raise NotFoundError("Vacancy not found")

        cleaned = sanitize_untrusted_text(
            vacancy.description_raw,
            max_chars=_MAX_DESCRIPTION_CHARS,
        )
        wrapped = f"<vacancy>\n{cleaned}\n</vacancy>" if cleaned else "<vacancy></vacancy>"
        return McpVacancyDetail(
            id=vacancy.id,
            pipeline_id=vacancy.pipeline_id,
            source=vacancy.source,
            external_id=vacancy.external_id,
            canonical_url=vacancy.canonical_url,
            title=vacancy.title,
            company=vacancy.company,
            location_or_remote=vacancy.location_or_remote,
            salary_raw=vacancy.salary_raw,
            partial_data=vacancy.partial_data,
            status=vacancy.status,
            ai_score=vacancy.ai_score,
            ai_summary=vacancy.ai_summary,
            matched_skills=vacancy.matched_skills,
            missing_skills=vacancy.missing_skills,
            ai_model_used=vacancy.ai_model_used,
            fetched_at=vacancy.fetched_at,
            scored_at=vacancy.scored_at,
            description_sanitized=wrapped,
        )

    async def get_candidate_profile(self) -> ProfileResponse:
        profile = await self._profile_repo.get_profile()
        if profile is None:
            raise NotFoundError("Candidate profile not found.")
        return ProfileResponse.model_validate(profile)

    async def get_skill_gaps_summary(
        self,
        *,
        days: int = 30,
        min_score: int | None = 60,
        top_n: int = 15,
    ) -> McpSkillGapsSummary:
        if not 1 <= days <= _MAX_SKILL_WINDOW_DAYS:
            raise BadRequestError(f"days must be between 1 and {_MAX_SKILL_WINDOW_DAYS}")
        if not 1 <= top_n <= _MAX_SKILL_TOP_N:
            raise BadRequestError(f"top_n must be between 1 and {_MAX_SKILL_TOP_N}")
        if min_score is not None and not 0 <= min_score <= 100:
            raise BadRequestError("min_score must be between 0 and 100")

        cutoff = datetime.now(UTC) - timedelta(days=days)
        rows = await self._vacancy_repo.list_skills_since(
            cutoff=cutoff,
            min_score=min_score,
            limit=_SKILL_SCAN_LIMIT,
        )
        top_matched = _aggregate_skills((row[0] for row in rows), top_n=top_n)
        top_missing = _aggregate_skills((row[1] for row in rows), top_n=top_n)
        return McpSkillGapsSummary(
            window_days=days,
            min_score=min_score,
            vacancies_analyzed=len(rows),
            top_missing_skills=top_missing,
            top_matched_skills=top_matched,
        )
