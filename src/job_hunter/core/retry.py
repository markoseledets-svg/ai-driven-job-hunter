from collections.abc import Awaitable, Callable

import httpx
from tenacity import (
    AsyncRetrying,
    retry_if_exception,
    stop_after_attempt,
    wait_exponential,
)
from tenacity.wait import wait_base

DEFAULT_RETRYABLE_STATUS_CODES: frozenset[int] = frozenset({408, 429, 500, 502, 503, 504})


def is_retryable_http_error(
    exc: BaseException,
    *,
    status_codes: frozenset[int] = DEFAULT_RETRYABLE_STATUS_CODES,
) -> bool:
    if isinstance(exc, httpx.HTTPStatusError):
        return exc.response.status_code in status_codes
    return isinstance(exc, (TimeoutError, ConnectionError, httpx.TransportError))


async def async_retry[T](
    operation: Callable[[], Awaitable[T]],
    *,
    is_retryable: Callable[[BaseException], bool],
    max_retries: int = 3,
    base_delay: float = 1.0,
    max_delay: float = 15.0,
    wait_strategy: wait_base | None = None,
) -> T:
    wait = wait_strategy or wait_exponential(
        multiplier=base_delay,
        min=base_delay,
        max=max_delay,
    )
    async for attempt in AsyncRetrying(
        retry=retry_if_exception(is_retryable),
        stop=stop_after_attempt(max_retries),
        wait=wait,
        reraise=True,
    ):
        with attempt:
            return await operation()

    raise RuntimeError("Unreachable")
