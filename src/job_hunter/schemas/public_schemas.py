from datetime import datetime
from typing import Literal

from pydantic import BaseModel, Field

SystemStatus = Literal["operational", "degraded", "idle"]


class PipelineRunData(BaseModel):
    started_at: datetime | None = None
    finished_at: datetime | None = None
    duration_seconds: int | None = Field(default=None, ge=0)


class MetricsData(BaseModel):
    total_runs: int = Field(ge=0, default=0)
    total_fetched: int = Field(ge=0, default=0)
    total_deduped: int = Field(ge=0, default=0)
    total_prefiltered: int = Field(ge=0, default=0)
    total_ai_scored: int = Field(ge=0, default=0)
    total_notified: int = Field(ge=0, default=0)
    skipped_percent: int = Field(ge=0, le=100, default=0)
    total_estimated_tokens: int = Field(ge=0, default=0)


class PublicDataResponse(BaseModel):
    system_status: SystemStatus
    last_run: PipelineRunData | None = None
    metrics: MetricsData
