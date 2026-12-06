import logging
from typing import Any
from uuid import UUID

from job_hunter.core.exceptions import ConflictError, NotFoundError
from job_hunter.db.enums import VacancyStatus
from job_hunter.notifications.telegram_sender import (
    TelegramAlertSender,
    build_status_reply_markup,
)
from job_hunter.schemas.telegram_schemas import (
    TelegramCallbackAction,
    TelegramCallbackQuery,
    TelegramUpdate,
)
from job_hunter.services.vacancy_service import VacancyService

logger = logging.getLogger(__name__)

_ACTION_TO_STATUS: dict[TelegramCallbackAction, VacancyStatus] = {
    TelegramCallbackAction.APPLY: VacancyStatus.APPLIED,
    TelegramCallbackAction.SKIP: VacancyStatus.SKIPPED,
}

_ELIGIBLE_SOURCE_STATUSES = frozenset(
    {
        VacancyStatus.SCORED,
        VacancyStatus.NOTIFIED,
        VacancyStatus.APPLIED,
        VacancyStatus.SKIPPED,
    }
)

_ACTION_TOASTS: dict[VacancyStatus, tuple[str, str]] = {
    VacancyStatus.APPLIED: ("✅ Marked as Applied", "Already marked as Applied"),
    VacancyStatus.SKIPPED: ("⏭ Marked as Skipped", "Already skipped"),
}


def _extract_chat_id(callback_query: TelegramCallbackQuery) -> int | None:
    if callback_query.message is not None:
        return callback_query.message.chat.id
    if callback_query.from_user is not None:
        return callback_query.from_user.id
    return None


def _parse_callback_data(raw_data: str | None) -> tuple[TelegramCallbackAction, UUID] | None:
    if not raw_data:
        return None
    action_raw, separator, id_raw = raw_data.strip().partition(":")
    if not separator or not id_raw:
        return None
    try:
        action = TelegramCallbackAction(action_raw)
        vacancy_id = UUID(id_raw)
    except ValueError:
        return None
    return action, vacancy_id


class TelegramWebhookService:
    def __init__(
        self,
        vacancy_service: VacancyService,
        telegram_sender: TelegramAlertSender,
        allowed_chat_id: str | None,
    ) -> None:
        self._vacancy_service = vacancy_service
        self._telegram_sender = telegram_sender
        self._allowed_chat_id = allowed_chat_id.strip() if allowed_chat_id else None

    async def handle_update(self, update: TelegramUpdate) -> None:
        callback_query = update.callback_query
        if callback_query is None:
            return

        chat_id = _extract_chat_id(callback_query)
        if not self._allowed_chat_id or chat_id is None or str(chat_id) != self._allowed_chat_id:
            logger.warning(
                "Ignoring Telegram webhook update=%s from unauthorized chat=%s",
                update.update_id,
                chat_id,
            )
            return

        parsed = _parse_callback_data(callback_query.data)
        if parsed is None:
            logger.warning("Ignoring malformed Telegram callback on update=%s", update.update_id)
            await self._safe_answer(callback_query.id, "Invalid callback action")
            return

        action, vacancy_id = parsed
        target_status = _ACTION_TO_STATUS[action]

        try:
            current = await self._vacancy_service.get_vacancy_by_id(vacancy_id)
        except NotFoundError:
            await self._safe_answer(callback_query.id, "Vacancy not found")
            return

        if current.status not in _ELIGIBLE_SOURCE_STATUSES:
            await self._safe_answer(callback_query.id, "Vacancy is not scored yet")
            return

        success_toast, conflict_toast = _ACTION_TOASTS[target_status]
        try:
            updated = await self._vacancy_service.update_status(
                vacancy_id=vacancy_id,
                new_status=target_status,
            )
            toast = success_toast
            markup_vacancy = updated
        except ConflictError:
            toast = conflict_toast
            markup_vacancy = current
        except NotFoundError:
            await self._safe_answer(callback_query.id, "Vacancy not found")
            return

        await self._safe_answer(callback_query.id, toast)

        if callback_query.message is not None:
            markup = build_status_reply_markup(
                canonical_url=markup_vacancy.canonical_url,
                vacancy_id=markup_vacancy.id,
                status=markup_vacancy.status,
            )
            await self._safe_edit_markup(
                chat_id=callback_query.message.chat.id,
                message_id=callback_query.message.message_id,
                reply_markup=markup,
            )

    async def _safe_answer(self, callback_query_id: str, text: str) -> None:
        try:
            await self._telegram_sender.answer_callback_query(callback_query_id, text)
        except Exception as exc:
            logger.warning(
                "Telegram answerCallbackQuery failed (%s)",
                type(exc).__name__,
            )

    async def _safe_edit_markup(
        self,
        *,
        chat_id: int,
        message_id: int,
        reply_markup: dict[str, Any],
    ) -> None:
        try:
            await self._telegram_sender.edit_message_reply_markup(
                chat_id=chat_id,
                message_id=message_id,
                reply_markup=reply_markup,
            )
        except Exception as exc:
            logger.warning(
                "Telegram editMessageReplyMarkup failed (%s)",
                type(exc).__name__,
            )
