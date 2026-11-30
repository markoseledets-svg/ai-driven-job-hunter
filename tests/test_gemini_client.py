from collections.abc import Callable
from typing import Any, cast

import pytest
from google import genai
from google.genai import types
from google.genai.errors import APIError

from job_hunter.ai.gemini_client import GeminiScorer
from job_hunter.ai.schemas import BatchResponse, VacancyRatingOutput
from job_hunter.db.models import CalibrationExample, Vacancy
from tests.fakes import FakeGenaiClient, FakeGenaiResponse, FakeUsage


async def test_score_vacancies_returns_empty_without_client_or_vacancies(
    make_vacancy: Callable[..., Vacancy],
    make_calibration_example: Callable[..., CalibrationExample],
) -> None:
    calibrations = [make_calibration_example()]
    scorer_no_client = GeminiScorer(client=None, api_key=None)
    res1 = await scorer_no_client.score_vacancies([make_vacancy()], calibrations, "CV")
    assert res1.scored == []
    assert res1.total_tokens == 0
    assert res1.failed_ids == []

    fake_client = FakeGenaiClient(lambda call, contents: FakeGenaiResponse())
    scorer_empty = GeminiScorer(client=cast(genai.Client, fake_client), base_delay=0.0)
    res2 = await scorer_empty.score_vacancies([], calibrations, "CV")
    assert res2.scored == []
    assert fake_client.aio.models.calls == 0


async def test_score_vacancies_batches_maps_ids_enrichment_and_tokens(
    make_vacancy: Callable[..., Vacancy],
    make_calibration_example: Callable[..., CalibrationExample],
) -> None:
    v1 = make_vacancy(company="Unknown")
    v2 = make_vacancy(company="Unknown")
    v3 = make_vacancy(company="Unknown")

    def _handler(call: int, contents: str) -> FakeGenaiResponse:
        if call == 1:
            return FakeGenaiResponse(
                parsed=BatchResponse(
                    ratings=[
                        VacancyRatingOutput(
                            batch_index=1,
                            score=90,
                            summary="Great match.",
                            matched_skills=["Python"],
                            missing_skills=[],
                            detected_company="CloudCorp",
                            detected_location="Remote",
                        ),
                        VacancyRatingOutput(
                            batch_index=2,
                            score=60,
                            summary="Decent match.",
                            matched_skills=["SQL"],
                            missing_skills=["Docker"],
                        ),
                    ]
                ),
                usage_metadata=FakeUsage(total_token_count=120),
            )
        return FakeGenaiResponse(
            text=BatchResponse(
                ratings=[
                    VacancyRatingOutput(
                        batch_index=1,
                        score=40,
                        summary="Weak match.",
                    )
                ]
            ).model_dump_json(),
            usage_metadata=FakeUsage(total_token_count=80),
        )

    fake_client = FakeGenaiClient(_handler)
    scorer = GeminiScorer(
        client=cast(genai.Client, fake_client),
        batch_size=2,
        base_delay=0.0,
    )

    result = await scorer.score_vacancies([v1, v2, v3], [make_calibration_example()], "Python CV")

    assert fake_client.aio.models.calls == 2
    assert result.total_tokens == 200
    assert result.failed_ids == []
    assert [item.vacancy_id for item in result.scored] == [v1.id, v2.id, v3.id]
    assert result.scored[0].detected_company == "CloudCorp"
    assert result.scored[0].detected_location == "Remote"


async def test_score_vacancies_retries_on_retryable_api_error(
    make_vacancy: Callable[..., Vacancy],
    make_calibration_example: Callable[..., CalibrationExample],
) -> None:
    v1 = make_vacancy()

    def _handler(call: int, contents: str) -> FakeGenaiResponse:
        if call == 1:
            raise APIError(429, {"error": {"message": "Rate limit"}})
        return FakeGenaiResponse(
            parsed=BatchResponse(
                ratings=[VacancyRatingOutput(batch_index=1, score=82, summary="Good fit.")]
            ),
            usage_metadata=FakeUsage(total_token_count=50),
        )

    fake_client = FakeGenaiClient(_handler)
    scorer = GeminiScorer(
        client=cast(genai.Client, fake_client),
        max_retries=3,
        base_delay=0.0,
    )

    result = await scorer.score_vacancies([v1], [make_calibration_example()], "Python CV")

    assert fake_client.aio.models.calls == 2
    assert len(result.scored) == 1
    assert result.scored[0].vacancy_id == v1.id
    assert result.failed_ids == []
    assert result.total_tokens == 50


async def test_score_vacancies_does_not_retry_on_400_and_isolates_failed_batch(
    make_vacancy: Callable[..., Vacancy],
    make_calibration_example: Callable[..., CalibrationExample],
) -> None:
    v1, v2 = make_vacancy(), make_vacancy()

    def _handler(call: int, contents: str) -> FakeGenaiResponse:
        if call == 1:
            raise APIError(400, {"error": {"message": "Bad request"}})
        return FakeGenaiResponse(
            parsed=BatchResponse(
                ratings=[VacancyRatingOutput(batch_index=1, score=77, summary="Match.")]
            ),
            usage_metadata=FakeUsage(total_token_count=60),
        )

    fake_client = FakeGenaiClient(_handler)
    scorer = GeminiScorer(
        client=cast(genai.Client, fake_client),
        batch_size=1,
        max_retries=3,
        base_delay=0.0,
    )

    result = await scorer.score_vacancies([v1, v2], [make_calibration_example()], "Python CV")

    assert fake_client.aio.models.calls == 2
    assert result.failed_ids == [v1.id]
    assert [item.vacancy_id for item in result.scored] == [v2.id]
    assert result.total_tokens == 60


async def test_score_vacancies_tracks_missing_and_unknown_indices(
    make_vacancy: Callable[..., Vacancy],
    make_calibration_example: Callable[..., CalibrationExample],
) -> None:
    v1, v2 = make_vacancy(), make_vacancy()

    def _handler(call: int, contents: str) -> FakeGenaiResponse:
        return FakeGenaiResponse(
            parsed=BatchResponse(
                ratings=[
                    VacancyRatingOutput(batch_index=1, score=85, summary="Strong fit."),
                    VacancyRatingOutput(batch_index=99, score=50, summary="Hallucinated index."),
                ]
            ),
            usage_metadata=None,
        )

    fake_client = FakeGenaiClient(_handler)
    scorer = GeminiScorer(
        client=cast(genai.Client, fake_client),
        batch_size=5,
        base_delay=0.0,
    )

    result = await scorer.score_vacancies([v1, v2], [make_calibration_example()], "Python CV")

    assert [item.vacancy_id for item in result.scored] == [v1.id]
    assert result.failed_ids == [v2.id]
    assert result.total_tokens == 0


async def test_init_uses_vertexai_when_flag_enabled(monkeypatch: pytest.MonkeyPatch) -> None:
    calls: list[dict[str, Any]] = []
    fake_client = FakeGenaiClient(lambda call, contents: FakeGenaiResponse())

    def _fake_client_ctor(**kwargs: Any) -> FakeGenaiClient:
        calls.append(kwargs)
        return fake_client

    monkeypatch.setattr("job_hunter.ai.gemini_client.genai.Client", _fake_client_ctor)

    GeminiScorer(api_key="key", use_vertexai=True, gcp_project="proj")

    assert calls == [{"vertexai": True, "project": "proj", "location": "global"}]


async def test_init_disables_client_when_vertexai_enabled_without_project(
    monkeypatch: pytest.MonkeyPatch,
    make_vacancy: Callable[..., Vacancy],
    make_calibration_example: Callable[..., CalibrationExample],
) -> None:
    calls: list[dict[str, Any]] = []

    def _fake_client_ctor(**kwargs: Any) -> FakeGenaiClient:
        calls.append(kwargs)
        return FakeGenaiClient(lambda call, contents: FakeGenaiResponse())

    monkeypatch.setattr("job_hunter.ai.gemini_client.genai.Client", _fake_client_ctor)

    scorer = GeminiScorer(api_key="key", use_vertexai=True, gcp_project=None)
    result = await scorer.score_vacancies([make_vacancy()], [make_calibration_example()], "CV")

    assert calls == []
    assert result.scored == []
    assert result.total_tokens == 0
    assert result.failed_ids == []


async def test_init_uses_api_key_when_vertexai_disabled(monkeypatch: pytest.MonkeyPatch) -> None:
    calls: list[dict[str, Any]] = []
    fake_client = FakeGenaiClient(lambda call, contents: FakeGenaiResponse())

    def _fake_client_ctor(**kwargs: Any) -> FakeGenaiClient:
        calls.append(kwargs)
        return fake_client

    monkeypatch.setattr("job_hunter.ai.gemini_client.genai.Client", _fake_client_ctor)

    GeminiScorer(api_key="key", use_vertexai=False, gcp_project="proj")

    assert calls == [{"api_key": "key"}]


async def test_init_falls_back_to_vertexai_when_api_key_missing(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    calls: list[dict[str, Any]] = []
    fake_client = FakeGenaiClient(lambda call, contents: FakeGenaiResponse())

    def _fake_client_ctor(**kwargs: Any) -> FakeGenaiClient:
        calls.append(kwargs)
        return fake_client

    monkeypatch.setattr("job_hunter.ai.gemini_client.genai.Client", _fake_client_ctor)

    GeminiScorer(
        api_key=None,
        use_vertexai=False,
        gcp_project="proj",
        gcp_location="europe-west1",
    )

    assert calls == [{"vertexai": True, "project": "proj", "location": "europe-west1"}]


async def test_score_vacancies_passes_thinking_level_config(
    make_vacancy: Callable[..., Vacancy],
    make_calibration_example: Callable[..., CalibrationExample],
) -> None:
    def _handler(call: int, contents: str) -> FakeGenaiResponse:
        return FakeGenaiResponse(
            parsed=BatchResponse(
                ratings=[VacancyRatingOutput(batch_index=1, score=80, summary="Fit.")]
            ),
            usage_metadata=FakeUsage(total_token_count=40),
        )

    fake_low = FakeGenaiClient(_handler)
    scorer_low = GeminiScorer(client=cast(genai.Client, fake_low), base_delay=0.0)
    await scorer_low.score_vacancies([make_vacancy()], [make_calibration_example()], "CV")

    cfg_low = cast(types.GenerateContentConfig, fake_low.aio.models.recorded_configs[0])
    assert cfg_low.thinking_config is not None
    assert cfg_low.thinking_config.thinking_level == types.ThinkingLevel.LOW

    fake_none = FakeGenaiClient(_handler)
    scorer_none = GeminiScorer(
        client=cast(genai.Client, fake_none),
        base_delay=0.0,
        thinking_level=None,
    )
    await scorer_none.score_vacancies([make_vacancy()], [make_calibration_example()], "CV")

    cfg_none = cast(types.GenerateContentConfig, fake_none.aio.models.recorded_configs[0])
    assert cfg_none.thinking_config is None
