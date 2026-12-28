from dataclasses import dataclass, field

from pydantic import BaseModel, Field, field_validator
from uuid6 import UUID


def _normalize_skill_list(
    value: object,
    *,
    max_items: int,
    max_len: int = 48,
) -> object:
    if not isinstance(value, list):
        return value
    seen: set[str] = set()
    normalized: list[object] = []
    for item in value:
        if not isinstance(item, str):
            normalized.append(item)
            continue
        cleaned = item.strip()[:max_len].strip()
        if not cleaned:
            continue
        dedup_key = cleaned.casefold()
        if dedup_key in seen:
            continue
        seen.add(dedup_key)
        normalized.append(cleaned)
        if len(normalized) >= max_items:
            break
    return normalized


class VacancyRatingOutput(BaseModel):
    """Structured LLM output for a single vacancy inside a scoring batch."""

    batch_index: int = Field(
        ge=1,
        description="1-based index from the <vacancy index='...'> tag.",
    )
    score: int = Field(
        ge=0,
        le=100,
        description="Overall candidate fit score from 0 to 100.",
    )
    summary: str = Field(
        max_length=500,
        description=(
            "2-3 concise English sentences explaining key fit reasons, gaps, "
            "and explicitly noting 'Partial data' when partial_data='true'."
        ),
    )
    matched_skills: list[str] = Field(
        default_factory=list,
        description="Candidate skills from the resume that match this vacancy.",
    )
    missing_skills: list[str] = Field(
        default_factory=list,
        description="Important required skills missing from the candidate resume.",
    )
    detected_company: str | None = Field(
        default=None,
        description=(
            "Company name extracted from vacancy text ONLY if input Company is 'Unknown'; "
            "otherwise null."
        ),
    )
    detected_location: str | None = Field(
        default=None,
        description=(
            "Location or work mode extracted from text ONLY if input Location is "
            "'Unknown' or 'Not specified'; otherwise null."
        ),
    )


class BatchResponse(BaseModel):
    """Structured batch response returned by Gemini."""

    ratings: list[VacancyRatingOutput]


@dataclass(frozen=True)
class ScoredVacancy:
    """Internal domain DTO mapping a Gemini rating back to its database vacancy UUID."""

    vacancy_id: UUID
    score: int
    summary: str
    matched_skills: list[str]
    missing_skills: list[str]
    detected_company: str | None = None
    detected_location: str | None = None


@dataclass(frozen=True)
class ScoringResult:
    """Internal output after scoring."""

    scored: list[ScoredVacancy]
    total_tokens: int = 0
    failed_ids: list[UUID] = field(default_factory=list)


class DemoFitOutput(BaseModel):
    """Structured LLM output for a single public demo fit analysis."""

    score: int = Field(
        ge=0,
        le=100,
        description="Overall candidate fit score from 0 to 100.",
    )
    verdict: str = Field(
        min_length=1,
        max_length=350,
        description="1-2 concise English sentences summarizing fit and key gaps.",
    )
    matched_skills: list[str] = Field(
        default_factory=list,
        max_length=8,
        description="Up to 8 candidate skills matching this vacancy.",
    )
    gaps: list[str] = Field(
        default_factory=list,
        max_length=6,
        description="Up to 6 important requirements missing from the public profile.",
    )

    @field_validator("verdict", mode="before")
    @classmethod
    def _clean_verdict(cls, value: object) -> object:
        if isinstance(value, str):
            return value.strip()[:350].strip()
        return value

    @field_validator("matched_skills", mode="before")
    @classmethod
    def _clean_matched_skills(cls, value: object) -> object:
        return _normalize_skill_list(value, max_items=8)

    @field_validator("gaps", mode="before")
    @classmethod
    def _clean_gaps(cls, value: object) -> object:
        return _normalize_skill_list(value, max_items=6)


@dataclass(frozen=True)
class DemoFitResult:
    """Internal result DTO returned by GeminiScorer.score_demo_vacancy."""

    score: int
    verdict: str
    matched_skills: list[str]
    gaps: list[str]
    total_tokens: int = 0
