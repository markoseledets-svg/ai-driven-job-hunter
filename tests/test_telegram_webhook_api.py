import json
from collections.abc import AsyncIterator, Awaitable, Callable
from dataclasses import dataclass
from typing import Any

import httpx
import pytest
from fastapi import FastAPI
from sqlalchemy.ext.asyncio import AsyncSession
from uuid6 import uuid7

from job_hunter.core.config import settings
from job_hunter.db.enums import VacancyStatus
from job_hunter.db.models import Vacancy
from job_hunter.web.dependencies import get_http_client
from tests.fakes import make_fake_bot_token

pytestmark = pytest.mark.integration

_TELEGRAM_HEADER_NAME = "X-Telegram-Bot-Api-Secret-Token"


@dataclass
class _TelegramHarness:
    secret: str
    chat_id: int
    calls: list[tuple[str, dict[str, Any]]]
    edit_status_code: int = 200


@pytest.fixture
async def telegram_harness(
    api_app: FastAPI,
    monkeypatch: pytest.MonkeyPatch,
) -> AsyncIterator[_TelegramHarness]:
    secret_val = f"hook-{uuid7().hex}"
    chat_id = 555_123_456
    harness = _TelegramHarness(secret=secret_val, chat_id=chat_id, calls=[])

    monkeypatch.setattr(settings, "telegram_webhook_secret", secret_val)
    monkeypatch.setattr(settings, "telegram_bot_token", make_fake_bot_token("webhook"))
    monkeypatch.setattr(settings, "telegram_chat_id", str(chat_id))

    def _handler(request: httpx.Request) -> httpx.Response:
        method = request.url.path.rsplit("/", maxsplit=1)[-1]
        body = json.loads(request.content.decode("utf-8"))
        harness.calls.append((method, body))
        if method == "editMessageReplyMarkup" and harness.edit_status_code >= 400:
            return httpx.Response(
                harness.edit_status_code,
                json={"ok": False, "description": "Bad Request: message is not modified"},
            )
        return httpx.Response(200, json={"ok": True, "result": True})

    mock_client = httpx.AsyncClient(transport=httpx.MockTransport(_handler))

    async def _override_http_client() -> AsyncIterator[httpx.AsyncClient]:
        yield mock_client

    api_app.dependency_overrides[get_http_client] = _override_http_client
    try:
        yield harness
    finally:
        await mock_client.aclose()


def _callback_update(
    *,
    chat_id: int,
    data: str | None,
    update_id: int = 1001,
    query_id: str = "cbq-1",
    message_id: int = 42,
) -> dict[str, Any]:
    return {
        "update_id": update_id,
        "callback_query": {
            "id": query_id,
            "from": {"id": chat_id},
            "message": {"message_id": message_id, "chat": {"id": chat_id}},
            "data": data,
        },
    }


async def test_webhook_secret_verification_returns_503_when_unconfigured_and_401_when_invalid(
    db_client: httpx.AsyncClient,
    telegram_harness: _TelegramHarness,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    payload = {"update_id": 1}

    no_header = await db_client.post("/api/webhooks/telegram", json=payload)
    assert no_header.status_code == 401
    assert no_header.json()["error"]["code"] == "unauthorized"

    wrong_header = await db_client.post(
        "/api/webhooks/telegram",
        json=payload,
        headers={_TELEGRAM_HEADER_NAME: f"wrong-{uuid7().hex}"},
    )
    assert wrong_header.status_code == 401
    assert wrong_header.json()["error"]["code"] == "unauthorized"

    monkeypatch.setattr(settings, "telegram_webhook_secret", None)
    unconfigured = await db_client.post(
        "/api/webhooks/telegram",
        json=payload,
        headers={_TELEGRAM_HEADER_NAME: telegram_harness.secret},
    )
    assert unconfigured.status_code == 503
    assert unconfigured.json()["error"]["code"] == "service_unavailable"
    assert telegram_harness.calls == []


async def test_webhook_ignores_non_callback_updates_and_unauthorized_chat(
    db_client: httpx.AsyncClient,
    db_session: AsyncSession,
    seed_entities: Callable[..., Awaitable[None]],
    make_vacancy: Callable[..., Vacancy],
    telegram_harness: _TelegramHarness,
) -> None:
    vacancy = make_vacancy(status=VacancyStatus.NOTIFIED, ai_score=86)
    await seed_entities(vacancy)
    headers = {_TELEGRAM_HEADER_NAME: telegram_harness.secret}

    non_cb = await db_client.post("/api/webhooks/telegram", json={"update_id": 10}, headers=headers)
    assert non_cb.status_code == 200
    assert non_cb.json() == {"ok": True}

    wrong_chat = await db_client.post(
        "/api/webhooks/telegram",
        json=_callback_update(chat_id=999_000_111, data=f"apply:{vacancy.id}"),
        headers=headers,
    )
    assert wrong_chat.status_code == 200
    assert wrong_chat.json() == {"ok": True}
    assert telegram_harness.calls == []

    await db_session.refresh(vacancy)
    assert vacancy.status == VacancyStatus.NOTIFIED


async def test_webhook_apply_and_skip_update_db_and_edit_telegram_markup(
    db_client: httpx.AsyncClient,
    db_session: AsyncSession,
    seed_entities: Callable[..., Awaitable[None]],
    make_vacancy: Callable[..., Vacancy],
    telegram_harness: _TelegramHarness,
) -> None:
    vacancy = make_vacancy(
        status=VacancyStatus.NOTIFIED,
        ai_score=88,
        canonical_url="https://jobs.dou.ua/vacancies/123/",
    )
    await seed_entities(vacancy)
    headers = {_TELEGRAM_HEADER_NAME: telegram_harness.secret}

    apply_resp = await db_client.post(
        "/api/webhooks/telegram",
        json=_callback_update(
            chat_id=telegram_harness.chat_id,
            data=f"apply:{vacancy.id}",
            query_id="cb-apply",
            message_id=77,
        ),
        headers=headers,
    )
    assert apply_resp.status_code == 200
    assert apply_resp.json() == {"ok": True}

    await db_session.refresh(vacancy)
    assert vacancy.status == VacancyStatus.APPLIED

    assert [method for method, _ in telegram_harness.calls] == [
        "answerCallbackQuery",
        "editMessageReplyMarkup",
    ]
    assert telegram_harness.calls[0][1]["callback_query_id"] == "cb-apply"
    assert telegram_harness.calls[0][1]["text"] == "✅ Marked as Applied"
    edit_body = telegram_harness.calls[1][1]
    assert edit_body["chat_id"] == telegram_harness.chat_id
    assert edit_body["message_id"] == 77
    assert edit_body["reply_markup"]["inline_keyboard"] == [
        [{"text": "🔗 Open Vacancy", "url": "https://jobs.dou.ua/vacancies/123/"}],
        [{"text": "✅ Applied · Switch to Skip", "callback_data": f"skip:{vacancy.id}"}],
    ]

    telegram_harness.calls.clear()
    skip_resp = await db_client.post(
        "/api/webhooks/telegram",
        json=_callback_update(
            chat_id=telegram_harness.chat_id,
            data=f"skip:{vacancy.id}",
            query_id="cb-skip",
            message_id=77,
        ),
        headers=headers,
    )
    assert skip_resp.status_code == 200
    assert skip_resp.json() == {"ok": True}

    await db_session.refresh(vacancy)
    assert vacancy.status == VacancyStatus.SKIPPED
    assert telegram_harness.calls[0][1]["text"] == "⏭ Marked as Skipped"
    assert telegram_harness.calls[1][1]["reply_markup"]["inline_keyboard"][1] == [
        {"text": "⏭ Skipped · Switch to Applied", "callback_data": f"apply:{vacancy.id}"}
    ]


async def test_webhook_handles_conflict_unscored_missing_and_malformed_callbacks(
    db_client: httpx.AsyncClient,
    db_session: AsyncSession,
    seed_entities: Callable[..., Awaitable[None]],
    make_vacancy: Callable[..., Vacancy],
    telegram_harness: _TelegramHarness,
) -> None:
    already_applied = make_vacancy(status=VacancyStatus.APPLIED, ai_score=85)
    unscored_new = make_vacancy(status=VacancyStatus.NEW, ai_score=None)
    await seed_entities(already_applied, unscored_new)
    headers = {_TELEGRAM_HEADER_NAME: telegram_harness.secret}

    conflict_resp = await db_client.post(
        "/api/webhooks/telegram",
        json=_callback_update(
            chat_id=telegram_harness.chat_id,
            data=f"apply:{already_applied.id}",
            query_id="cb-conflict",
        ),
        headers=headers,
    )
    assert conflict_resp.status_code == 200
    assert [m for m, _ in telegram_harness.calls] == [
        "answerCallbackQuery",
        "editMessageReplyMarkup",
    ]
    assert telegram_harness.calls[0][1]["text"] == "Already marked as Applied"

    telegram_harness.calls.clear()
    unscored_resp = await db_client.post(
        "/api/webhooks/telegram",
        json=_callback_update(
            chat_id=telegram_harness.chat_id,
            data=f"apply:{unscored_new.id}",
            query_id="cb-new",
        ),
        headers=headers,
    )
    assert unscored_resp.status_code == 200
    assert [m for m, _ in telegram_harness.calls] == ["answerCallbackQuery"]
    assert telegram_harness.calls[0][1]["text"] == "Vacancy is not scored yet"

    await db_session.refresh(unscored_new)
    assert unscored_new.status == VacancyStatus.NEW

    telegram_harness.calls.clear()
    missing_resp = await db_client.post(
        "/api/webhooks/telegram",
        json=_callback_update(
            chat_id=telegram_harness.chat_id,
            data=f"apply:{uuid7()}",
            query_id="cb-missing",
        ),
        headers=headers,
    )
    assert missing_resp.status_code == 200
    assert [m for m, _ in telegram_harness.calls] == ["answerCallbackQuery"]
    assert telegram_harness.calls[0][1]["text"] == "Vacancy not found"

    telegram_harness.calls.clear()
    malformed_resp = await db_client.post(
        "/api/webhooks/telegram",
        json=_callback_update(
            chat_id=telegram_harness.chat_id,
            data="invalid-payload",
            query_id="cb-bad",
        ),
        headers=headers,
    )
    assert malformed_resp.status_code == 200
    assert [m for m, _ in telegram_harness.calls] == ["answerCallbackQuery"]
    assert telegram_harness.calls[0][1]["text"] == "Invalid callback action"


async def test_webhook_returns_200_and_persists_db_when_telegram_edit_fails(
    db_client: httpx.AsyncClient,
    db_session: AsyncSession,
    seed_entities: Callable[..., Awaitable[None]],
    make_vacancy: Callable[..., Vacancy],
    telegram_harness: _TelegramHarness,
) -> None:
    vacancy = make_vacancy(status=VacancyStatus.SCORED, ai_score=91)
    await seed_entities(vacancy)
    telegram_harness.edit_status_code = 400

    resp = await db_client.post(
        "/api/webhooks/telegram",
        json=_callback_update(
            chat_id=telegram_harness.chat_id,
            data=f"apply:{vacancy.id}",
            query_id="cb-edit-fail",
        ),
        headers={_TELEGRAM_HEADER_NAME: telegram_harness.secret},
    )
    assert resp.status_code == 200
    assert resp.json() == {"ok": True}
    assert [m for m, _ in telegram_harness.calls] == [
        "answerCallbackQuery",
        "editMessageReplyMarkup",
    ]

    await db_session.refresh(vacancy)
    assert vacancy.status == VacancyStatus.APPLIED
