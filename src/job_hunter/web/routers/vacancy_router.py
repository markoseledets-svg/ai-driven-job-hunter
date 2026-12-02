from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Query

from job_hunter.schemas.vacancy_schemas import (
    VacancyDetailResponse,
    VacancyListQuery,
    VacancyListResponse,
    VacancyStatusUpdate,
)
from job_hunter.web.dependencies import RequireAdminDep, VacancyServiceDep

router = APIRouter(prefix="/vacancies", tags=["Vacancies"])


@router.get("", response_model=VacancyListResponse, status_code=200)
async def list_vacancies(
    query: Annotated[VacancyListQuery, Query()],
    service: VacancyServiceDep,
    _: RequireAdminDep,
) -> VacancyListResponse:
    return await service.list_vacancies(query=query)


@router.get("/{vacancy_id}", response_model=VacancyDetailResponse, status_code=200)
async def get_vacancy(
    vacancy_id: UUID,
    service: VacancyServiceDep,
    _: RequireAdminDep,
) -> VacancyDetailResponse:
    return await service.get_vacancy_by_id(vacancy_id=vacancy_id)


@router.patch("/{vacancy_id}/status", response_model=VacancyDetailResponse, status_code=200)
async def update_vacancy_status(
    vacancy_id: UUID,
    new_status: VacancyStatusUpdate,
    service: VacancyServiceDep,
    _: RequireAdminDep,
) -> VacancyDetailResponse:
    return await service.update_status(vacancy_id=vacancy_id, new_status=new_status.status)


@router.delete("/{vacancy_id}", status_code=204)
async def delete_vacancy(
    vacancy_id: UUID,
    service: VacancyServiceDep,
    _: RequireAdminDep,
) -> None:
    await service.delete_vacancy(vacancy_id=vacancy_id)
