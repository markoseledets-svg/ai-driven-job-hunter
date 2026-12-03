from uuid import UUID

from job_hunter.core.exceptions import NotFoundError
from job_hunter.db.repo.pipeline_repo import PipelineRepository
from job_hunter.schemas.pipeline_run_schemas import (
    PipelineRunListQuery,
    PipelineRunListResponse,
    PipelineRunResponse,
)


class PipelineRunService:
    def __init__(self, pipeline_repo: PipelineRepository) -> None:
        self._pipeline_repo = pipeline_repo

    async def list_runs(self, query: PipelineRunListQuery) -> PipelineRunListResponse:
        total = await self._pipeline_repo.get_total_count(query=query)
        if total == 0:
            return PipelineRunListResponse(
                items=[], total=0, limit=query.limit, offset=query.offset
            )
        runs = await self._pipeline_repo.list_runs(query=query)
        return PipelineRunListResponse(
            items=[PipelineRunResponse.model_validate(run) for run in runs],
            total=total,
            limit=query.limit,
            offset=query.offset,
        )

    async def get_run_by_id(self, run_id: UUID) -> PipelineRunResponse:
        run = await self._pipeline_repo.get_by_id(run_id)
        if run is None:
            raise NotFoundError("Pipeline run not found")
        return PipelineRunResponse.model_validate(run)
