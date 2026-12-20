import json
import logging
from collections.abc import Callable
from typing import Any

import httpx
import pytest
from tenacity import AsyncRetrying, Future, RetryCallState

from job_hunter.db.enums import VacancyStatus
from job_hunter.db.models import Vacancy
from job_hunter.notifications.telegram_sender import (
    TelegramAlertSender,
    _TelegramApiError,
    _TelegramWait,
    build_reply_markup,
    format_vacancy_message,
)
from tests.fakes import make_fake_bot_token

_SCORED_DEFAULTS: dict[str, Any] = {
    "status": VacancyStatus.SCORED,
    "ai_score": 88,
    "ai_summary": "Strong FastAPI and PostgreSQL fit.",
    "matched_skills": ["Python", "FastAPI", "PostgreSQL"],
    "missing_skills": ["Docker"],
}


def test_format_vacancy_message_escapes_html_and_respects_length_limit(
    make_vacancy: Callable[..., Vacancy],
) -> None:
    vacancy = make_vacancy(
        **(
            _SCORED_DEFAULTS
            | {
                "title": 'Backend <C++ & "Python"> Dev',
                "company": "R&D <Corp>",
                "location_or_remote": "Remote <EU>",
                "salary_raw": "$1k < $2k",
                "ai_summary": "Experience with <script>alert(1)</script> & SQL. " + ("A" * 5000),
                "matched_skills": ["C++", "Python & FastAPI"],
                "missing_skills": ["K8s <prod>"],
            }
        )
    )

    msg = format_vacancy_message(vacancy)

    assert len(msg) <= 4096
    assert "&lt;C++ &amp; &quot;Python&quot;&gt;" in msg
    assert "R&amp;D &lt;Corp&gt;" in msg
    assert "&lt;script&gt;alert(1)&lt;/script&gt;" in msg
    assert "<script>" not in msg
    assert msg.count("<b>") == msg.count("</b>")


def test_format_vacancy_message_handles_missing_optional_fields(
    make_vacancy: Callable[..., Vacancy],
) -> None:
    vacancy = make_vacancy(
        location_or_remote=None,
        salary_raw=None,
        ai_score=None,
        ai_summary=None,
        matched_skills=None,
        missing_skills=[],
    )

    msg = format_vacancy_message(vacancy)

    assert "N/A" in msg
    assert "Cobalt Labs" in msg
    assert "Matched" not in msg
    assert "Missing" not in msg


def test_build_reply_markup_includes_url_for_http_links_and_valid_callbacks(
    make_vacancy: Callable[..., Vacancy],
) -> None:
    v_http = make_vacancy(
        **(_SCORED_DEFAULTS | {"canonical_url": "https://jobs.dou.ua/vacancies/1"})
    )
    markup_http = build_reply_markup(v_http)
    assert len(markup_http["inline_keyboard"]) == 2
    assert markup_http["inline_keyboard"][0][0]["url"] == "https://jobs.dou.ua/vacancies/1"

    action_row = markup_http["inline_keyboard"][1]
    assert action_row[0]["callback_data"] == f"apply:{v_http.id}"
    assert action_row[1]["callback_data"] == f"skip:{v_http.id}"
    assert len(action_row[0]["callback_data"].encode("utf-8")) <= 64
    assert len(action_row[1]["callback_data"].encode("utf-8")) <= 64

    v_non_http = make_vacancy(**(_SCORED_DEFAULTS | {"canonical_url": "ftp://example.com/job"}))
    markup_non_http = build_reply_markup(v_non_http)
    assert len(markup_non_http["inline_keyboard"]) == 1


async def test_send_vacancies_skips_when_unconfigured_or_empty(
    make_vacancy: Callable[..., Vacancy],
) -> None:
    requests: list[httpx.Request] = []

    def _handler(request: httpx.Request) -> httpx.Response:
        requests.append(request)
        return httpx.Response(200, json={"ok": True})

    async with httpx.AsyncClient(transport=httpx.MockTransport(_handler)) as client:
        unconfigured = TelegramAlertSender(client=client, bot_token=None, chat_id="123")
        res1 = await unconfigured.send_vacancies([make_vacancy(**_SCORED_DEFAULTS)])
        assert res1.sent_ids == []
        assert res1.failed_ids == []

        configured = TelegramAlertSender(
            client=client,
            bot_token=make_fake_bot_token(),
            chat_id="123",
        )
        res2 = await configured.send_vacancies([])
        assert res2.sent_ids == []
        assert res2.failed_ids == []

    assert requests == []


async def test_send_vacancies_posts_expected_payload_and_returns_sent_ids(
    make_vacancy: Callable[..., Vacancy],
) -> None:
    requests: list[tuple[str, dict[str, Any]]] = []
    v1 = make_vacancy(**(_SCORED_DEFAULTS | {"title": "Python Engineer 1"}))
    bot_value = make_fake_bot_token("payload")

    def _handler(request: httpx.Request) -> httpx.Response:
        requests.append((str(request.url), json.loads(request.content.decode("utf-8"))))
        return httpx.Response(200, json={"ok": True, "result": {"message_id": 10}})

    async with httpx.AsyncClient(transport=httpx.MockTransport(_handler)) as client:
        sender = TelegramAlertSender(
            client=client,
            bot_token=bot_value,
            chat_id="999888",
            send_delay=0.0,
            base_delay=0.0,
        )
        result = await sender.send_vacancies([v1])

    assert result.sent_ids == [v1.id]
    assert result.failed_ids == []
    assert len(requests) == 1
    url, body = requests[0]
    assert url == f"https://api.telegram.org/bot{bot_value}/sendMessage"
    assert body["chat_id"] == "999888"
    assert body["parse_mode"] == "HTML"
    assert body["disable_web_page_preview"] is True
    assert "Python Engineer 1" in body["text"]
    assert body["reply_markup"] == build_reply_markup(v1)


async def test_send_vacancies_retries_on_429_and_503(
    make_vacancy: Callable[..., Vacancy],
) -> None:
    attempts = 0
    v1 = make_vacancy(**_SCORED_DEFAULTS)

    def _handler(request: httpx.Request) -> httpx.Response:
        nonlocal attempts
        attempts += 1
        if attempts == 1:
            return httpx.Response(
                429,
                json={
                    "ok": False,
                    "description": "Too Many Requests",
                    "parameters": {"retry_after": 0},
                },
            )
        if attempts == 2:
            return httpx.Response(503, json={"ok": False, "description": "Service Unavailable"})
        return httpx.Response(200, json={"ok": True})

    async with httpx.AsyncClient(transport=httpx.MockTransport(_handler)) as client:
        sender = TelegramAlertSender(
            client=client,
            bot_token=make_fake_bot_token(),
            chat_id="123",
            max_retries=3,
            base_delay=0.0,
            send_delay=0.0,
        )
        result = await sender.send_vacancies([v1])

    assert attempts == 3
    assert result.sent_ids == [v1.id]
    assert result.failed_ids == []


def test_telegram_wait_honors_retry_after_and_clamps_to_max_delay() -> None:
    waiter = _TelegramWait(base_delay=1.0, max_delay=10.0)
    fut = Future(1)
    fut.set_exception(_TelegramApiError(429, "Too Many Requests", retry_after=7.0))
    state = RetryCallState(retry_object=AsyncRetrying(), fn=None, args=(), kwargs={})
    state.outcome = fut

    assert waiter(state) == 7.0

    fut_clamped = Future(2)
    fut_clamped.set_exception(_TelegramApiError(429, "Too Many Requests", retry_after=45.0))
    state.outcome = fut_clamped
    assert waiter(state) == 10.0


async def test_send_vacancies_does_not_retry_400_and_never_logs_token(
    caplog: pytest.LogCaptureFixture,
    make_vacancy: Callable[..., Vacancy],
) -> None:
    calls = 0
    v1 = make_vacancy(**_SCORED_DEFAULTS)
    v2 = make_vacancy(**_SCORED_DEFAULTS)
    v3 = make_vacancy(**_SCORED_DEFAULTS)
    bot_value = make_fake_bot_token("secret")

    def _handler(request: httpx.Request) -> httpx.Response:
        nonlocal calls
        calls += 1
        if calls == 1:
            return httpx.Response(400, json={"ok": False, "description": "Bad Request"})
        if calls in {2, 3}:
            raise httpx.ConnectError("connection reset", request=request)
        return httpx.Response(200, json={"ok": True})

    caplog.set_level(logging.WARNING)
    async with httpx.AsyncClient(transport=httpx.MockTransport(_handler)) as client:
        sender = TelegramAlertSender(
            client=client,
            bot_token=bot_value,
            chat_id="123",
            max_retries=2,
            base_delay=0.0,
            send_delay=0.0,
        )
        result = await sender.send_vacancies([v1, v2, v3])

    assert calls == 4  # 1 (400 no retry) + 2 (ConnectError retried once) + 1 (success)
    assert result.failed_ids == [v1.id, v2.id]
    assert result.sent_ids == [v3.id]
    assert bot_value not in caplog.text


async def test_set_webhook_validates_inputs_and_calls_telegram_api() -> None:
    import json

    from uuid6 import uuid7

    calls: list[tuple[str, dict[str, object]]] = []
    webhook_val = f"wh-{uuid7().hex}"

    def _handler(request: httpx.Request) -> httpx.Response:
        calls.append((request.url.path, json.loads(request.content.decode("utf-8"))))
        return httpx.Response(200, json={"ok": True, "result": True})

    async with httpx.AsyncClient(transport=httpx.MockTransport(_handler)) as client:
        no_secret_sender = TelegramAlertSender(
            client=client,
            bot_token=make_fake_bot_token(),
        )
        with pytest.raises(ValueError, match="HTTPS"):
            await no_secret_sender.set_webhook("http://example.com/api/webhooks/telegram")
        with pytest.raises(ValueError, match="configuration"):
            await no_secret_sender.set_webhook("https://example.com/api/webhooks/telegram")

        sender = TelegramAlertSender(
            client=client,
            bot_token=make_fake_bot_token(),
            webhook_secret=webhook_val,
        )
        await sender.set_webhook(
            "https://example.com/api/webhooks/telegram",
            drop_pending_updates=True,
        )
        await sender.delete_webhook(drop_pending_updates=False)

    assert len(calls) == 2
    assert calls[0][0].endswith("/setWebhook")
    assert calls[0][1] == {
        "url": "https://example.com/api/webhooks/telegram",
        "secret_token": webhook_val,
        "allowed_updates": ["callback_query"],
        "drop_pending_updates": True,
    }
    assert calls[1][0].endswith("/deleteWebhook")
    assert calls[1][1] == {"drop_pending_updates": False}
