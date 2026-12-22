from datetime import UTC, datetime
from enum import StrEnum
from typing import Literal
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

from job_hunter.db.enums import VacancyStatus


class RawVacancy(BaseModel):
    source: str
    external_id: str | None = None
    canonical_url: str
    dedup_hash: str
    title: str
    company: str
    location_or_remote: str | None = None
    salary_raw: str | None = None
    description_raw: str
    partial_data: bool = False
    fetched_at: datetime = Field(default_factory=lambda: datetime.now(UTC))

    @field_validator(
        "source",
        "external_id",
        "canonical_url",
        "dedup_hash",
        "title",
        "company",
        "location_or_remote",
        "salary_raw",
        "description_raw",
        mode="before",
    )
    @classmethod
    def _strip_nul_bytes(cls, value: object) -> object:
        if isinstance(value, str):
            return value.replace("\x00", "")
        return value


class VacancySortBy(StrEnum):
    FETCHED_AT = "fetched_at"
    SCORED_AT = "scored_at"
    AI_SCORE = "ai_score"


class SortOrder(StrEnum):
    ASC = "asc"
    DESC = "desc"


class VacancyListQuery(BaseModel):
    status: list[VacancyStatus] | None = None
    source: str | None = Field(default=None, min_length=1, max_length=64)
    min_score: int | None = Field(default=None, ge=0, le=100)
    max_score: int | None = Field(default=None, ge=0, le=100)
    search: str | None = Field(default=None, max_length=200)
    sort_by: VacancySortBy = VacancySortBy.FETCHED_AT
    sort_order: SortOrder = SortOrder.DESC
    limit: int = Field(default=20, ge=1, le=100)
    offset: int = Field(default=0, ge=0)

    @field_validator("search", "source", mode="before")
    @classmethod
    def _normalize_optional_text(cls, value: object) -> object:
        if isinstance(value, str):
            stripped = value.strip()
            return stripped or None
        return value

    @model_validator(mode="after")
    def _validate_score_range(self) -> "VacancyListQuery":
        if (
            self.min_score is not None
            and self.max_score is not None
            and self.min_score > self.max_score
        ):
            raise ValueError("min_score must be less than or equal to max_score")
        return self


class VacancyStatusUpdate(BaseModel):
    status: Literal[VacancyStatus.APPLIED, VacancyStatus.SKIPPED, VacancyStatus.NEW]


class VacancyListItem(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: UUID
    pipeline_id: UUID | None
    source: str
    canonical_url: str
    title: str
    company: str
    location_or_remote: str | None
    salary_raw: str | None
    partial_data: bool
    status: VacancyStatus
    ai_score: int | None
    ai_summary: str | None
    matched_skills: list[str] | None
    missing_skills: list[str] | None
    ai_model_used: str | None
    fetched_at: datetime
    scored_at: datetime | None


class VacancyDetailResponse(VacancyListItem):
    external_id: str | None
    description_raw: str


class VacancyListResponse(BaseModel):
    items: list[VacancyListItem]
    total: int
    limit: int
    offset: int
