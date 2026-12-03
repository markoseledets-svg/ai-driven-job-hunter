from datetime import datetime
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field, model_validator


class CalibrationCreate(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True)

    title: str = Field(min_length=3, max_length=200)
    description_snippet: str = Field(min_length=10, max_length=3000)
    expected_score: int = Field(ge=0, le=100)
    rationale: str = Field(min_length=10, max_length=2000)
    is_active: bool = True


class CalibrationUpdate(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True)

    title: str | None = Field(default=None, min_length=3, max_length=200)
    description_snippet: str | None = Field(default=None, min_length=10, max_length=3000)
    expected_score: int | None = Field(default=None, ge=0, le=100)
    rationale: str | None = Field(default=None, min_length=10, max_length=2000)
    is_active: bool | None = None

    @model_validator(mode="after")
    def _validate_non_empty_non_null_patch(self) -> "CalibrationUpdate":
        if not self.model_fields_set:
            raise ValueError("At least one field must be provided")
        for field_name in self.model_fields_set:
            if getattr(self, field_name) is None:
                raise ValueError(f"Field '{field_name}' cannot be null")
        return self


class CalibrationResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: UUID
    title: str
    description_snippet: str
    expected_score: int
    rationale: str
    is_active: bool
    created_at: datetime
