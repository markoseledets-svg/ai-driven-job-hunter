from datetime import datetime
from typing import Annotated, Literal
from uuid import UUID

from pydantic import (
    BaseModel,
    ConfigDict,
    Field,
    StringConstraints,
    field_validator,
    model_validator,
)

AllowedLanguage = Literal["en", "uk", "ru"]
PrefilterKeyword = Annotated[str, StringConstraints(min_length=1, max_length=100)]

_KEYWORD_FIELDS = (
    "excluded_title_keywords",
    "excluded_description_keywords",
    "excluded_companies",
    "required_any_keywords",
)


def _default_allowed_languages() -> list[AllowedLanguage]:
    return ["en", "uk"]


def _normalize_str_list(value: object, *, lowercase: bool = False) -> object:
    if not isinstance(value, list):
        return value
    seen: set[str] = set()
    normalized: list[object] = []
    for item in value:
        if not isinstance(item, str):
            normalized.append(item)
            continue
        cleaned = item.strip().lower() if lowercase else item.strip()
        if not cleaned:
            continue
        dedup_key = cleaned.casefold()
        if dedup_key in seen:
            continue
        seen.add(dedup_key)
        normalized.append(cleaned)
    return normalized


def _normalize_optional_text(value: object) -> object:
    if isinstance(value, str):
        stripped = value.strip()
        return stripped or None
    return value


def _validate_patch_fields(
    model: BaseModel,
    empty_message: str,
    *,
    nullable_fields: frozenset[str] = frozenset(),
) -> None:
    if not model.model_fields_set:
        raise ValueError(empty_message)
    for field_name in model.model_fields_set:
        if field_name in nullable_fields:
            continue
        if getattr(model, field_name) is None:
            raise ValueError(f"Field '{field_name}' cannot be null")


class PrefilterConfig(BaseModel):
    excluded_title_keywords: list[PrefilterKeyword] = Field(
        default_factory=list,
        max_length=100,
        description="Case-insensitive whole-word keywords in job title that reject the vacancy.",
    )
    excluded_description_keywords: list[PrefilterKeyword] = Field(
        default_factory=list,
        max_length=100,
        description="Case-insensitive whole-word keywords in description that reject the vacancy.",
    )
    excluded_companies: list[PrefilterKeyword] = Field(
        default_factory=list,
        max_length=100,
        description="Exact company names (case-insensitive) to exclude from scoring.",
    )
    required_any_keywords: list[PrefilterKeyword] = Field(
        default_factory=list,
        max_length=100,
        description=(
            "Vacancy must match at least one keyword in title or description (if non-empty)."
        ),
    )
    allowed_languages: list[AllowedLanguage] = Field(
        default_factory=_default_allowed_languages,
        max_length=3,
        description=(
            "Allowed vacancy languages ('en', 'uk', 'ru'). Empty list disables language filtering."
        ),
    )

    @field_validator(*_KEYWORD_FIELDS, mode="before")
    @classmethod
    def _clean_keywords(cls, value: object) -> object:
        return _normalize_str_list(value, lowercase=False)

    @field_validator("allowed_languages", mode="before")
    @classmethod
    def _clean_languages(cls, value: object) -> object:
        return _normalize_str_list(value, lowercase=True)


class PrefilterConfigUpdate(BaseModel):
    excluded_title_keywords: list[PrefilterKeyword] | None = Field(default=None, max_length=100)
    excluded_description_keywords: list[PrefilterKeyword] | None = Field(
        default=None, max_length=100
    )
    excluded_companies: list[PrefilterKeyword] | None = Field(default=None, max_length=100)
    required_any_keywords: list[PrefilterKeyword] | None = Field(default=None, max_length=100)
    allowed_languages: list[AllowedLanguage] | None = Field(default=None, max_length=3)

    @field_validator(*_KEYWORD_FIELDS, mode="before")
    @classmethod
    def _clean_keywords(cls, value: object) -> object:
        return _normalize_str_list(value, lowercase=False)

    @field_validator("allowed_languages", mode="before")
    @classmethod
    def _clean_languages(cls, value: object) -> object:
        return _normalize_str_list(value, lowercase=True)

    @model_validator(mode="after")
    def _validate_non_empty_non_null_patch(self) -> "PrefilterConfigUpdate":
        _validate_patch_fields(self, "At least one prefilter field must be provided")
        return self


class ProfileUpsert(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True)

    resume_text: str = Field(min_length=20, max_length=20_000)
    public_resume_text: str | None = Field(default=None, min_length=20, max_length=10_000)
    min_notify_score: int = Field(default=75, ge=0, le=100)
    prefilter_config: PrefilterConfig | None = None

    @field_validator("public_resume_text", mode="before")
    @classmethod
    def _clean_public_resume_text(cls, value: object) -> object:
        return _normalize_optional_text(value)


class ProfileUpdate(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True)

    resume_text: str | None = Field(default=None, min_length=20, max_length=20_000)
    public_resume_text: str | None = Field(default=None, min_length=20, max_length=10_000)
    min_notify_score: int | None = Field(default=None, ge=0, le=100)
    prefilter_config: PrefilterConfigUpdate | None = None

    @field_validator("public_resume_text", mode="before")
    @classmethod
    def _clean_public_resume_text(cls, value: object) -> object:
        return _normalize_optional_text(value)

    @model_validator(mode="after")
    def _validate_non_empty_non_null_patch(self) -> "ProfileUpdate":
        _validate_patch_fields(
            self,
            "At least one field must be provided",
            nullable_fields=frozenset({"public_resume_text"}),
        )
        return self


class ProfileResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: UUID
    resume_text: str
    public_resume_text: str | None = None
    min_notify_score: int
    prefilter_config: PrefilterConfig
    updated_at: datetime
