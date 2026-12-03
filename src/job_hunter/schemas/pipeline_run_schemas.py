from datetime import datetime
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field, field_validator


class PipelineRunListQuery(BaseModel):
    status: str | None = Field(default=None, min_length=1, max_length=32)
    limit: int = Field(default=20, ge=1, le=100)
    offset: int = Field(default=0, ge=0)

    @field_validator("status", mode="before")
    @classmethod
    def _normalize_status(cls, value: object) -> object:
        if isinstance(value, str):
            stripped = value.strip()
            return stripped or None
        return value


class PipelineRunResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: UUID
    started_at: datetime
    finished_at: datetime | None
    created_at: datetime
    fetched_count: int
    deduped_count: int
    prefiltered_count: int
    ai_scored_count: int
    notified_count: int
    estimated_tokens: int
    status: str
    error_log: str | None


class PipelineRunListResponse(BaseModel):
    items: list[PipelineRunResponse]
    total: int
    limit: int
    offset: int
