import asyncio
import json
import logging
import sys
from types import TracebackType

import httpx
import pytest
from fastapi import FastAPI

from job_hunter.core.config import settings
from job_hunter.core.logging import (
    ContextFilter,
    JsonFormatter,
    bind_request_id,
    bind_run_id,
    request_id_ctx_var,
)

type _ExcInfo = (
    tuple[type[BaseException], BaseException, TracebackType | None] | tuple[None, None, None]
)


def _make_record(
    *,
    message: str = "hello",
    level: int = logging.INFO,
    extra: dict[str, object] | None = None,
    exc_info: _ExcInfo | None = None,
) -> logging.LogRecord:
    record = logging.LogRecord(
        name="job_hunter.test",
        level=level,
        pathname=__file__,
        lineno=1,
        msg=message,
        args=(),
        exc_info=exc_info,
    )
    if extra:
        for key, value in extra.items():
            setattr(record, key, value)
    return record


def test_json_formatter_emits_betterstack_fields_and_resets_context() -> None:
    formatter = JsonFormatter()
    ctx_filter = ContextFilter(service="web")

    try:
        raise ValueError("boom")
    except ValueError:
        exc_info = sys.exc_info()

    with bind_run_id("run-123"), bind_request_id("req-456"):
        record = _make_record(
            message="request finished",
            level=logging.ERROR,
            extra={
                "category": "auth",
                "method": "POST",
                "path": "/api/auth/login",
                "status_code": 500,
                "duration_ms": 12.34,
                "client_ip": "127.0.0.1",
            },
            exc_info=exc_info,
        )
        assert ctx_filter.filter(record) is True
        payload = json.loads(formatter.format(record))

    assert "dt" in payload
    assert payload["level"] == "ERROR"
    assert payload["service"] == "web"
    assert payload["category"] == "auth"
    assert payload["logger"] == "job_hunter.test"
    assert payload["message"] == "request finished"
    assert payload["run_id"] == "run-123"
    assert payload["request_id"] == "req-456"
    assert payload["method"] == "POST"
    assert payload["path"] == "/api/auth/login"
    assert payload["status_code"] == 500
    assert payload["duration_ms"] == 12.34
    assert payload["client_ip"] == "127.0.0.1"
    assert "ValueError: boom" in payload["exception"]

    # After context managers exit, optional IDs must be omitted and worker defaults to "worker".
    worker_filter = ContextFilter(service="worker")
    after_record = _make_record(message="after exit")
    assert worker_filter.filter(after_record) is True
    after_payload = json.loads(formatter.format(after_record))
    assert after_payload["service"] == "worker"
    assert after_payload["category"] == "worker"
    assert "run_id" not in after_payload
    assert "request_id" not in after_payload


async def test_request_logging_middleware_generates_and_validates_request_id(
    api_app: FastAPI,
    client: httpx.AsyncClient,
) -> None:
    seen_ids: list[str | None] = []

    @api_app.get("/_test-req-id")
    def _probe() -> dict[str, str | None]:
        seen_ids.append(request_id_ctx_var.get())
        return {"request_id": request_id_ctx_var.get()}

    auto_resp = await client.get("/_test-req-id")
    assert auto_resp.status_code == 200
    generated_id = auto_resp.headers["x-request-id"]
    assert generated_id
    assert auto_resp.json()["request_id"] == generated_id
    assert seen_ids[-1] == generated_id

    valid_resp = await client.get("/_test-req-id", headers={"X-Request-ID": "trace_abc-123"})
    assert valid_resp.status_code == 200
    assert valid_resp.headers["x-request-id"] == "trace_abc-123"
    assert valid_resp.json()["request_id"] == "trace_abc-123"

    invalid_resp = await client.get(
        "/_test-req-id",
        headers={"X-Request-ID": "bad id; injected=true"},
    )
    assert invalid_resp.status_code == 200
    replacement_id = invalid_resp.headers["x-request-id"]
    assert replacement_id != "bad id; injected=true"
    assert invalid_resp.json()["request_id"] == replacement_id
    assert request_id_ctx_var.get() is None


async def test_request_logging_middleware_assigns_categories_and_levels(
    api_app: FastAPI,
    client: httpx.AsyncClient,
    caplog: pytest.LogCaptureFixture,
) -> None:
    @api_app.get("/_test-ok")
    def _ok() -> dict[str, bool]:
        return {"ok": True}

    @api_app.get("/_test-fail")
    def _fail() -> dict[str, bool]:
        raise RuntimeError("boom")

    caplog.set_level(logging.DEBUG, logger="job_hunter.web.middleware")

    health_resp = await client.get("/health")
    assert health_resp.status_code == 200

    auth_resp = await client.get("/api/auth/me")
    assert auth_resp.status_code == 401

    ok_resp = await client.get("/_test-ok")
    assert ok_resp.status_code == 200

    fail_resp = await client.get("/_test-fail")
    assert fail_resp.status_code == 500
    assert fail_resp.headers["x-request-id"]

    by_path = {
        rec.__dict__["path"]: rec
        for rec in caplog.records
        if rec.name == "job_hunter.web.middleware" and "path" in rec.__dict__
    }

    assert by_path["/health"].levelno == logging.DEBUG
    assert by_path["/health"].__dict__["category"] == "health"

    assert by_path["/api/auth/me"].levelno == logging.WARNING
    assert by_path["/api/auth/me"].__dict__["category"] == "auth"

    assert by_path["/_test-ok"].levelno == logging.INFO
    assert by_path["/_test-ok"].__dict__["category"] == "http"

    assert by_path["/_test-fail"].levelno == logging.ERROR
    assert by_path["/_test-fail"].__dict__["category"] == "http"
    assert by_path["/_test-fail"].__dict__["status_code"] == 500


async def test_request_logging_middleware_logs_cancelled_error(
    api_app: FastAPI,
    client: httpx.AsyncClient,
    caplog: pytest.LogCaptureFixture,
) -> None:
    @api_app.get("/_test-cancel")
    async def _cancel() -> dict[str, bool]:
        raise asyncio.CancelledError

    caplog.set_level(logging.WARNING, logger="job_hunter.web.middleware")

    with pytest.raises(asyncio.CancelledError):
        await client.get("/_test-cancel")

    cancel_records = [
        rec
        for rec in caplog.records
        if rec.name == "job_hunter.web.middleware" and rec.getMessage() == "HTTP request cancelled"
    ]
    assert len(cancel_records) == 1
    assert cancel_records[0].levelno == logging.WARNING
    assert cancel_records[0].__dict__["path"] == "/_test-cancel"
    assert isinstance(cancel_records[0].__dict__["duration_ms"], float)


async def test_security_headers_middleware_adds_headers_and_hsts_in_prod(
    monkeypatch: pytest.MonkeyPatch,
    client: httpx.AsyncClient,
) -> None:
    monkeypatch.setattr(settings, "is_production", False)
    dev_resp = await client.get("/health")
    assert dev_resp.status_code == 200
    assert dev_resp.headers["x-content-type-options"] == "nosniff"
    assert dev_resp.headers["x-frame-options"] == "DENY"
    assert dev_resp.headers["referrer-policy"] == "no-referrer"
    assert dev_resp.headers["permissions-policy"] == "camera=(), microphone=(), geolocation=()"
    assert "strict-transport-security" not in dev_resp.headers
    assert "cache-control" not in dev_resp.headers

    monkeypatch.setattr(settings, "is_production", True)
    prod_resp = await client.get("/api/auth/me")
    assert prod_resp.status_code == 401
    assert prod_resp.headers["x-content-type-options"] == "nosniff"
    assert prod_resp.headers["x-frame-options"] == "DENY"
    assert prod_resp.headers["cache-control"] == "no-store"
    assert prod_resp.headers["strict-transport-security"] == "max-age=31536000; includeSubDomains"
