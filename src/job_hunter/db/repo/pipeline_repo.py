from datetime import UTC, datetime

from sqlalchemy import ColumnElement, func, select
from sqlalchemy.ext.asyncio import AsyncSession

from job_hunter.db.models import PipelineRun
from job_hunter.db.repo.base_repo import BaseRepository
from job_hunter.schemas.pipeline_run_schemas import PipelineRunListQuery


class PipelineRepository(BaseRepository[PipelineRun]):
    def __init__(self, session: AsyncSession) -> None:
        super().__init__(PipelineRun, session)

    async def start_run(self) -> PipelineRun:
        run = self.add(status="running", started_at=datetime.now(UTC))
        await self._session.flush()
        return run

    async def finish_run(
        self,
        run: PipelineRun,
        *,
        status: str,
        fetched_count: int = 0,
        deduped_count: int = 0,
        prefiltered_count: int = 0,
        ai_scored_count: int = 0,
        notified_count: int = 0,
        estimated_tokens: int = 0,
        error_log: str | None = None,
    ) -> PipelineRun:
        run.status = status
        run.finished_at = datetime.now(UTC)
        run.fetched_count = fetched_count
        run.deduped_count = deduped_count
        run.prefiltered_count = prefiltered_count
        run.ai_scored_count = ai_scored_count
        run.notified_count = notified_count
        run.estimated_tokens = estimated_tokens
        run.error_log = error_log
        await self._session.flush()
        return run

    def _build_predicates(self, query: PipelineRunListQuery) -> list[ColumnElement[bool]]:
        predicates: list[ColumnElement[bool]] = []
        if query.status:
            predicates.append(PipelineRun.status == query.status)
        return predicates

    async def get_total_count(self, query: PipelineRunListQuery) -> int:
        stmt = select(func.count(PipelineRun.id)).where(*self._build_predicates(query))
        return (await self._session.scalar(stmt)) or 0

    async def list_runs(self, query: PipelineRunListQuery) -> list[PipelineRun]:
        stmt = (
            select(PipelineRun)
            .where(*self._build_predicates(query))
            .order_by(PipelineRun.started_at.desc(), PipelineRun.id.desc())
            .limit(query.limit)
            .offset(query.offset)
        )
        result = await self._session.execute(stmt)
        return list(result.scalars().all())
