from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Query

from job_hunter.schemas.pipeline_run_schemas import (
    PipelineRunListQuery,
    PipelineRunListResponse,
    PipelineRunResponse,
)
from job_hunter.web.dependencies import PipelineRunServiceDep, RequireAdminDep

router = APIRouter(prefix="/runs", tags=["Pipeline Runs"])


@router.get("", response_model=PipelineRunListResponse, status_code=200)
async def list_runs(
    query: Annotated[PipelineRunListQuery, Query()],
    service: PipelineRunServiceDep,
    _: RequireAdminDep,
) -> PipelineRunListResponse:
    return await service.list_runs(query=query)


@router.get("/{run_id}", response_model=PipelineRunResponse, status_code=200)
async def get_run(
    run_id: UUID,
    service: PipelineRunServiceDep,
    _: RequireAdminDep,
) -> PipelineRunResponse:
    return await service.get_run_by_id(run_id=run_id)
