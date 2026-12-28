import asyncio
import logging
from collections.abc import Sequence
from itertools import batched

import httpx
from google import genai
from google.genai import types
from google.genai.errors import APIError
from pydantic import BaseModel
from uuid6 import UUID

from job_hunter.ai.prompts import (
    build_batch_user_prompt,
    build_demo_system_prompt,
    build_demo_user_prompt,
    build_system_prompt,
)
from job_hunter.ai.schemas import (
    BatchResponse,
    DemoFitOutput,
    DemoFitResult,
    ScoredVacancy,
    ScoringResult,
)
from job_hunter.core.retry import DEFAULT_RETRYABLE_STATUS_CODES, async_retry
from job_hunter.db.models import CalibrationExample, Vacancy

logger = logging.getLogger(__name__)


def _is_retryable_error(exc: BaseException) -> bool:
    if isinstance(exc, APIError):
        return exc.code in DEFAULT_RETRYABLE_STATUS_CODES
    return isinstance(exc, (TimeoutError, ConnectionError, httpx.TransportError))


class GeminiScorer:
    def __init__(
        self,
        client: genai.Client | None = None,
        api_key: str | None = None,
        use_vertexai: bool = False,
        gcp_project: str | None = None,
        gcp_location: str = "global",
        model: str = "gemini-4-hydrogen",
        batch_size: int = 8,
        max_retries: int = 3,
        base_delay: float = 1.0,
        thinking_level: str | None = "LOW",
    ) -> None:
        if client is not None:
            self._client: genai.Client | None = client
        elif use_vertexai:
            if gcp_project:
                self._client = genai.Client(
                    vertexai=True,
                    project=gcp_project,
                    location=gcp_location,
                )
                logger.info(
                    "Initialized Gemini client using Vertex AI (project=%s, location=%s, model=%s)",
                    gcp_project,
                    gcp_location,
                    model,
                )
            else:
                logger.warning(
                    "use_vertexai is enabled but gcp_project is not set; disabling Gemini client"
                )
                self._client = None
        elif api_key:
            self._client = genai.Client(api_key=api_key)
            logger.info("Initialized Gemini Developer client (model=%s)", model)
        elif gcp_project:
            self._client = genai.Client(
                vertexai=True,
                project=gcp_project,
                location=gcp_location,
            )
            logger.info(
                "Initialized Gemini client using Vertex AI fallback "
                "(project=%s, location=%s, model=%s)",
                gcp_project,
                gcp_location,
                model,
            )
        else:
            self._client = None

        self._model = model
        self._batch_size = batch_size
        self._max_retries = max_retries
        self._base_delay = base_delay
        self._thinking_level = thinking_level.upper() if thinking_level else None

    @property
    def model_name(self) -> str:
        return self._model

    @property
    def is_configured(self) -> bool:
        return self._client is not None

    async def _generate_structured[T: BaseModel](
        self,
        client: genai.Client,
        *,
        sys_prompt: str,
        content: str,
        response_schema: type[T],
        max_retries: int,
        max_output_tokens: int | None = None,
        timeout_seconds: float | None = None,
    ) -> tuple[T, int]:
        thinking_config = (
            types.ThinkingConfig(thinking_level=types.ThinkingLevel(self._thinking_level))
            if self._thinking_level
            else None
        )
        config = types.GenerateContentConfig(
            system_instruction=sys_prompt,
            response_mime_type="application/json",
            response_schema=response_schema,
            temperature=0.1,
            max_output_tokens=max_output_tokens,
            thinking_config=thinking_config,
        )

        async def _call() -> tuple[T, int]:
            if timeout_seconds is not None:
                async with asyncio.timeout(timeout_seconds):
                    response = await client.aio.models.generate_content(
                        model=self._model,
                        contents=content,
                        config=config,
                    )
            else:
                response = await client.aio.models.generate_content(
                    model=self._model,
                    contents=content,
                    config=config,
                )

            if isinstance(response.parsed, response_schema):
                result = response.parsed
            elif response.text:
                result = response_schema.model_validate_json(response.text)
            else:
                raise ValueError("Gemini returned an empty response")

            usage = response.usage_metadata
            tokens_spent = (usage.total_token_count or 0) if usage is not None else 0
            return result, tokens_spent

        return await async_retry(
            _call,
            is_retryable=_is_retryable_error,
            max_retries=max_retries,
            base_delay=self._base_delay,
        )

    async def score_demo_vacancy(
        self,
        *,
        job_description: str,
        public_resume_text: str,
        timeout_seconds: float = 15.0,
        max_output_tokens: int = 1024,
    ) -> DemoFitResult:
        if self._client is None:
            raise RuntimeError("Gemini client is not configured")

        system_prompt = build_demo_system_prompt(public_resume_text)
        user_prompt = build_demo_user_prompt(job_description)
        output, tokens_spent = await self._generate_structured(
            self._client,
            sys_prompt=system_prompt,
            content=user_prompt,
            response_schema=DemoFitOutput,
            max_retries=2,
            max_output_tokens=max_output_tokens,
            timeout_seconds=timeout_seconds,
        )
        return DemoFitResult(
            score=output.score,
            verdict=output.verdict,
            matched_skills=output.matched_skills,
            gaps=output.gaps,
            total_tokens=tokens_spent,
        )

    async def score_vacancies(
        self,
        vacancies: Sequence[Vacancy],
        calibration_examples: Sequence[CalibrationExample],
        resume_text: str,
    ) -> ScoringResult:
        if self._client is None:
            logger.warning("Gemini client is not configured; skipping AI scoring")
            return ScoringResult(scored=[])
        if not vacancies:
            return ScoringResult(scored=[])

        system_prompt = build_system_prompt(resume_text, calibration_examples)
        rates: list[ScoredVacancy] = []
        failed_ids: list[UUID] = []
        total_tokens = 0

        for batch in batched(vacancies, self._batch_size):
            id_mapping: dict[int, UUID] = {idx: v.id for idx, v in enumerate(batch, start=1)}
            batch_prompt = build_batch_user_prompt(batch)

            try:
                batch_response, token_spent = await self._generate_structured(
                    self._client,
                    sys_prompt=system_prompt,
                    content=batch_prompt,
                    response_schema=BatchResponse,
                    max_retries=self._max_retries,
                )
            except Exception:
                logger.exception(
                    "Failed to score batch of %d vacancies with model=%s",
                    len(batch),
                    self._model,
                )
                failed_ids.extend(v.id for v in batch)
                continue

            total_tokens += token_spent
            scored_in_batch: set[UUID] = set()

            for rating in batch_response.ratings:
                v_id = id_mapping.get(rating.batch_index)
                if v_id is None:
                    logger.warning(
                        "Gemini returned unknown batch_index=%s (expected 1..%d)",
                        rating.batch_index,
                        len(batch),
                    )
                    continue
                if v_id in scored_in_batch:
                    logger.warning(
                        "Gemini returned duplicate rating for batch_index=%s",
                        rating.batch_index,
                    )
                    continue

                scored_in_batch.add(v_id)
                rates.append(
                    ScoredVacancy(
                        vacancy_id=v_id,
                        score=rating.score,
                        summary=rating.summary,
                        matched_skills=rating.matched_skills,
                        missing_skills=rating.missing_skills,
                        detected_company=rating.detected_company,
                        detected_location=rating.detected_location,
                    )
                )

            missing_in_batch = [v.id for v in batch if v.id not in scored_in_batch]
            if missing_in_batch:
                logger.warning(
                    "Gemini omitted %d vacancies from batch response",
                    len(missing_in_batch),
                )
                failed_ids.extend(missing_in_batch)

        logger.info(
            "AI scoring complete (scored=%d, failed=%d, total_tokens=%d)",
            len(rates),
            len(failed_ids),
            total_tokens,
        )
        return ScoringResult(
            scored=rates,
            total_tokens=total_tokens,
            failed_ids=failed_ids,
        )
