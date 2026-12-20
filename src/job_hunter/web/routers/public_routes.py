from fastapi import APIRouter, Response

from job_hunter.schemas.public_schemas import PublicDataResponse
from job_hunter.web.dependencies import PublicServiceDep

router = APIRouter(prefix="/public", tags=["Public"])


@router.get("", response_model=PublicDataResponse, status_code=200)
async def get_public_data(
    response: Response,
    service: PublicServiceDep,
) -> PublicDataResponse:
    response.headers["Cache-Control"] = "public, max-age=60"
    return await service.get_public_metrics()
