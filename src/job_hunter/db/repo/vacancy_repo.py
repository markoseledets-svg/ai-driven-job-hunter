from collections.abc import Sequence
from datetime import UTC, datetime, timedelta
from typing import Any
from uuid import UUID

from sqlalchemy import ColumnElement, UnaryExpression, func, or_, select, update
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import InstrumentedAttribute, defer

from job_hunter.ai.schemas import ScoredVacancy
from job_hunter.db.enums import VacancyStatus
from job_hunter.db.models import Vacancy
from job_hunter.db.repo.base_repo import BaseRepository
from job_hunter.schemas.vacancy_schemas import SortOrder, VacancyListQuery, VacancySortBy

_DEDUP_CHUNK_SIZE = 5000


class VacancyRepository(BaseRepository[Vacancy]):
    def __init__(self, session: AsyncSession) -> None:
        super().__init__(Vacancy, session)

    async def get_dedup_params(
        self,
        urls: set[str],
        hashes: set[str],
        lookback_days: int = 90,
    ) -> tuple[set[str], set[str]]:
        if not urls and not hashes:
            return set(), set()

        cutoff = datetime.now(UTC) - timedelta(days=lookback_days)
        url_list = list(urls)
        hash_list = list(hashes)
        max_len = max(len(url_list), len(hash_list))
        existing_urls: set[str] = set()
        existing_hashes: set[str] = set()

        # Chunk IN (...) lists to stay safely below asyncpg's 32,767 bind-parameter limit.
        for start in range(0, max_len, _DEDUP_CHUNK_SIZE):
            url_chunk = url_list[start : start + _DEDUP_CHUNK_SIZE]
            hash_chunk = hash_list[start : start + _DEDUP_CHUNK_SIZE]
            predicates: list[ColumnElement[bool]] = []
            if url_chunk:
                predicates.append(Vacancy.canonical_url.in_(url_chunk))
            if hash_chunk:
                predicates.append(Vacancy.dedup_hash.in_(hash_chunk))
            stmt = select(Vacancy.canonical_url, Vacancy.dedup_hash).where(
                Vacancy.fetched_at >= cutoff,
                or_(*predicates),
            )
            rows = (await self._session.execute(stmt)).all()
            existing_urls.update(row[0] for row in rows)
            existing_hashes.update(row[1] for row in rows)

        return existing_urls, existing_hashes

    async def list_new_for_scoring(self, limit: int) -> list[Vacancy]:
        stmt = (
            select(Vacancy)
            .where(Vacancy.status == VacancyStatus.NEW)
            .order_by(Vacancy.fetched_at.desc())
            .limit(limit)
        )
        result = await self._session.execute(stmt)
        return list(result.scalars().all())

    async def apply_scores(self, scored: Sequence[ScoredVacancy], model_name: str) -> int:
        if not scored:
            return 0

        by_id = {item.vacancy_id: item for item in scored}
        result = await self._session.execute(select(Vacancy).where(Vacancy.id.in_(by_id.keys())))
        vacancies = list(result.scalars().all())
        now = datetime.now(UTC)

        for vacancy in vacancies:
            rating = by_id[vacancy.id]
            vacancy.ai_score = rating.score
            vacancy.ai_summary = rating.summary
            vacancy.matched_skills = rating.matched_skills
            vacancy.missing_skills = rating.missing_skills
            vacancy.ai_model_used = model_name
            vacancy.scored_at = now
            vacancy.status = VacancyStatus.SCORED

            if (
                vacancy.company == "Unknown"
                and rating.detected_company
                and rating.detected_company.strip()
            ):
                vacancy.company = rating.detected_company.strip()
            if (
                vacancy.location_or_remote is None
                and rating.detected_location
                and rating.detected_location.strip()
            ):
                vacancy.location_or_remote = rating.detected_location.strip()

        await self._session.flush()
        return len(vacancies)

    async def list_latest_scored_for_alert(self, min_score: int, limit: int) -> list[Vacancy]:
        scoring_deadline = datetime.now(UTC) - timedelta(days=1)
        stmt = (
            select(Vacancy)
            .where(
                Vacancy.status == VacancyStatus.SCORED,
                Vacancy.ai_score.is_not(None),
                Vacancy.ai_score >= min_score,
                Vacancy.scored_at > scoring_deadline,
            )
            .order_by(Vacancy.ai_score.desc())
            .limit(limit)
        )
        result = await self._session.execute(stmt)
        return list(result.scalars().all())

    async def mark_notified(self, vacancy_ids: Sequence[UUID]) -> int:
        if not vacancy_ids:
            return 0
        stmt = (
            update(Vacancy)
            .where(
                Vacancy.id.in_(vacancy_ids),
                Vacancy.status == VacancyStatus.SCORED,
            )
            .values(status=VacancyStatus.NOTIFIED)
            .returning(Vacancy.id)
        )
        result = await self._session.execute(stmt)
        return len(result.scalars().all())

    def _build_predicates(self, query_params: VacancyListQuery) -> list[ColumnElement[bool]]:
        predicates: list[ColumnElement[bool]] = []
        if query_params.status:
            predicates.append(Vacancy.status.in_(query_params.status))
        if query_params.source:
            predicates.append(Vacancy.source == query_params.source)
        if query_params.min_score is not None:
            predicates.append(Vacancy.ai_score >= query_params.min_score)
        if query_params.max_score is not None:
            predicates.append(Vacancy.ai_score <= query_params.max_score)
        if query_params.search:
            escaped = (
                query_params.search.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")
            )
            pattern = f"%{escaped}%"
            predicates.append(
                or_(
                    Vacancy.title.ilike(pattern, escape="\\"),
                    Vacancy.company.ilike(pattern, escape="\\"),
                )
            )
        return predicates

    def _build_sort_clause(
        self,
        sort_by: VacancySortBy = VacancySortBy.FETCHED_AT,
        sort_order: SortOrder = SortOrder.DESC,
    ) -> UnaryExpression[Any]:
        sort_map: dict[VacancySortBy, InstrumentedAttribute[Any]] = {
            VacancySortBy.FETCHED_AT: Vacancy.fetched_at,
            VacancySortBy.AI_SCORE: Vacancy.ai_score,
            VacancySortBy.SCORED_AT: Vacancy.scored_at,
        }
        column = sort_map[sort_by]
        if sort_order == SortOrder.ASC:
            return column.asc().nulls_last()
        return column.desc().nulls_last()

    async def get_total_count(self, query: VacancyListQuery) -> int:
        predicates = self._build_predicates(query)
        stmt = select(func.count(Vacancy.id)).where(*predicates)
        return (await self._session.scalar(stmt)) or 0

    async def get_vacancies(self, query: VacancyListQuery) -> list[Vacancy]:
        predicates = self._build_predicates(query)
        sort_clause = self._build_sort_clause(
            sort_by=query.sort_by,
            sort_order=query.sort_order,
        )
        stmt = (
            select(Vacancy)
            .options(defer(Vacancy.description_raw))
            .where(*predicates)
            .order_by(sort_clause, Vacancy.id.desc())
            .limit(query.limit)
            .offset(query.offset)
        )
        result = await self._session.execute(stmt)
        return list(result.scalars().all())

    async def list_skills_since(
        self,
        *,
        cutoff: datetime,
        min_score: int | None = None,
        limit: int = 500,
    ) -> list[tuple[list[str] | None, list[str] | None]]:
        predicates: list[ColumnElement[bool]] = [
            Vacancy.scored_at.is_not(None),
            Vacancy.scored_at >= cutoff,
            Vacancy.status.in_(
                (VacancyStatus.SCORED, VacancyStatus.NOTIFIED, VacancyStatus.APPLIED)
            ),
        ]
        if min_score is not None:
            predicates.append(Vacancy.ai_score >= min_score)

        stmt = (
            select(Vacancy.matched_skills, Vacancy.missing_skills)
            .where(*predicates)
            .order_by(Vacancy.scored_at.desc(), Vacancy.id.desc())
            .limit(limit)
        )
        rows = (await self._session.execute(stmt)).all()
        return [(row[0], row[1]) for row in rows]
