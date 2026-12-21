from dataclasses import asdict
from datetime import UTC, datetime, timedelta

from job_hunter.core.store import TTLStore
from job_hunter.db.models import PipelineRun
from job_hunter.db.repo.pipeline_repo import PipelineRepository
from job_hunter.schemas.public_schemas import (
    MetricsData,
    PipelineRunData,
    PublicDataResponse,
    SystemStatus,
)

RUNNING_TIMEOUT = timedelta(minutes=30)
STALE_RUN_THRESHOLD = timedelta(hours=24)
PUBLIC_METRICS_CACHE_KEY = "public:metrics"
DEFAULT_CACHE_TTL_SECONDS = 120.0


def _resolve_system_status(last_run: PipelineRun, now: datetime) -> SystemStatus:
    if last_run.status == "success":
        reference_time = last_run.finished_at or last_run.started_at
        if now - reference_time > STALE_RUN_THRESHOLD:
            return "degraded"
        return "operational"

    if last_run.status == "running":
        if now - last_run.started_at > RUNNING_TIMEOUT:
            return "degraded"
        return "operational"

    return "degraded"


def _compute_duration_seconds(last_run: PipelineRun) -> int | None:
    if last_run.finished_at is None:
        return None
    return max(0, int((last_run.finished_at - last_run.started_at).total_seconds()))


def _compute_skipped_percent(total_fetched: int, total_deduped: int, total_prefiltered: int) -> int:
    if total_fetched <= 0:
        return 0
    percent = round(((total_deduped + total_prefiltered) / total_fetched) * 100)
    return min(100, max(0, percent))


class PublicService:
    def __init__(
        self,
        pipeline_repo: PipelineRepository,
        store: TTLStore | None = None,
        cache_ttl_seconds: float = DEFAULT_CACHE_TTL_SECONDS,
    ) -> None:
        self._pipeline_repo = pipeline_repo
        self._store = store
        self._cache_ttl_seconds = cache_ttl_seconds

    async def get_public_metrics(self) -> PublicDataResponse:
        if self._store is not None:
            cached = self._store.get(PUBLIC_METRICS_CACHE_KEY)
            if isinstance(cached, PublicDataResponse):
                return cached

        response = await self._build_public_metrics()
        if self._store is not None:
            self._store.set(PUBLIC_METRICS_CACHE_KEY, response, ttl_seconds=self._cache_ttl_seconds)
        return response

    async def _build_public_metrics(self) -> PublicDataResponse:
        last_pipeline = await self._pipeline_repo.get_last_run()
        if last_pipeline is None:
            return PublicDataResponse(
                system_status="idle",
                last_run=None,
                metrics=MetricsData(),
            )

        raw_metrics = await self._pipeline_repo.get_run_metrics()
        skipped_percent = _compute_skipped_percent(
            total_fetched=raw_metrics.total_fetched,
            total_deduped=raw_metrics.total_deduped,
            total_prefiltered=raw_metrics.total_prefiltered,
        )

        metrics_data = MetricsData(**asdict(raw_metrics), skipped_percent=skipped_percent)
        last_run_data = PipelineRunData(
            started_at=last_pipeline.started_at,
            finished_at=last_pipeline.finished_at,
            duration_seconds=_compute_duration_seconds(last_pipeline),
        )
        system_status = _resolve_system_status(last_pipeline, now=datetime.now(UTC))

        return PublicDataResponse(
            system_status=system_status,
            last_run=last_run_data,
            metrics=metrics_data,
        )
