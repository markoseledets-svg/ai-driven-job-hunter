from fastapi import APIRouter, Request, Response

from job_hunter.core.rate_limit import extract_client_ip
from job_hunter.schemas.public_schemas import (
    PublicDataResponse,
    PublicFitRequest,
    PublicFitResponse,
)
from job_hunter.web.dependencies import PublicFitServiceDep, PublicServiceDep

router = APIRouter(prefix="/public", tags=["Public"])


@router.get("", response_model=PublicDataResponse, status_code=200)
async def get_public_data(
    response: Response,
    service: PublicServiceDep,
) -> PublicDataResponse:
    response.headers["Cache-Control"] = "public, max-age=60"
    return await service.get_public_metrics()


@router.post("/analyze", response_model=PublicFitResponse, status_code=200)
async def analyze_public_fit(
    request: Request,
    response: Response,
    payload: PublicFitRequest,
    service: PublicFitServiceDep,
) -> PublicFitResponse:
    client_ip = extract_client_ip(request)
    response.headers["Cache-Control"] = "no-store"
    return await service.analyze_fit(
        job_desc=payload.job_description,
        ip_address=client_ip,
    )
