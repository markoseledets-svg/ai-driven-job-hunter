import logging
from uuid import UUID

from job_hunter.core.exceptions import ConflictError, NotFoundError
from job_hunter.db.enums import VacancyStatus
from job_hunter.db.models import Vacancy
from job_hunter.db.repo.vacancy_repo import VacancyRepository
from job_hunter.schemas.vacancy_schemas import (
    RawVacancy,
    VacancyDetailResponse,
    VacancyListItem,
    VacancyListQuery,
    VacancyListResponse,
)
from job_hunter.services.prefilter import Prefilter

logger = logging.getLogger(__name__)


class VacancyService:
    def __init__(self, vacancy_repo: VacancyRepository):
        self._vacancy_repo = vacancy_repo

    async def save_unique_vacancies(
        self,
        vacancies: list[RawVacancy],
        pipeline_id: UUID,
        prefilter: Prefilter | None = None,
    ) -> list[Vacancy]:
        if not vacancies:
            return []
        seen_urls = set()
        seen_hashes = set()
        unique_vacancies: list[RawVacancy] = []
        batch_dups = 0
        for vacancy in vacancies:
            if vacancy.canonical_url in seen_urls or vacancy.dedup_hash in seen_hashes:
                batch_dups += 1
                logger.debug(
                    "Skipping in-batch duplicate vacancy source=%s url=%s",
                    vacancy.source,
                    vacancy.canonical_url,
                )
                continue
            seen_urls.add(vacancy.canonical_url)
            seen_hashes.add(vacancy.dedup_hash)
            unique_vacancies.append(vacancy)
        existing_urls, existing_hashes = await self._vacancy_repo.get_dedup_params(
            urls=seen_urls, hashes=seen_hashes
        )
        unique_db_vacancies: list[Vacancy] = []
        db_dups = 0
        prefiltered = 0
        for v in unique_vacancies:
            if v.canonical_url in existing_urls or v.dedup_hash in existing_hashes:
                db_dups += 1
                logger.debug(
                    "Skipping existing DB duplicate vacancy source=%s url=%s",
                    v.source,
                    v.canonical_url,
                )
                continue

            status = VacancyStatus.NEW
            if prefilter is not None and not prefilter.check(v).passed:
                status = VacancyStatus.PREFILTERED
                prefiltered += 1

            unique_db_vacancies.append(
                Vacancy(
                    pipeline_id=pipeline_id,
                    source=v.source,
                    external_id=v.external_id,
                    canonical_url=v.canonical_url,
                    dedup_hash=v.dedup_hash,
                    title=v.title,
                    company=v.company,
                    location_or_remote=v.location_or_remote,
                    salary_raw=v.salary_raw,
                    description_raw=v.description_raw,
                    partial_data=v.partial_data,
                    status=status,
                    fetched_at=v.fetched_at,
                )
            )
        if not unique_db_vacancies:
            logger.info(
                "No unique vacancies to save (incoming=%d, batch_dups=%d, db_dups=%d)",
                len(vacancies),
                batch_dups,
                db_dups,
            )
            return []
        added_vacancies = await self._vacancy_repo.add_many(entities=unique_db_vacancies)
        await self._vacancy_repo._session.commit()
        logger.info(
            "Saved %d unique vacancies (incoming=%d, batch_dups=%d, db_dups=%d, prefiltered=%d)",
            len(added_vacancies),
            len(vacancies),
            batch_dups,
            db_dups,
            prefiltered,
        )
        return added_vacancies

    async def list_vacancies(self, query: VacancyListQuery) -> VacancyListResponse:
        total = await self._vacancy_repo.get_total_count(query=query)
        if total == 0:
            return VacancyListResponse(items=[], total=0, limit=query.limit, offset=query.offset)
        vacancies = await self._vacancy_repo.get_vacancies(query=query)
        return VacancyListResponse(
            items=[VacancyListItem.model_validate(v) for v in vacancies],
            total=total,
            limit=query.limit,
            offset=query.offset,
        )

    async def _get_vacancy_orm(self, vacancy_id: UUID) -> Vacancy:
        vacancy = await self._vacancy_repo.get_by_id(vacancy_id)
        if not vacancy:
            raise NotFoundError("Vacancy not found")
        return vacancy

    async def get_vacancy_by_id(self, vacancy_id: UUID) -> VacancyDetailResponse:
        vacancy = await self._get_vacancy_orm(vacancy_id)
        return VacancyDetailResponse.model_validate(vacancy)

    async def update_status(
        self, vacancy_id: UUID, new_status: VacancyStatus
    ) -> VacancyDetailResponse:
        vacancy = await self._get_vacancy_orm(vacancy_id)
        if vacancy.status == new_status:
            raise ConflictError("New status has to be different from previous.")
        previous_status = vacancy.status
        vacancy.status = new_status
        await self._vacancy_repo._session.commit()
        logger.info(
            "Updated vacancy status id=%s from=%s to=%s",
            vacancy_id,
            previous_status,
            new_status,
        )
        return VacancyDetailResponse.model_validate(vacancy)

    async def delete_vacancy(self, vacancy_id: UUID) -> None:
        await self._vacancy_repo.delete_by_id(vacancy_id)
        await self._vacancy_repo._session.commit()
        logger.info("Deleted vacancy id=%s", vacancy_id)
