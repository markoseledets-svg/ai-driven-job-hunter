from fastapi import APIRouter

from job_hunter.schemas.profile_schemas import ProfileResponse, ProfileUpdate, ProfileUpsert
from job_hunter.web.dependencies import ProfileServiceDep, RequireAdminDep

router = APIRouter(prefix="/profile", tags=["Candidate Profile"])


@router.get("", response_model=ProfileResponse, status_code=200)
async def get_profile(
    service: ProfileServiceDep,
    _: RequireAdminDep,
) -> ProfileResponse:
    return await service.get_profile()


@router.put("", response_model=ProfileResponse, status_code=200)
async def upsert_profile(
    payload: ProfileUpsert,
    service: ProfileServiceDep,
    _: RequireAdminDep,
) -> ProfileResponse:
    return await service.upsert_profile(profile_data=payload)


@router.patch("", response_model=ProfileResponse, status_code=200)
async def update_profile(
    payload: ProfileUpdate,
    service: ProfileServiceDep,
    _: RequireAdminDep,
) -> ProfileResponse:
    return await service.update_profile(profile_update_data=payload)
