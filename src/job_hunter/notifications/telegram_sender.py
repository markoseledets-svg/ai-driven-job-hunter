import asyncio
import html
import logging
from collections.abc import Sequence
from dataclasses import dataclass, field
from typing import Any
from uuid import UUID

import httpx
from tenacity import RetryCallState, wait_exponential
from tenacity.wait import wait_base

from job_hunter.core.retry import (
    DEFAULT_RETRYABLE_STATUS_CODES,
    async_retry,
    is_retryable_http_error,
)
from job_hunter.db.enums import VacancyStatus
from job_hunter.db.models import Vacancy

logger = logging.getLogger(__name__)

_TELEGRAM_API_BASE_URL = "https://api.telegram.org"
_TELEGRAM_MAX_MESSAGE_LENGTH = 4096


@dataclass(slots=True)
class NotificationResult:
    sent_ids: list[UUID] = field(default_factory=list)
    failed_ids: list[UUID] = field(default_factory=list)


class _TelegramApiError(Exception):
    def __init__(
        self,
        status_code: int,
        description: str,
        retry_after: float | None = None,
    ) -> None:
        super().__init__(f"Telegram API error (status={status_code}): {description}")
        self.status_code = status_code
        self.description = description
        self.retry_after = retry_after


class _TelegramWait(wait_base):
    def __init__(self, base_delay: float, max_delay: float = 30.0) -> None:
        self._max_delay = max_delay
        self._fallback = wait_exponential(
            multiplier=base_delay,
            min=base_delay,
            max=max_delay,
        )

    def __call__(self, retry_state: RetryCallState) -> float:
        outcome = retry_state.outcome
        if outcome is not None and outcome.failed:
            exc = outcome.exception()
            if isinstance(exc, _TelegramApiError) and exc.retry_after is not None:
                return min(max(exc.retry_after, 0.0), self._max_delay)
        return float(self._fallback(retry_state))


def _is_retryable_telegram_error(exc: BaseException) -> bool:
    if isinstance(exc, _TelegramApiError):
        return exc.status_code in DEFAULT_RETRYABLE_STATUS_CODES
    return is_retryable_http_error(exc)


def _truncate_text(value: str, max_len: int) -> str:
    cleaned = " ".join(value.split())
    if max_len <= 0:
        return ""
    if len(cleaned) <= max_len:
        return cleaned
    if max_len <= 3:
        return cleaned[:max_len]
    return f"{cleaned[: max_len - 3].rstrip()}..."


def _score_badge(score: int | None) -> str:
    if score is None:
        return "📌"
    if score >= 85:
        return "🔥"
    if score >= 75:
        return "⭐"
    return "📌"


def _render_vacancy_message(
    vacancy: Vacancy,
    *,
    summary_limit: int,
    title_limit: int,
    meta_limit: int,
    skills_limit: int,
) -> str:
    score_text = f"{vacancy.ai_score}/100" if vacancy.ai_score is not None else "N/A"
    badge = _score_badge(vacancy.ai_score)
    safe_title = html.escape(_truncate_text(vacancy.title, title_limit))

    lines: list[str] = [f"{badge} <b>{score_text} — {safe_title}</b>"]

    meta_parts: list[str] = []
    if vacancy.company:
        meta_parts.append(html.escape(_truncate_text(vacancy.company, meta_limit)))
    if vacancy.location_or_remote:
        meta_parts.append(html.escape(_truncate_text(vacancy.location_or_remote, meta_limit)))
    if vacancy.salary_raw:
        meta_parts.append(html.escape(_truncate_text(vacancy.salary_raw, meta_limit)))
    if meta_parts:
        lines.append("🏢 " + " · ".join(meta_parts))

    lines.append(f"📌 Source: <code>{html.escape(vacancy.source)}</code>")

    if vacancy.ai_summary and summary_limit > 0:
        safe_summary = html.escape(_truncate_text(vacancy.ai_summary, summary_limit))
        if safe_summary:
            lines.append("")
            lines.append(f"📝 {safe_summary}")

    if skills_limit > 0:
        matched = [
            html.escape(_truncate_text(s, 40)) for s in (vacancy.matched_skills or []) if s.strip()
        ][:skills_limit]
        missing = [
            html.escape(_truncate_text(s, 40)) for s in (vacancy.missing_skills or []) if s.strip()
        ][:skills_limit]
        if matched or missing:
            lines.append("")
        if matched:
            lines.append(f"✅ <b>Matched:</b> {', '.join(matched)}")
        if missing:
            lines.append(f"⚠️ <b>Missing:</b> {', '.join(missing)}")

    return "\n".join(lines)


def format_vacancy_message(vacancy: Vacancy) -> str:
    attempts = (
        (1200, 240, 120, 12),
        (600, 180, 90, 6),
        (250, 140, 70, 4),
        (0, 100, 50, 0),
    )
    for summary_limit, title_limit, meta_limit, skills_limit in attempts:
        rendered = _render_vacancy_message(
            vacancy,
            summary_limit=summary_limit,
            title_limit=title_limit,
            meta_limit=meta_limit,
            skills_limit=skills_limit,
        )
        if len(rendered) <= _TELEGRAM_MAX_MESSAGE_LENGTH:
            return rendered

    return _render_vacancy_message(
        vacancy,
        summary_limit=0,
        title_limit=80,
        meta_limit=40,
        skills_limit=0,
    )[:_TELEGRAM_MAX_MESSAGE_LENGTH]


def build_status_reply_markup(
    canonical_url: str,
    vacancy_id: UUID,
    status: VacancyStatus,
) -> dict[str, Any]:
    rows: list[list[dict[str, str]]] = []
    if canonical_url.startswith(("http://", "https://")):
        rows.append([{"text": "🔗 Open Vacancy", "url": canonical_url}])

    if status == VacancyStatus.APPLIED:
        action_row = [
            {"text": "✅ Applied · Switch to Skip", "callback_data": f"skip:{vacancy_id}"}
        ]
    elif status == VacancyStatus.SKIPPED:
        action_row = [
            {"text": "⏭ Skipped · Switch to Applied", "callback_data": f"apply:{vacancy_id}"}
        ]
    else:
        action_row = [
            {"text": "✅ Applied", "callback_data": f"apply:{vacancy_id}"},
            {"text": "⏭ Skip", "callback_data": f"skip:{vacancy_id}"},
        ]

    rows.append(action_row)
    return {"inline_keyboard": rows}


def build_reply_markup(vacancy: Vacancy) -> dict[str, Any]:
    return build_status_reply_markup(
        canonical_url=vacancy.canonical_url,
        vacancy_id=vacancy.id,
        status=vacancy.status,
    )


def _extract_error_details(response: httpx.Response) -> tuple[str, float | None]:
    description = f"HTTP {response.status_code}"
    retry_after: float | None = None
    try:
        data = response.json()
    except ValueError:
        return description, None

    if not isinstance(data, dict):
        return description, None

    raw_desc = data.get("description")
    if isinstance(raw_desc, str) and raw_desc.strip():
        description = raw_desc.strip()

    params = data.get("parameters")
    if isinstance(params, dict):
        raw_retry = params.get("retry_after")
        if isinstance(raw_retry, (int, float)) and not isinstance(raw_retry, bool):
            retry_after = float(raw_retry)

    return description, retry_after


class TelegramAlertSender:
    def __init__(
        self,
        client: httpx.AsyncClient,
        webhook_secret: str | None = None,
        bot_token: str | None = None,
        chat_id: str | None = None,
        max_retries: int = 3,
        base_delay: float = 1.0,
        send_delay: float = 0.1,
        timeout: float = 10.0,
    ) -> None:
        self._client = client
        self._webhook_secret = webhook_secret
        self._bot_token = bot_token
        self._chat_id = chat_id
        self._max_retries = max_retries
        self._base_delay = base_delay
        self._send_delay = send_delay
        self._timeout = timeout
        self._base_url = (
            f"{_TELEGRAM_API_BASE_URL}/bot{self._bot_token}" if self._bot_token else None
        )

    @property
    def is_configured(self) -> bool:
        return bool(self._bot_token and self._chat_id)

    async def _call_api(self, method: str, payload: dict[str, Any]) -> None:
        if not self._base_url:
            raise RuntimeError("Telegram bot is not configured")

        url = f"{self._base_url}/{method}"

        async def _request() -> None:
            response = await self._client.post(
                url,
                json=payload,
                timeout=self._timeout,
            )
            if response.is_error:
                description, retry_after = _extract_error_details(response)
                raise _TelegramApiError(response.status_code, description, retry_after)

            try:
                data = response.json()
            except ValueError:
                return
            if isinstance(data, dict) and data.get("ok") is False:
                description, retry_after = _extract_error_details(response)
                raise _TelegramApiError(response.status_code, description, retry_after)

        await async_retry(
            _request,
            is_retryable=_is_retryable_telegram_error,
            max_retries=self._max_retries,
            base_delay=self._base_delay,
            wait_strategy=_TelegramWait(base_delay=self._base_delay),
        )

    async def send_alert(self, vacancy: Vacancy) -> None:
        if not self.is_configured:
            raise RuntimeError("Telegram alert sender is not configured")

        payload: dict[str, Any] = {
            "chat_id": self._chat_id,
            "text": format_vacancy_message(vacancy),
            "parse_mode": "HTML",
            "disable_web_page_preview": True,
            "reply_markup": build_reply_markup(vacancy),
        }
        await self._call_api("sendMessage", payload)

    async def answer_callback_query(
        self,
        callback_query_id: str,
        text: str,
        *,
        show_alert: bool = False,
    ) -> None:
        await self._call_api(
            "answerCallbackQuery",
            {
                "callback_query_id": callback_query_id,
                "text": text[:200],
                "show_alert": show_alert,
            },
        )

    async def edit_message_reply_markup(
        self,
        chat_id: int | str,
        message_id: int,
        reply_markup: dict[str, Any],
    ) -> None:
        await self._call_api(
            "editMessageReplyMarkup",
            {
                "chat_id": chat_id,
                "message_id": message_id,
                "reply_markup": reply_markup,
            },
        )

    async def set_webhook(self, url: str, *, drop_pending_updates: bool = False) -> None:
        cleaned_url = url.strip()
        if not cleaned_url.startswith("https://"):
            raise ValueError("Webhook URL must use HTTPS")
        if not self._webhook_secret:
            raise ValueError("Telegram webhook configuration is incomplete")
        await self._call_api(
            "setWebhook",
            {
                "url": cleaned_url,
                "secret_token": self._webhook_secret,
                "allowed_updates": ["callback_query"],
                "drop_pending_updates": drop_pending_updates,
            },
        )

    async def delete_webhook(self, *, drop_pending_updates: bool = False) -> None:
        await self._call_api(
            "deleteWebhook",
            {"drop_pending_updates": drop_pending_updates},
        )

    async def send_vacancies(self, vacancies: Sequence[Vacancy]) -> NotificationResult:
        if not self.is_configured:
            logger.warning("Telegram delivery is not configured; skipping alerts")
            return NotificationResult()
        if not vacancies:
            return NotificationResult()

        sent_ids: list[UUID] = []
        failed_ids: list[UUID] = []

        for idx, vacancy in enumerate(vacancies):
            try:
                await self.send_alert(vacancy)
                sent_ids.append(vacancy.id)
            except _TelegramApiError as exc:
                logger.warning(
                    "Telegram delivery failed for vacancy=%s (status=%d, reason=%s)",
                    vacancy.id,
                    exc.status_code,
                    exc.description,
                )
                failed_ids.append(vacancy.id)
            except Exception as exc:
                logger.warning(
                    "Telegram delivery failed for vacancy=%s (%s)",
                    vacancy.id,
                    type(exc).__name__,
                )
                failed_ids.append(vacancy.id)

            if idx < len(vacancies) - 1 and self._send_delay > 0:
                await asyncio.sleep(self._send_delay)

        logger.info(
            "Telegram delivery complete (sent=%d, failed=%d)",
            len(sent_ids),
            len(failed_ids),
        )
        return NotificationResult(sent_ids=sent_ids, failed_ids=failed_ids)
