from datetime import UTC, datetime
from typing import Any

from uuid6 import uuid7

from job_hunter.db.enums import VacancyStatus
from job_hunter.db.models import CalibrationExample, CandidateProfile, PipelineRun, Vacancy


def build_vacancy(**overrides: Any) -> Vacancy:
    """Create an ORM Vacancy instance with isolated unique defaults for tests."""
    unique = uuid7()
    defaults: dict[str, Any] = {
        "id": unique,
        "source": "dou_rss",
        "canonical_url": f"https://jobs.dou.ua/vacancies/{unique}/",
        "dedup_hash": f"{unique.hex}{uuid7().hex}",
        "title": "Junior Python Backend Developer",
        "company": "Cobalt Labs",
        "location_or_remote": "Remote",
        "salary_raw": "$1500-2000",
        "description_raw": "Python FastAPI PostgreSQL",
        "partial_data": False,
        "status": VacancyStatus.NEW,
        "fetched_at": datetime.now(UTC),
    }
    defaults.update(overrides)
    return Vacancy(**defaults)


def build_calibration_example(**overrides: Any) -> CalibrationExample:
    """Create an ORM CalibrationExample instance with sensible defaults for tests."""
    defaults: dict[str, Any] = {
        "id": uuid7(),
        "title": "Junior Python Developer",
        "description_snippet": "FastAPI, PostgreSQL, Docker, 6+ months experience.",
        "expected_score": 90,
        "rationale": "Strong stack and level match.",
        "is_active": True,
    }
    defaults.update(overrides)
    return CalibrationExample(**defaults)


def build_candidate_profile(**overrides: Any) -> CandidateProfile:
    """Create an ORM CandidateProfile instance with sensible defaults for tests."""
    defaults: dict[str, Any] = {
        "id": uuid7(),
        "resume_text": "Junior Python Developer: FastAPI, PostgreSQL, Docker.",
        "prefilter_config": {
            "excluded_title_keywords": ["senior", "java"],
            "required_any_keywords": ["python", "fastapi"],
            "allowed_languages": ["en", "uk"],
        },
        "min_notify_score": 75,
    }
    defaults.update(overrides)
    return CandidateProfile(**defaults)


def build_pipeline_run(**overrides: Any) -> PipelineRun:
    """Create an ORM PipelineRun instance with sensible defaults for tests."""
    now = datetime.now(UTC)
    defaults: dict[str, Any] = {
        "id": uuid7(),
        "started_at": now,
        "finished_at": now,
        "fetched_count": 10,
        "deduped_count": 8,
        "prefiltered_count": 2,
        "ai_scored_count": 5,
        "notified_count": 1,
        "estimated_tokens": 1200,
        "status": "success",
        "error_log": None,
    }
    defaults.update(overrides)
    return PipelineRun(**defaults)
