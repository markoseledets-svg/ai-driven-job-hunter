import httpx
import pytest
from tenacity import wait_none

from job_hunter.core.retry import async_retry, is_retryable_http_error


def _make_http_status_error(status_code: int) -> httpx.HTTPStatusError:
    request = httpx.Request("POST", "https://example.com/api")
    response = httpx.Response(status_code, request=request)
    return httpx.HTTPStatusError(
        f"HTTP {status_code}",
        request=request,
        response=response,
    )


async def test_async_retry_retries_transient_error_and_returns_result() -> None:
    attempts = 0

    async def _op() -> str:
        nonlocal attempts
        attempts += 1
        if attempts < 3:
            raise _make_http_status_error(503)
        return "ok"

    result = await async_retry(
        _op,
        is_retryable=is_retryable_http_error,
        max_retries=3,
        base_delay=0.0,
    )

    assert result == "ok"
    assert attempts == 3


async def test_async_retry_does_not_retry_non_retryable_error() -> None:
    attempts = 0

    async def _op() -> str:
        nonlocal attempts
        attempts += 1
        raise _make_http_status_error(400)

    with pytest.raises(httpx.HTTPStatusError):
        await async_retry(
            _op,
            is_retryable=is_retryable_http_error,
            max_retries=3,
            base_delay=0.0,
        )

    assert attempts == 1


async def test_async_retry_reraises_after_exhausting_max_retries() -> None:
    attempts = 0

    async def _op() -> str:
        nonlocal attempts
        attempts += 1
        raise TimeoutError("timed out")

    with pytest.raises(TimeoutError):
        await async_retry(
            _op,
            is_retryable=is_retryable_http_error,
            max_retries=2,
            base_delay=0.0,
        )

    assert attempts == 2


async def test_async_retry_uses_custom_wait_strategy() -> None:
    attempts = 0
    wait_calls = 0
    base_wait = wait_none()

    class _SpyWait(type(base_wait)):
        def __call__(self, retry_state: object) -> float:
            nonlocal wait_calls
            wait_calls += 1
            return 0.0

    async def _op() -> str:
        nonlocal attempts
        attempts += 1
        if attempts < 2:
            raise _make_http_status_error(429)
        return "done"

    result = await async_retry(
        _op,
        is_retryable=is_retryable_http_error,
        max_retries=3,
        wait_strategy=_SpyWait(),
    )

    assert result == "done"
    assert attempts == 2
    assert wait_calls == 1


def test_is_retryable_http_error_filters_status_and_transport_errors() -> None:
    request = httpx.Request("GET", "https://example.com")

    assert is_retryable_http_error(_make_http_status_error(429)) is True
    assert is_retryable_http_error(_make_http_status_error(503)) is True
    assert is_retryable_http_error(httpx.ConnectError("boom", request=request)) is True
    assert is_retryable_http_error(TimeoutError("timeout")) is True

    assert is_retryable_http_error(_make_http_status_error(400)) is False
    assert is_retryable_http_error(_make_http_status_error(401)) is False
    assert is_retryable_http_error(ValueError("bad value")) is False
